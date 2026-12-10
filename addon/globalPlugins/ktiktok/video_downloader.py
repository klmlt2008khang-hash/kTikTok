# -*- coding: utf-8 -*-
# kTikTok v3.3.0 - 8-Layer Clean HD Video/Photo Resolver, Magic-Byte Validator & Universal H.264 Sanitizer
# Người sáng lập (Founder): Nguyễn Văn Khang (KIT Technology)
#
# v3.3.0 Comprehensive Download & Media Pipeline Upgrade:
# 1. Strict Magic-Byte & ISO-BMFF Track Validator (validate_downloaded_media_file):
#    - Rejects HTML/XML/JSON error pages, expired CDN stubs, and audio-only streams masquerading as .mp4
#      in <0.5ms so fallback engines always engage cleanly instead of saving corrupt/unplayable .mp4 files.
# 2. 8-Layer Resilient Clean Stream Pipeline:
#    - Layer 1: TikWM HD / Clean Master API (host-matched Referer + instant hdplay -> play fallback).
#    - Layer 2: TikTok Mobile App Aweme Feed API (direct unwatermarked H.264/HEVC play_addr + Photo Mode).
#    - Layer 3: TikTok Web SSR Hydration Parser (aweme_id-verified, native 1080p H.264 prioritized, /video + /photo).
#    - Layer 4: TikTok Official Embed v2 Player (bypasses disabled Download buttons & Paid Partnership gates).
#    - Layer 5: LoveTik Clean No-Watermark Mirror API (independent fallback when TikWM is rate-limited/blocked).
#    - Layer 6: Auto-Updating yt-dlp Engine (H.264-sorted non-download format + automatic yt-dlp -U retry).
#    - Layer 7: Duration + Creator + Caption Precision Matcher (strict confidence >= 0.52, zero random wrong videos).
#    - Layer 8: Direct Active-Viewport <video>/<img> Stream Capture.
# 3. Universal Windows H.264 Compatibility (eliminates HEVC / ByteVC1 black-screen 0xc00d5212 playback errors).
# 4. Precision CapCut/TikTok Outro Detector (prevents false-positive cuts on dark/night video endings)
#    + Forensic Personal Metadata Scrubber (SEI NALs, udta/meta/uuid/Xtra, EXIF/GPS, NTFS Zone.Identifier).

import difflib
import gzip
import http.cookiejar
import json
import os
import platform
import random
import re
import shutil
import ssl
import struct
import subprocess
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import deque

try:
	import globalVars
except Exception:
	globalVars = None

try:
	from logHandler import log
except Exception:
	import logging
	log = logging.getLogger("kTikTok")


ADDON_VERSION = "3.3.0"
SETTINGS_FILENAME = "ktiktok_downloader.json"
TOOLS_DIRNAME = "ktiktok_tools"

USER_AGENT = (
	"Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
	"AppleWebKit/537.36 (KHTML, like Gecko) "
	"Chrome/134.0.0.0 Safari/537.36"
)

MOBILE_APP_USER_AGENT = (
	"com.zhiliaoapp.musically/2023501030 "
	"(Linux; U; Android 13; en_US; Pixel 7; Build/TD1A.220804.031; Cronet/TTNetVersion:6c7b701a 2023-11-20)"
)

TIKTOK_URL_RE = re.compile(
	r"https?://(?:www\.|vm\.|vt\.|m\.|t\.)?tiktok\.com/[^\s\"'<>]+",
	re.IGNORECASE,
)

AWEME_ID_RE = re.compile(r"\b(6[89]\d{17}|7\d{18}|8\d{18})\b")

WINDOWS_RESERVED_NAMES = {
	"CON", "PRN", "AUX", "NUL",
	"COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
	"LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}

PYPI_IMAGEIO_FFMPEG_JSON = "https://pypi.org/pypi/imageio-ffmpeg/json"
YTDLP_WIN_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"
FFMPEG_WIN_ZIP_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"

OUTRO_MODES = (
	("smart", "Tự động phát hiện & cắt bỏ thẻ đen logo cuối video (Mặc định chính xác)"),
	("smart_or_fixed", "Kết hợp: Tự phát hiện hoặc luôn cắt cố định số giây cuối"),
	("fixed", "Luôn cắt cố định số giây cuối video (dành cho video có logo màu ở cuối)"),
	("off", "Không cắt giây cuối (giữ nguyên 100% thời lượng luồng gốc không logo)"),
)

OVERLAY_MODES = (
	("source_clean", "Tải luồng gốc Full HD sạch không logo & không tên người dùng (Giữ 100% độ nét)"),
	("delogo_corners", "Xóa cưỡng bức vùng logo & ID người dùng đóng cứng ở 2 góc (FFmpeg Delogo)"),
	("crop_edges", "Cắt viền thông minh 4% loại bỏ sát mép chứa dấu hiệu người dùng"),
)

FILENAME_MODES = (
	("clean_timestamp", "Tên tệp ẩn danh tuyệt đối (Video_YYYYMMDD_HHMMSS.mp4 — Xóa mọi dấu vết)"),
	("clean_title", "Tiêu đề sạch (Tự động lọc bỏ @tên_người_dùng, #tiktok, #capcut và mã ID)"),
)

_settings_lock = threading.Lock()
_download_lock = threading.Lock()
_ffmpeg_install_lock = threading.Lock()
_tikwm_rate_lock = threading.Lock()
_last_tikwm_req_ts = 0.0
_ytdlp_updated_once = False
_active_downloads = 0
_inflight_targets = set()
_recent_history = deque(maxlen=50)
_last_downloaded_path = ""
_unique_seq = 0


def is_secure_screen():
	if globalVars is not None:
		try:
			return bool(getattr(globalVars.appArgs, "secure", False))
		except Exception:
			pass
	return False


def _nvda_config_dir():
	if globalVars is not None:
		try:
			p = globalVars.appArgs.configPath
			if p and os.path.isdir(p):
				return p
		except Exception:
			pass
	appdata = os.environ.get("APPDATA", "")
	if appdata:
		nvda_dir = os.path.join(appdata, "nvda")
		if os.path.isdir(nvda_dir):
			return nvda_dir
		return appdata
	return os.path.expanduser("~")


def get_tools_dir():
	d = os.path.join(_nvda_config_dir(), TOOLS_DIRNAME)
	if not is_secure_screen():
		try:
			os.makedirs(d, exist_ok=True)
		except Exception:
			pass
	return d


def get_default_download_dir():
	home = os.path.expanduser("~")
	downloads = os.path.join(home, "Downloads")
	if os.path.isdir(downloads):
		return os.path.join(downloads, "kTikTok_Clean")
	return os.path.join(home, "kTikTok_Clean")


def _settings_path():
	return os.path.join(_nvda_config_dir(), SETTINGS_FILENAME)


def load_download_settings():
	default = {
		"download_dir": get_default_download_dir(),
		"prefer_hd": True,
		"ensure_h264": True,
		"outro_mode": "smart",
		"outro_trim_seconds": 2.3,
		"min_video_duration_for_trim": 5.5,
		"overlay_mode": "source_clean",
		"strip_metadata": True,
		"filename_mode": "clean_timestamp",
		"auto_open_folder_after_download": False,
		"auto_install_ffmpeg": True,
		"speak_on_scroll": False,
		"beep_on_scroll": False,
	}
	if is_secure_screen():
		return default
	path = _settings_path()
	with _settings_lock:
		if not os.path.isfile(path):
			return default
		try:
			with open(path, "r", encoding="utf-8") as f:
				data = json.load(f)
			if isinstance(data, dict):
				default.update(data)
		except Exception as e:
			log.debugWarning(f"kTikTok video_downloader: load settings failed: {e}")
	return default


def save_download_settings(settings):
	if is_secure_screen():
		return False
	path = _settings_path()
	tmp = f"{path}.{threading.get_ident()}.tmp"
	with _settings_lock:
		try:
			os.makedirs(os.path.dirname(path), exist_ok=True)
			with open(tmp, "w", encoding="utf-8") as f:
				json.dump(settings, f, ensure_ascii=False, indent=2)
			os.replace(tmp, path)
			return True
		except Exception as e:
			log.debugWarning(f"kTikTok video_downloader: save settings failed: {e}")
			try:
				if os.path.exists(tmp):
					os.remove(tmp)
			except Exception:
				pass
			return False


def get_last_downloaded_path():
	with _download_lock:
		return _last_downloaded_path


def get_download_history():
	with _download_lock:
		return list(_recent_history)


def clear_download_history():
	with _download_lock:
		_recent_history.clear()


def is_busy():
	with _download_lock:
		return _active_downloads > 0


def make_target_key(target, audio_only=False):
	mode = "aud" if audio_only else "vid"
	if isinstance(target, dict):
		u = clean_tiktok_share_url(target.get("url") or "")
		vid = str(target.get("video_id") or "").strip()
		if not vid and u:
			m = AWEME_ID_RE.search(u)
			if m:
				vid = m.group(1)
		if vid:
			return f"{mode}:id:{vid}"
		if u:
			return f"{mode}:url:{u.lower()}"
		cr = (target.get("creator") or target.get("display_author") or "").strip().lower().lstrip("@")
		cap = (target.get("caption") or "").strip().lower()[:60]
		if cr or cap:
			return f"{mode}:ctx:{cr}:{cap}"
		return ""
	u = clean_tiktok_share_url(str(target or ""))
	if not u:
		return ""
	m = AWEME_ID_RE.search(u)
	if m:
		return f"{mode}:id:{m.group(1)}"
	return f"{mode}:url:{u.lower()}"


def is_target_inflight(target, audio_only=False):
	key = make_target_key(target, audio_only=audio_only)
	if not key:
		return False
	with _download_lock:
		return key in _inflight_targets


# ----------------------------------------------------------------------
# Hidden Subprocess Helper (Zero console popup, zero focus stealing)
# ----------------------------------------------------------------------
def _hidden_subprocess_kwargs():
	kwargs = {"stdin": subprocess.DEVNULL}
	if os.name == "nt":
		kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
		try:
			si = subprocess.STARTUPINFO()
			si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
			si.wShowWindow = 0  # SW_HIDE
			kwargs["startupinfo"] = si
		except Exception:
			pass
	return kwargs


# ----------------------------------------------------------------------
# Local Binary Discovery & Automatic Zero-Click FFmpeg / yt-dlp Provisioner
# ----------------------------------------------------------------------
def _is_windows_64bit_os():
	"""Detect 64-bit Windows accurately even when running inside 32-bit NVDA (WOW64)."""
	for env_k in ("PROCESSOR_ARCHITEW6432", "PROCESSOR_ARCHITECTURE"):
		val = (os.environ.get(env_k) or "").upper()
		if "64" in val or "ARM64" in val:
			return True
	mach = (platform.machine() or "").upper()
	return "64" in mach or platform.architecture()[0] == "64bit"


def find_binary(name):
	"""Locate ffmpeg, ffprobe, or yt-dlp in ktiktok_tools, PATH, WinGet, Scoop, or Chocolatey."""
	exe_name = f"{name}.exe" if os.name == "nt" and not name.endswith(".exe") else name

	local_candidate = os.path.join(get_tools_dir(), exe_name)
	if os.path.isfile(local_candidate) and os.path.getsize(local_candidate) > 100 * 1024:
		return local_candidate

	which_hit = shutil.which(name) or shutil.which(exe_name)
	if which_hit and os.path.isfile(which_hit):
		return which_hit

	if os.name == "nt":
		local_app = os.environ.get("LOCALAPPDATA", "")
		user_prof = os.path.expanduser("~")
		prog_data = os.environ.get("ProgramData", r"C:\ProgramData")

		search_roots = [
			os.path.join(local_app, "Microsoft", "WinGet", "Links"),
			os.path.join(local_app, "Microsoft", "WinGet", "Packages"),
			os.path.join(user_prof, "scoop", "shims"),
			os.path.join(prog_data, "chocolatey", "bin"),
		]
		for root in search_roots:
			if not root or not os.path.isdir(root):
				continue
			direct = os.path.join(root, exe_name)
			if os.path.isfile(direct):
				return direct
			if root.endswith("Packages"):
				try:
					for entry in os.scandir(root):
						if entry.is_dir() and any(k in entry.name.lower() for k in ("ffmpeg", "yt-dlp", "gyan")):
							for dirpath, _dirnames, filenames in os.walk(entry.path):
								if exe_name in filenames:
									return os.path.join(dirpath, exe_name)
				except Exception:
					pass
	return None


def get_tools_status():
	ffmpeg_path = find_binary("ffmpeg")
	ffprobe_path = find_binary("ffprobe")
	ytdlp_path = find_binary("yt-dlp")
	return {
		"ffmpeg": ffmpeg_path,
		"ffprobe": ffprobe_path,
		"ytdlp": ytdlp_path,
		"has_ffmpeg": bool(ffmpeg_path),
		"has_ffprobe": bool(ffprobe_path),
		"has_ytdlp": bool(ytdlp_path),
	}


def _bootstrap_compact_ffmpeg_windows(status_cb=None):
	"""
	Automatically provision standalone ffmpeg.exe (~26MB) from official PyPI imageio-ffmpeg wheel
	(WOW64-aware, with fallback to gyan.dev essentials) into %APPDATA%\\nvda\\ktiktok_tools\\ffmpeg.exe.
	"""
	if is_secure_screen():
		return None
	if os.name != "nt":
		return find_binary("ffmpeg")

	with _ffmpeg_install_lock:
		existing = find_binary("ffmpeg")
		if existing:
			return existing

		tools_dir = get_tools_dir()
		ffmpeg_dest = os.path.join(tools_dir, "ffmpeg.exe")

		if callable(status_cb):
			status_cb("Lần đầu tải: đang tự động kích hoạt bộ chuẩn hóa video H.264 & xóa dấu vết...")

		# Fast Path 1: ~26MB official imageio-ffmpeg wheel on files.pythonhosted.org CDN
		try:
			arch_tag = "win_amd64" if _is_windows_64bit_os() else "win32"
			req = urllib.request.Request(
				PYPI_IMAGEIO_FFMPEG_JSON,
				headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
			)
			with urllib.request.urlopen(req, timeout=12, context=_make_ssl_context()) as resp:
				pkg_data = json.loads(_read_http_body(resp).decode("utf-8", errors="replace"))

			whl_url = ""
			url_lists = [pkg_data.get("urls") or []]
			releases = pkg_data.get("releases") or {}
			def _ver_tuple(v_str):
				return tuple(int(p) if p.isdigit() else 0 for p in re.findall(r"\d+", str(v_str)))
			for ver_key in sorted(releases.keys(), key=_ver_tuple, reverse=True)[:5]:
				url_lists.append(releases.get(ver_key) or [])

			for entries in url_lists:
				for item in entries:
					fn = str(item.get("filename") or "")
					if fn.endswith(".whl") and arch_tag in fn:
						whl_url = str(item.get("url") or "")
						break
				if whl_url:
					break

			if whl_url:
				whl_tmp = os.path.join(tools_dir, f"imageio_ffmpeg_{threading.get_ident()}.whl")
				_stream_url_to_file(whl_url, whl_tmp, headers={"Referer": "https://pypi.org/"}, timeout=75, max_total_sec=120)
				try:
					with zipfile.ZipFile(whl_tmp, "r") as zf:
						for member in zf.namelist():
							low_m = os.path.basename(member).lower()
							if low_m.startswith("ffmpeg") and low_m.endswith(".exe") and ".." not in member:
								tmp_exe = f"{ffmpeg_dest}.{threading.get_ident()}.tmp"
								with zf.open(member) as src, open(tmp_exe, "wb") as dst:
									shutil.copyfileobj(src, dst)
								os.replace(tmp_exe, ffmpeg_dest)
								break
				finally:
					try:
						if os.path.exists(whl_tmp):
							os.remove(whl_tmp)
					except Exception:
						pass

				if os.path.isfile(ffmpeg_dest) and os.path.getsize(ffmpeg_dest) > 1024 * 1024:
					return ffmpeg_dest
		except Exception as e:
			log.debugWarning(f"kTikTok fast PyPI ffmpeg bootstrap fallback: {e}")

		# Fallback Path 2: gyan.dev ffmpeg-release-essentials.zip
		try:
			zip_dest = os.path.join(tools_dir, f"ffmpeg_essentials_{threading.get_ident()}.zip")
			_stream_url_to_file(FFMPEG_WIN_ZIP_URL, zip_dest, headers={"Referer": "https://www.gyan.dev/"}, timeout=120, max_total_sec=180)
			try:
				with zipfile.ZipFile(zip_dest, "r") as zf:
					for member in zf.namelist():
						base = os.path.basename(member).lower()
						if base in ("ffmpeg.exe", "ffprobe.exe") and ".." not in member:
							target_bin = os.path.join(tools_dir, base)
							tmp_bin = f"{target_bin}.{threading.get_ident()}.tmp"
							with zf.open(member) as src, open(tmp_bin, "wb") as dst:
								shutil.copyfileobj(src, dst)
							os.replace(tmp_bin, target_bin)
			finally:
				try:
					if os.path.exists(zip_dest):
						os.remove(zip_dest)
				except Exception:
					pass
		except Exception as e:
			log.debugWarning(f"kTikTok gyan ffmpeg bootstrap failed: {e}")

		return find_binary("ffmpeg")


def _bootstrap_ytdlp_windows(status_cb=None, force_update=False):
	"""Automatically provision or self-update standalone yt-dlp.exe on Windows."""
	global _ytdlp_updated_once
	if is_secure_screen():
		return None
	if os.name != "nt":
		return find_binary("yt-dlp")
	with _ffmpeg_install_lock:
		existing = find_binary("yt-dlp")
		if existing and not force_update:
			return existing
		if existing and force_update and not _ytdlp_updated_once:
			_ytdlp_updated_once = True
			try:
				subprocess.run(
					[existing, "-U"],
					capture_output=True,
					timeout=45,
					**_hidden_subprocess_kwargs(),
				)
				return existing
			except Exception:
				pass
		if existing:
			return existing
		tools_dir = get_tools_dir()
		ytdlp_dest = os.path.join(tools_dir, "yt-dlp.exe")
		if callable(status_cb):
			status_cb("Video hạn chế nút tải: đang kích hoạt bộ giải mã luồng phát trực tiếp...")
		try:
			_stream_url_to_file(YTDLP_WIN_URL, ytdlp_dest, headers={"Referer": "https://github.com/"}, timeout=75, max_total_sec=110)
			if os.path.isfile(ytdlp_dest) and os.path.getsize(ytdlp_dest) > 512 * 1024:
				_ytdlp_updated_once = True
				return ytdlp_dest
		except Exception as e:
			log.debugWarning(f"kTikTok yt-dlp auto-bootstrap failed: {e}")
		return find_binary("yt-dlp")


# ----------------------------------------------------------------------
# URL Extraction, Anonymous Unwrapping & Personal Sharer ID Stripping
# ----------------------------------------------------------------------
def build_url_from_video_id(video_id, creator_handle="", is_photo=False):
	"""Construct canonical TikTok video/photo URL from 17..21-digit ID and optional @handle."""
	vid = str(video_id or "").strip()
	if not re.fullmatch(r"\d{17,21}", vid):
		return ""
	handle = str(creator_handle or "").strip().lstrip("@").split("/")[0].split("?")[0]
	if not handle or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", handle):
		handle = "_"
	kind = "photo" if is_photo else "video"
	return f"https://www.tiktok.com/@{handle}/{kind}/{vid}"


def extract_aweme_id_from_url_or_text(text):
	if not text:
		return ""
	s = str(text).strip()
	m_path = re.search(r"/(?:video|photo|v|embed/v2|embed)/(\d{17,21})\b", s, re.IGNORECASE)
	if m_path:
		return m_path.group(1)
	m_q = re.search(r"(?:item_id|modal_id)=(\d{17,21})\b", s, re.IGNORECASE)
	if m_q:
		return m_q.group(1)
	m_id = AWEME_ID_RE.search(s)
	return m_id.group(1) if m_id else ""


def extract_tiktok_url_from_text(text):
	"""Extract the first valid TikTok URL or construct one if a raw 18..20-digit ID is found."""
	if not text:
		return ""
	s = str(text).strip()
	m = TIKTOK_URL_RE.search(s)
	if m:
		raw = m.group(0).rstrip(".,;:!?)]}\"'")
		return clean_tiktok_share_url(raw)
	if re.fullmatch(r"\d{18,20}", s):
		return build_url_from_video_id(s)
	return ""


def is_specific_video_url(url):
	"""Return True if URL points to a specific TikTok video, photo post, or short share link."""
	if not url:
		return False
	low = url.lower()
	if any(host in low for host in ("vm.tiktok.com/", "vt.tiktok.com/", "tiktok.com/t/")):
		return True
	if re.search(r"tiktok\.com/@[^/?#\s]+/(?:video|photo)/\d+", low):
		return True
	if re.search(r"tiktok\.com/(?:v|embed/v2|embed|video|photo|share/video|share/photo)/\d+", low):
		return True
	if "item_id=" in low or "modal_id=" in low:
		return True
	return False


def clean_tiktok_share_url(url):
	"""Strip all TikTok tracking parameters (?is_from_webapp=1&sender_device=pc&u_code=...)."""
	if not url:
		return ""
	url = str(url).strip()
	try:
		parsed = urllib.parse.urlsplit(url)
		if not parsed.scheme:
			url = "https://" + url.lstrip("/")
			parsed = urllib.parse.urlsplit(url)

		# Convert modal_id / item_id query links into direct /video/<id> URLs if needed
		if parsed.query and "/video/" not in parsed.path and "/photo/" not in parsed.path:
			qs = urllib.parse.parse_qs(parsed.query)
			for key in ("item_id", "modal_id"):
				if key in qs and qs[key] and re.fullmatch(r"\d{17,21}", qs[key][0]):
					handle_match = re.search(r"/@([A-Za-z0-9_.-]+)", parsed.path)
					handle = handle_match.group(1) if handle_match else "_"
					return f"https://www.tiktok.com/@{handle}/video/{qs[key][0]}"

		# Normalize /share/video/<id> or /v/<id>.html into canonical /@_/video/<id>
		m_v = re.search(r"^/(?:v|share/video)/(\d{17,21})(?:\.html)?/?$", parsed.path, re.IGNORECASE)
		if m_v:
			return f"https://www.tiktok.com/@_/video/{m_v.group(1)}"

		clean_path = parsed.path.rstrip("/") if parsed.path != "/" else parsed.path
		host = parsed.netloc.lower()
		if host in ("m.tiktok.com", "tiktok.com") and ("/video/" in clean_path or "/photo/" in clean_path):
			host = "www.tiktok.com"
		return urllib.parse.urlunsplit((parsed.scheme, host or parsed.netloc, clean_path, "", ""))
	except Exception:
		return url.split("?")[0]


# ----------------------------------------------------------------------
# SSL & HTTP Helpers
# ----------------------------------------------------------------------
def _make_ssl_context():
	try:
		return ssl.create_default_context()
	except Exception:
		return ssl._create_unverified_context()


def _read_http_body(resp):
	raw = resp.read()
	enc = (resp.headers.get("Content-Encoding") or "").lower()
	if "gzip" in enc:
		try:
			raw = gzip.decompress(raw)
		except Exception:
			pass
	return raw


def resolve_short_url(url, timeout=12):
	"""
	Expand short share links (vt.tiktok.com, vm.tiktok.com, tiktok.com/t/) using an ephemeral
	cookie-less client and immediately strip ALL personal sharer identifiers (user_id, sec_user_id,
	u_code, share_link_id, checksum, _t, _r) so the user's real TikTok account is NEVER exposed.
	"""
	url = clean_tiktok_share_url(url)
	low = url.lower()
	if not any(h in low for h in ("vm.tiktok.com", "vt.tiktok.com", "tiktok.com/t/")):
		return url
	try:
		empty_jar = http.cookiejar.CookieJar()
		opener = urllib.request.build_opener(
			urllib.request.HTTPCookieProcessor(empty_jar),
			urllib.request.HTTPSHandler(context=_make_ssl_context()),
		)
		req = urllib.request.Request(
			url,
			headers={
				"User-Agent": USER_AGENT,
				"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
			},
		)
		with opener.open(req, timeout=timeout) as resp:
			final_url = resp.geturl() or url
			if final_url == url or not is_specific_video_url(final_url):
				body_head = _read_http_body(resp)[:8192].decode("utf-8", errors="ignore")
				m_canon = re.search(r"https?://(?:www\.)?tiktok\.com/@[^\"'<>?\s]+/(?:video|photo)/\d{17,21}", body_head)
				if m_canon:
					final_url = m_canon.group(0)
			return clean_tiktok_share_url(final_url)
	except Exception as e:
		log.debugWarning(f"kTikTok resolve_short_url failed: {e}")
		return url


def anonymize_tiktok_url_sync(url, timeout=10):
	"""Expand short links and return a 100% de-identified canonical TikTok URL with zero account trace."""
	if not url:
		return ""
	expanded = resolve_short_url(url, timeout=timeout)
	return clean_tiktok_share_url(expanded)


# ----------------------------------------------------------------------
# Clean Filename Sanitizer & Atomic Path Reservation
# ----------------------------------------------------------------------
_PLATFORM_NOISE_RE = re.compile(
	r"(?:https?://\S+|www\.\S+|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|"
	r"(?:\+?84|0)[\s.-]*(?:\d[\s.-]*){8,10}|"
	r"@[A-Za-z0-9_.-]+|#[A-Za-z0-9_\u00C0-\u1EF9]+|\b\d{7,}\b|"
	r"\btik\s*tok\b|\bcap\s*cut\b|\bediting\s+made\s+easy\b|\bfyp\b|\bxuhuong\b|\bviral\b|\bfor\s*you\b|"
	r"\bpaid\s*partnership\b|\bcontains\s+ai-generated\s+media\b|\bai-generated\b)",
	re.IGNORECASE,
)


def build_clean_filename(title="", ext=".mp4", mode="clean_timestamp", prefix="Video"):
	stamp = time.strftime("%Y%m%d_%H%M%S")
	if ext and not ext.startswith("."):
		ext = "." + ext

	if mode == "clean_title" and title:
		norm_title = unicodedata.normalize("NFKC", str(title))
		cleaned = _PLATFORM_NOISE_RE.sub(" ", norm_title)
		cleaned = re.sub(r"[<>:\"/\\|?*\x00-\x1f]", " ", cleaned)
		cleaned = re.sub(r"\s+", " ", cleaned).strip(" .-_")
		if cleaned.upper() in WINDOWS_RESERVED_NAMES:
			cleaned = f"{prefix}_{cleaned}"
		if len(cleaned) >= 3:
			cleaned = cleaned[:75].strip(" .-_")
			if cleaned and cleaned.upper() not in WINDOWS_RESERVED_NAMES:
				return f"{cleaned}_{stamp}{ext}"

	return f"{prefix}_{stamp}{ext}"


def _unique_filepath(directory, filename):
	global _unique_seq
	os.makedirs(directory, exist_ok=True)
	base, ext = os.path.splitext(filename)
	if base.upper() in WINDOWS_RESERVED_NAMES:
		base = f"Media_{base}"
	with _download_lock:
		candidate = os.path.join(directory, f"{base}{ext}")
		if not os.path.exists(candidate) and not os.path.exists(candidate + ".part"):
			return candidate
		_unique_seq += 1
		idx = 1
		while True:
			candidate = os.path.join(directory, f"{base}_{idx}{ext}")
			if not os.path.exists(candidate) and not os.path.exists(candidate + ".part"):
				return candidate
			idx += 1
			if idx > 9999:
				return os.path.join(directory, f"{base}_{_unique_seq}_{int(time.time() * 1000)}{ext}")


# ----------------------------------------------------------------------
# Binary Format Detection, ISO-BMFF Track Validator & Pure-Python Sanitizers
# ----------------------------------------------------------------------
def detect_media_format_from_file(filepath):
	"""Inspect leading magic bytes to accurately classify mp4/m4a/webm/mkv/mp3/webp/png/jpeg/gif/text."""
	try:
		with open(filepath, "rb") as f:
			head = f.read(64)
	except Exception:
		return "unknown"
	if len(head) < 4:
		return "unknown"

	stripped_head = head.lstrip()
	if stripped_head.startswith((b"<!DOCTYPE", b"<!doctype", b"<html", b"<HTML", b"<?xml", b"<Error", b"{\"code\"", b"{\"status")):
		return "text_error"

	if head.startswith(b"\xff\xd8\xff"):
		return "jpeg"
	if head.startswith(b"\x89PNG\r\n\x1a\n"):
		return "png"
	if head.startswith((b"GIF87a", b"GIF89a")):
		return "gif"
	if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
		return "webp"
	if head[:4] == b"\x1a\x45\xdf\xa3":
		return "webm"
	if head[:3] == b"FLV":
		return "flv"
	if head[:3] == b"ID3" or (head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
		return "mp3"
	if len(head) >= 8 and head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"styp"):
		if len(head) >= 12 and head[4:8] == b"ftyp":
			major = head[8:12]
			if major in (b"M4A ", b"M4B "):
				return "m4a"
		return "mp4"
	if head[:4] == b"OggS":
		return "ogg"
	if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE":
		return "wav"
	return "unknown"


def _mp4_has_video_track_pure_python(filepath):
	"""
	Inspect ISO-BMFF (MP4/MOV) moov -> trak -> mdia -> hdlr boxes in pure Python (<0.4ms)
	to verify whether an 'mp4' container genuinely contains a 'vide' video stream vs audio-only!
	Returns True (has video), False (parsed moov cleanly and ONLY audio/other tracks exist), or None (indeterminate).
	"""
	try:
		fsize = os.path.getsize(filepath)
		if fsize < 64:
			return False
		with open(filepath, "rb") as f:
			found_moov = False
			found_vide = False
			found_any_hdlr = False
			for b_off, b_size, h_size, b_type in _iter_mp4_boxes(f, 0, fsize):
				if b_type == b"moov":
					found_moov = True
					for s_off, s_size, sh_size, s_type in _iter_mp4_boxes(f, b_off + h_size, b_off + b_size):
						if s_type == b"trak":
							for t_off, t_size, th_size, t_type in _iter_mp4_boxes(f, s_off + sh_size, s_off + s_size):
								if t_type == b"mdia":
									for m_off, m_size, mh_size, m_type in _iter_mp4_boxes(f, t_off + th_size, t_off + t_size):
										if m_type == b"hdlr" and (m_size - mh_size) >= 12:
											f.seek(m_off + mh_size + 8)
											handler_type = f.read(4)
											found_any_hdlr = True
											if handler_type == b"vide":
												found_vide = True
												return True
			if found_moov and found_any_hdlr:
				return found_vide
	except Exception:
		pass
	return None


def validate_downloaded_media_file(filepath, expected_kind="any"):
	"""
	Verify downloaded file integrity so HTML/XML/JSON error pages, truncated stubs, or audio-only
	streams disguised as .mp4 NEVER pass as valid video downloads.
	expected_kind: 'video' | 'audio' | 'image' | 'any'
	"""
	if not filepath or not os.path.isfile(filepath):
		return False, "Tệp tải về không tồn tại."
	try:
		fsize = os.path.getsize(filepath)
	except Exception:
		return False, "Không đọc được kích thước tệp."

	if fsize < 512:
		return False, "Dữ liệu tải về quá nhỏ hoặc luồng tải đã hết hạn."

	fmt = detect_media_format_from_file(filepath)
	if fmt == "text_error":
		return False, "Máy chủ trả về trang lỗi HTML/JSON thay vì dữ liệu đa phương tiện."

	if expected_kind == "video":
		if fsize < 8 * 1024:
			return False, "Luồng video tải về không đầy đủ (<8KB)."
		if fmt in ("mp3", "m4a", "ogg", "wav", "jpeg", "png", "webp", "gif", "unknown"):
			return False, f"Luồng trả về không phải video hợp lệ (định dạng thực tế: {fmt})."
		if fmt == "mp4":
			has_vid = _mp4_has_video_track_pure_python(filepath)
			if has_vid is False:
				return False, "Luồng MP4 chỉ chứa âm thanh, không có khung hình video."
		return True, fmt

	if expected_kind == "audio":
		if fsize < 2 * 1024:
			return False, "Tệp âm thanh quá nhỏ."
		if fmt in ("jpeg", "png", "webp", "gif"):
			return False, "Luồng trả về là hình ảnh thay vì âm thanh."
		return True, fmt

	if expected_kind == "image":
		if fmt not in ("jpeg", "png", "webp", "gif"):
			return False, f"Tệp ảnh không hợp lệ ({fmt})."
		return True, fmt

	return True, fmt


def sanitize_jpeg_metadata_inplace(filepath):
	"""Strip EXIF / XMP / IPTC / APP1..APP15 and COM comment segments from JPEG files."""
	try:
		with open(filepath, "rb") as f:
			data = f.read()
		if len(data) < 4 or not data.startswith(b"\xff\xd8"):
			return False
		out = bytearray(b"\xff\xd8")
		pos = 2
		n = len(data)
		stripped = False
		while pos < n:
			if data[pos] != 0xFF:
				out.extend(data[pos:])
				break
			while pos < n and data[pos] == 0xFF:
				pos += 1
			if pos >= n:
				break
			marker = data[pos]
			pos += 1
			if marker == 0xD9:  # EOI
				out.extend(b"\xff\xd9")
				break
			if marker == 0xDA:  # SOS -> raw compressed scan follows to EOF
				if pos + 2 > n:
					break
				out.extend(b"\xff\xda")
				out.extend(data[pos:])
				break
			if marker in (0x01,) or (0xD0 <= marker <= 0xD7):
				out.extend(bytes([0xFF, marker]))
				continue
			if pos + 2 > n:
				break
			seg_len = struct.unpack(">H", data[pos:pos + 2])[0]
			if seg_len < 2 or pos + seg_len > n:
				out.extend(bytes([0xFF, marker]))
				out.extend(data[pos:])
				break
			if (0xE1 <= marker <= 0xEF) or marker == 0xFE:
				stripped = True
			else:
				out.extend(bytes([0xFF, marker]))
				out.extend(data[pos:pos + seg_len])
			pos += seg_len

		if stripped and len(out) > 64:
			tmp = filepath + ".cleanjpg"
			with open(tmp, "wb") as wf:
				wf.write(out)
			os.replace(tmp, filepath)
			return True
	except Exception as e:
		log.debugWarning(f"kTikTok sanitize_jpeg_metadata_inplace warning: {e}")
	return False


def _iter_mp4_boxes(f, start_offset, end_offset):
	pos = start_offset
	while pos + 8 <= end_offset:
		f.seek(pos)
		hdr = f.read(8)
		if len(hdr) < 8:
			break
		size32, box_type = struct.unpack(">I4s", hdr)
		header_size = 8
		if size32 == 1:
			ext = f.read(8)
			if len(ext) < 8:
				break
			box_size = struct.unpack(">Q", ext)[0]
			header_size = 16
		elif size32 == 0:
			box_size = end_offset - pos
		else:
			box_size = size32

		if box_size < header_size or pos + box_size > end_offset:
			break

		yield pos, box_size, header_size, box_type
		pos += box_size


def _parse_mvhd_duration(f, mvhd_offset, mvhd_size, header_size):
	try:
		payload_pos = mvhd_offset + header_size
		if mvhd_size - header_size < 20:
			return 0.0
		f.seek(payload_pos)
		ver_flags = f.read(4)
		version = ver_flags[0]
		if version == 1:
			data = f.read(28)
			if len(data) < 28:
				return 0.0
			timescale, duration = struct.unpack(">IQ", data[16:28])
		else:
			data = f.read(16)
			if len(data) < 16:
				return 0.0
			timescale, duration = struct.unpack(">II", data[8:16])
		if timescale > 0 and duration > 0:
			return float(duration) / float(timescale)
	except Exception:
		pass
	return 0.0


def _wipe_box_to_free(f, box_offset, box_size, header_size):
	f.seek(box_offset + 4)
	f.write(b"free")
	payload_start = box_offset + header_size
	remaining = box_size - header_size
	f.seek(payload_start)
	zero_chunk = b"\x00" * min(65536, max(0, remaining))
	while remaining > 0:
		step = min(len(zero_chunk), remaining)
		f.write(zero_chunk[:step])
		remaining -= step


def scrub_filesystem_traces(filepath):
	"""
	Remove OS-level personal/referrer traces on downloaded files:
	1. Deletes Windows NTFS ':Zone.Identifier' Alternate Data Stream.
	2. Normalizes file access/modification timestamps to whole-minute precision.
	"""
	if not filepath or not os.path.exists(filepath):
		return
	if os.name == "nt":
		try:
			ads_path = f"{filepath}:Zone.Identifier"
			if os.path.exists(ads_path):
				os.remove(ads_path)
		except Exception:
			pass
	try:
		if os.path.isfile(filepath):
			clean_ts = float((int(time.time()) // 60) * 60)
			os.utime(filepath, (clean_ts, clean_ts))
	except Exception:
		pass


def sanitize_png_metadata_inplace(filepath):
	"""Strip tEXt, zTXt, iTXt, eXIf, and tIME metadata chunks from PNG files while preserving pixels."""
	try:
		with open(filepath, "rb") as f:
			data = f.read()
		if len(data) < 33 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
			return False
		drop_chunks = {b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"}
		out = bytearray(b"\x89PNG\r\n\x1a\n")
		pos = 8
		n = len(data)
		stripped = False
		while pos + 12 <= n:
			length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
			chunk_end = pos + 12 + length
			if chunk_end > n:
				out.extend(data[pos:])
				break
			if ctype in drop_chunks:
				stripped = True
			else:
				out.extend(data[pos:chunk_end])
			pos = chunk_end
			if ctype == b"IEND":
				break
		if stripped and len(out) >= 33:
			tmp = filepath + ".cleanpng"
			with open(tmp, "wb") as wf:
				wf.write(out)
			os.replace(tmp, filepath)
			return True
	except Exception as e:
		log.debugWarning(f"kTikTok sanitize_png_metadata_inplace warning: {e}")
	return False


def sanitize_webp_metadata_inplace(filepath):
	"""Strip EXIF and XMP RIFF chunks from WebP images and update RIFF header size."""
	try:
		with open(filepath, "rb") as f:
			data = f.read()
		if len(data) < 16 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
			return False
		body = bytearray(b"WEBP")
		pos = 12
		n = len(data)
		stripped = False
		while pos + 8 <= n:
			fourcc = data[pos:pos + 4]
			csize = struct.unpack("<I", data[pos + 4:pos + 8])[0]
			padded = csize + (csize & 1)
			end = pos + 8 + padded
			if end > n:
				body.extend(data[pos:])
				break
			if fourcc in (b"EXIF", b"XMP "):
				stripped = True
			elif fourcc == b"VP8X" and csize >= 10:
				chunk = bytearray(data[pos:end])
				chunk[8] &= ~(0x08 | 0x04)
				body.extend(chunk)
			else:
				body.extend(data[pos:end])
			pos = end
		if stripped and len(body) > 8:
			out = bytearray(b"RIFF") + struct.pack("<I", len(body)) + body
			tmp = filepath + ".cleanwebp"
			with open(tmp, "wb") as wf:
				wf.write(out)
			os.replace(tmp, filepath)
			return True
	except Exception as e:
		log.debugWarning(f"kTikTok sanitize_webp_metadata_inplace warning: {e}")
	return False


def sanitize_mp3_metadata_inplace(filepath):
	"""Pure-Python MP3 tag wiper: strips leading ID3v2 headers and trailing ID3v1 / APEv2 personal tags."""
	try:
		with open(filepath, "rb") as f:
			data = f.read()
		if len(data) < 32:
			return False
		start = 0
		end = len(data)
		changed = False
		while end - start >= 10 and data[start:start + 3] == b"ID3":
			flags = data[start + 5]
			sz_bytes = data[start + 6:start + 10]
			if any(b & 0x80 for b in sz_bytes):
				break
			tag_sz = ((sz_bytes[0] & 0x7F) << 21) | ((sz_bytes[1] & 0x7F) << 14) | ((sz_bytes[2] & 0x7F) << 7) | (sz_bytes[3] & 0x7F)
			footer = 10 if (flags & 0x10) else 0
			step = 10 + tag_sz + footer
			if start + step >= end:
				break
			start += step
			changed = True
		if end - start > 128 and data[end - 128:end - 125] == b"TAG":
			end -= 128
			changed = True
		if end - start > 32 and data[end - 32:end - 24] == b"APETAGEX":
			ape_sz = struct.unpack("<I", data[end - 20:end - 16])[0]
			ape_flags = struct.unpack("<I", data[end - 12:end - 8])[0]
			hdr_extra = 32 if (ape_flags & (1 << 31)) else 0
			if 32 <= (ape_sz + hdr_extra) < (end - start):
				end -= (ape_sz + hdr_extra)
				changed = True
		if changed and (end - start) >= 32:
			tmp = filepath + ".cleanmp3"
			with open(tmp, "wb") as wf:
				wf.write(data[start:end])
			os.replace(tmp, filepath)
			return True
	except Exception as e:
		log.debugWarning(f"kTikTok sanitize_mp3_metadata_inplace warning: {e}")
	return False


def _zero_fullbox_timestamps(f, box_offset, box_size, header_size):
	"""Zero creation_time and modification_time inside MP4 FullBoxes (mvhd, tkhd, mdhd) without touching duration."""
	payload = box_offset + header_size
	if box_size - header_size < 12:
		return False
	f.seek(payload)
	vf = f.read(4)
	if len(vf) < 4:
		return False
	ver = vf[0]
	if ver == 1:
		if box_size - header_size < 20:
			return False
		f.seek(payload + 4)
		f.write(b"\x00" * 16)
		return True
	else:
		f.seek(payload + 4)
		f.write(b"\x00" * 8)
		return True


def sanitize_mp4_atoms_inplace(filepath):
	"""
	Forensic Pure-Python MP4/M4A binary sanitizer:
	1. Wipes top-level, moov-level, trak-level, and mdia-level 'udta', 'meta', 'uuid', 'chpl', and 'Xtra'
	   personal/account/tracking boxes to zeroed 'free' atoms without altering stco/co64 chunk offsets.
	2. Zeros exact creation_time & modification_time timestamps inside 'mvhd', 'tkhd', and 'mdhd'.
	3. Truncates any non-ISO-BMFF trailing tracking bytes appended after the final top-level box.
	"""
	wiped = 0
	duration_sec = 0.0
	if not filepath or not os.path.isfile(filepath):
		return wiped, duration_sec

	target_types = {b"udta", b"meta", b"uuid", b"chpl", b"Xtra"}
	try:
		file_size = os.path.getsize(filepath)
		if file_size < 32:
			return wiped, duration_sec

		with open(filepath, "r+b") as f:
			top_boxes = list(_iter_mp4_boxes(f, 0, file_size))
			if not any(bt in (b"ftyp", b"moov", b"mdat") for _, _, _, bt in top_boxes):
				return wiped, duration_sec

			last_valid_end = 0
			for b_off, b_size, h_size, b_type in top_boxes:
				last_valid_end = b_off + b_size
				if b_type in target_types:
					_wipe_box_to_free(f, b_off, b_size, h_size)
					wiped += 1
				elif b_type == b"moov":
					moov_start = b_off + h_size
					moov_end = b_off + b_size
					sub_boxes = list(_iter_mp4_boxes(f, moov_start, moov_end))
					for s_off, s_size, sh_size, s_type in sub_boxes:
						if s_type == b"mvhd":
							d = _parse_mvhd_duration(f, s_off, s_size, sh_size)
							if d > 0:
								duration_sec = d
							if _zero_fullbox_timestamps(f, s_off, s_size, sh_size):
								wiped += 1
						elif s_type in target_types:
							_wipe_box_to_free(f, s_off, s_size, sh_size)
							wiped += 1
						elif s_type == b"trak":
							trak_boxes = list(_iter_mp4_boxes(f, s_off + sh_size, s_off + s_size))
							for t_off, t_size, th_size, t_type in trak_boxes:
								if t_type in target_types:
									_wipe_box_to_free(f, t_off, t_size, th_size)
									wiped += 1
								elif t_type == b"tkhd":
									if _zero_fullbox_timestamps(f, t_off, t_size, th_size):
										wiped += 1
								elif t_type == b"mdia":
									mdia_boxes = list(_iter_mp4_boxes(f, t_off + th_size, t_off + t_size))
									for m_off, m_size, mh_size, m_type in mdia_boxes:
										if m_type in target_types:
											_wipe_box_to_free(f, m_off, m_size, mh_size)
											wiped += 1
										elif m_type == b"mdhd":
											if _zero_fullbox_timestamps(f, m_off, m_size, mh_size):
												wiped += 1

			if 32 <= last_valid_end < file_size:
				f.truncate(last_valid_end)
				wiped += 1
			f.flush()
	except Exception as e:
		log.debugWarning(f"kTikTok sanitize_mp4_atoms_inplace warning: {e}")

	scrub_filesystem_traces(filepath)
	return wiped, duration_sec


# ----------------------------------------------------------------------
# FFmpeg Probing, Universal H.264 Normalizer & Precision Outro Detector
# ----------------------------------------------------------------------
def probe_video_info(filepath, ffmpeg_bin=None):
	info = {
		"width": 0,
		"height": 0,
		"duration": 0.0,
		"has_audio": False,
		"has_video": False,
		"video_codec": "",
		"video_tag": "",
	}
	if not filepath or not os.path.isfile(filepath):
		return info

	ffprobe_bin = find_binary("ffprobe")
	if ffprobe_bin:
		try:
			proc = subprocess.run(
				[ffprobe_bin, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", filepath],
				capture_output=True,
				text=True,
				encoding="utf-8",
				errors="replace",
				timeout=15,
				**_hidden_subprocess_kwargs(),
			)
			if proc.returncode == 0 and proc.stdout:
				data = json.loads(proc.stdout)
				fmt_dur = float((data.get("format") or {}).get("duration") or 0.0)
				if fmt_dur > 0:
					info["duration"] = fmt_dur
				has_audio = False
				has_video = False
				for st in data.get("streams") or []:
					ctype = st.get("codec_type")
					if ctype == "video" and not has_video:
						has_video = True
						info["video_codec"] = str(st.get("codec_name") or "").lower()
						info["video_tag"] = str(st.get("codec_tag_string") or "").lower()
						info["width"] = int(st.get("width") or 0)
						info["height"] = int(st.get("height") or 0)
						if info["duration"] <= 0 and st.get("duration"):
							info["duration"] = float(st["duration"])
					elif ctype == "audio":
						has_audio = True
				info["has_audio"] = has_audio
				info["has_video"] = has_video
				if has_video or has_audio:
					return info
		except Exception:
			pass

	ffmpeg_bin = ffmpeg_bin or find_binary("ffmpeg")
	if ffmpeg_bin:
		try:
			proc = subprocess.run(
				[ffmpeg_bin, "-hide_banner", "-i", filepath],
				capture_output=True,
				text=True,
				encoding="utf-8",
				errors="replace",
				timeout=12,
				**_hidden_subprocess_kwargs(),
			)
			stderr = proc.stderr or ""
			m_dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
			if m_dur:
				info["duration"] = (
					int(m_dur.group(1)) * 3600
					+ int(m_dur.group(2)) * 60
					+ float(m_dur.group(3))
				)
			m_vc = re.search(r"Stream\s+#\d+:\d+.*Video:\s*([A-Za-z0-9_]+)(?:[^\n]*?\(([A-Za-z0-9_]{3,5})\s*/)?", stderr)
			if m_vc:
				info["video_codec"] = (m_vc.group(1) or "").lower()
				if m_vc.group(2):
					info["video_tag"] = m_vc.group(2).lower()
			m_res = re.search(r"Stream\s+#\d+:\d+.*Video:.*?,\s*(\d{2,5})x(\d{2,5})\b", stderr)
			if m_res:
				info["width"] = int(m_res.group(1))
				info["height"] = int(m_res.group(2))
				info["has_video"] = True
			else:
				info["has_video"] = bool(re.search(r"Stream\s+#\d+:\d+.*Video:", stderr))
			info["has_audio"] = bool(re.search(r"Stream\s+#\d+:\d+.*Audio:", stderr))
		except Exception:
			pass

	if not info["has_video"]:
		pv = _mp4_has_video_track_pure_python(filepath)
		if pv is True:
			info["has_video"] = True

	if info["duration"] <= 0:
		try:
			with open(filepath, "rb") as f:
				fsize = os.path.getsize(filepath)
				for b_off, b_size, h_size, b_type in _iter_mp4_boxes(f, 0, fsize):
					if b_type == b"moov":
						for s_off, s_size, sh_size, s_type in _iter_mp4_boxes(f, b_off + h_size, b_off + b_size):
							if s_type == b"mvhd":
								info["duration"] = _parse_mvhd_duration(f, s_off, s_size, sh_size)
								break
		except Exception:
			pass

	return info


def detect_tiktok_outro_cut_time(filepath, duration, ffmpeg_bin=None):
	"""
	Precision Closing Logo Card Detector (v3.3.0):
	Scans only the final 3.8s for genuine pure-dark CapCut/TikTok logo end-cards
	(pix_th=0.11, pic_th=0.90) corroborated by either a hard scene cut (scene > 0.28)
	or trailing audio silence (-38dB), preventing false cuts on dark/night scenes.
	"""
	ffmpeg_bin = ffmpeg_bin or find_binary("ffmpeg")
	if not ffmpeg_bin or duration < 5.5:
		return None

	tail_window = min(3.9, max(2.2, duration * 0.32))
	scan_start = max(0.0, duration - tail_window)

	try:
		vf_expr = "blackdetect=d=0.35:pix_th=0.11:pic_th=0.90,select='gt(scene,0.28)',showinfo"
		cmd = [
			ffmpeg_bin,
			"-hide_banner",
			"-ss", f"{scan_start:.3f}",
			"-i", filepath,
			"-vf", vf_expr,
			"-af", "silencedetect=n=-38dB:d=0.35",
			"-f", "null",
			"-",
		]
		proc = subprocess.run(
			cmd,
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			timeout=20,
			**_hidden_subprocess_kwargs(),
		)
		stderr = proc.stderr or ""

		black_matches = list(
			re.finditer(
				r"black_start:(\d+(?:\.\d+)?)(?:\s+black_end:(\d+(?:\.\d+)?)\s+black_duration:(\d+(?:\.\d+)?))?",
				stderr,
			)
		)
		scene_times = [
			scan_start + float(m.group(1))
			for m in re.finditer(r"pts_time:(\d+(?:\.\d+)?)", stderr)
		]
		silence_starts = [
			scan_start + float(m.group(1))
			for m in re.finditer(r"silence_start:\s*(\d+(?:\.\d+)?)", stderr)
		]

		for m in black_matches:
			b_start = scan_start + float(m.group(1))
			b_end = (scan_start + float(m.group(2))) if m.group(2) else duration
			b_dur = float(m.group(3)) if m.group(3) else max(0.0, duration - b_start)
			if (duration - 3.6) <= b_start <= (duration - 0.45) and b_end >= (duration - 0.35) and b_dur >= 0.40:
				near_scene = [st for st in scene_times if (b_start - 0.45) <= st <= (b_start + 0.25)]
				near_silence = [sil for sil in silence_starts if (b_start - 0.55) <= sil <= (b_start + 0.55)]
				if near_scene or near_silence:
					cut_at = min([b_start] + near_scene) if near_scene else b_start
					cut_at = max(2.5, round(cut_at - 0.04, 3))
					if cut_at < duration - 0.35:
						return cut_at
	except Exception as e:
		log.debugWarning(f"kTikTok detect_tiktok_outro_cut_time warning: {e}")

	return None


def _build_delogo_filter(width, height):
	if width < 120 or height < 120:
		return ""

	def _clamp_box(rx, ry, rw, rh):
		x = max(2, min(int(round(width * rx)), width - 24))
		y = max(2, min(int(round(height * ry)), height - 24))
		w = max(16, min(int(round(width * rw)), width - x - 3))
		h = max(16, min(int(round(height * rh)), height - y - 3))
		return f"delogo=x={x}:y={y}:w={w}:h={h}"

	tl = _clamp_box(0.022, 0.035, 0.32, 0.095)
	br = _clamp_box(0.64, 0.835, 0.335, 0.105)
	return f"{tl},{br}"


def _needs_h264_compatibility_transcode(info, ensure_h264=True):
	if not ensure_h264:
		return False
	vcodec = (info.get("video_codec") or "").lower()
	vtag = (info.get("video_tag") or "").lower()
	if not vcodec:
		return False
	if vcodec in ("h264", "avc", "avc1"):
		return False
	# ByteVC1 / HEVC (bvc1/hev1/hvc1), VP9, AV1 cause black screen / 0xc00d5212 on Windows Media Player & Zalo
	if vcodec in ("hevc", "h265", "bytevc1", "vp9", "vp8", "av1", "mpeg4") or vtag in ("bvc1", "hev1", "hvc1", "vp09", "av01"):
		return True
	return True


def post_process_downloaded_video(input_path, settings, status_cb=None):
	"""
	Automatically provisions FFmpeg on first run if needed, normalizes ByteVC1/HEVC -> universal H.264
	so videos never show a black screen on Windows, cuts closing logo cards, and strips 100% of metadata.
	"""
	result = {
		"trimmed_seconds": 0.0,
		"overlay_cleaned": False,
		"metadata_stripped": False,
		"h264_normalized": False,
	}

	if not os.path.isfile(input_path):
		return result

	outro_mode = settings.get("outro_mode", "smart")
	trim_sec = float(settings.get("outro_trim_seconds", 2.3) or 0.0)
	min_dur = float(settings.get("min_video_duration_for_trim", 5.5) or 5.0)
	overlay_mode = settings.get("overlay_mode", "source_clean")
	strip_meta = bool(settings.get("strip_metadata", True))
	ensure_h264 = bool(settings.get("ensure_h264", True))
	auto_ff = bool(settings.get("auto_install_ffmpeg", True))

	ffmpeg_bin = find_binary("ffmpeg")
	if not ffmpeg_bin and auto_ff and (ensure_h264 or outro_mode != "off" or overlay_mode != "source_clean" or strip_meta):
		ffmpeg_bin = _bootstrap_compact_ffmpeg_windows(status_cb=status_cb)

	if ffmpeg_bin:
		info = probe_video_info(input_path, ffmpeg_bin=ffmpeg_bin)
		if not info["has_video"]:
			return result
		duration = info["duration"]
		width = info["width"]
		height = info["height"]

		target_end = None
		if duration >= min_dur and outro_mode != "off":
			if outro_mode in ("smart", "smart_or_fixed"):
				detected_cut = detect_tiktok_outro_cut_time(input_path, duration, ffmpeg_bin=ffmpeg_bin)
				if detected_cut is not None and 2.5 <= detected_cut < (duration - 0.3):
					target_end = detected_cut
				elif outro_mode == "smart_or_fixed" and trim_sec > 0 and (duration - trim_sec) >= 3.0:
					target_end = round(duration - trim_sec, 3)
			elif outro_mode == "fixed" and trim_sec > 0 and (duration - trim_sec) >= 3.0:
				target_end = round(duration - trim_sec, 3)

		vf_parts = []
		if overlay_mode == "delogo_corners" and width >= 120 and height >= 120:
			df = _build_delogo_filter(width, height)
			if df:
				vf_parts.append(df)
		elif overlay_mode == "crop_edges" and width >= 120 and height >= 120:
			cw = max(64, (int(width * 0.92) // 2) * 2)
			ch = max(64, (int(height * 0.92) // 2) * 2)
			cx = ((width - cw) // 4) * 2
			cy = ((height - ch) // 4) * 2
			vf_parts.append(f"crop={cw}:{ch}:{cx}:{cy}")

		transcode_h264 = _needs_h264_compatibility_transcode(info, ensure_h264=ensure_h264)
		needs_reencode = bool(vf_parts) or (target_end is not None) or transcode_h264

		if needs_reencode or strip_meta:
			if transcode_h264 and callable(status_cb) and duration > 20.0:
				status_cb("Đang chuẩn hóa hình ảnh H.264 tương thích mọi máy tính...")
			tmp_out = f"{input_path}.{threading.get_ident()}.clean.mp4"
			cmd = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", input_path]

			if target_end is not None:
				cmd.extend(["-t", f"{target_end:.3f}"])

			clean_meta_flags = [
				"-fflags", "+bitexact",
				"-map_metadata", "-1",
				"-map_metadata:s:v", "-1",
				"-map_metadata:s:a", "-1",
				"-map_chapters", "-1",
				"-metadata", "title=",
				"-metadata", "artist=",
				"-metadata", "comment=",
				"-metadata", "description=",
				"-metadata", "encoder=",
				"-metadata", "creation_time=",
				"-metadata:s:v", "handler_name=Video",
				"-metadata:s:a", "handler_name=Audio",
			]
			if strip_meta:
				cmd.extend(clean_meta_flags)

			if needs_reencode:
				# Ensure even pixel dimensions for libx264 yuv420p
				if width > 0 and height > 0 and ((width % 2) != 0 or (height % 2) != 0) and not any("crop=" in p for p in vf_parts):
					vf_parts.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
				if vf_parts:
					cmd.extend(["-vf", ",".join(vf_parts)])
				preset = "superfast" if duration > 45.0 else "veryfast"
				cmd.extend([
					"-c:v", "libx264",
					"-preset", preset,
					"-crf", "18",
					"-pix_fmt", "yuv420p",
					"-tag:v", "avc1",
					"-flags:v", "+bitexact",
				])
				if info["has_audio"]:
					cmd.extend(["-c:a", "aac", "-b:a", "192k", "-flags:a", "+bitexact"])
				cmd.extend(["-movflags", "+faststart"])
			else:
				cmd.extend(["-c", "copy"])
				if strip_meta:
					vcodec = info.get("video_codec", "")
					if vcodec in ("h264", "avc", "avc1"):
						cmd.extend(["-bsf:v", "filter_units=remove_types=6"])
					elif vcodec in ("hevc", "h265"):
						cmd.extend(["-bsf:v", "filter_units=remove_types=39-40"])
						if info.get("video_tag") == "bvc1":
							cmd.extend(["-tag:v", "hvc1"])
				cmd.extend(["-movflags", "+faststart"])

			cmd.append(tmp_out)

			try:
				proc = subprocess.run(
					cmd,
					capture_output=True,
					text=True,
					encoding="utf-8",
					errors="replace",
					timeout=260,
					**_hidden_subprocess_kwargs(),
				)
				if proc.returncode == 0 and os.path.isfile(tmp_out) and os.path.getsize(tmp_out) > 4096:
					os.replace(tmp_out, input_path)
					if target_end is not None:
						result["trimmed_seconds"] = round(max(0.0, duration - target_end), 2)
					if vf_parts:
						result["overlay_cleaned"] = True
					if transcode_h264:
						result["h264_normalized"] = True
					if strip_meta:
						result["metadata_stripped"] = True
				else:
					if os.path.exists(tmp_out):
						os.remove(tmp_out)
					if target_end is not None or strip_meta or transcode_h264:
						fb_cmd = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", input_path]
						if target_end is not None:
							fb_cmd.extend(["-t", f"{target_end:.3f}"])
						if strip_meta:
							fb_cmd.extend(["-map_metadata", "-1", "-map_chapters", "-1"])
						if transcode_h264:
							fb_cmd.extend(["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "superfast", "-crf", "19", "-pix_fmt", "yuv420p"])
							if info["has_audio"]:
								fb_cmd.extend(["-c:a", "aac", "-b:a", "192k"])
						else:
							fb_cmd.extend(["-c", "copy"])
						fb_cmd.extend(["-movflags", "+faststart", tmp_out])
						fb_proc = subprocess.run(
							fb_cmd,
							capture_output=True,
							timeout=150,
							**_hidden_subprocess_kwargs(),
						)
						if fb_proc.returncode == 0 and os.path.isfile(tmp_out) and os.path.getsize(tmp_out) > 4096:
							os.replace(tmp_out, input_path)
							if target_end is not None:
								result["trimmed_seconds"] = round(max(0.0, duration - target_end), 2)
							if transcode_h264:
								result["h264_normalized"] = True
							result["metadata_stripped"] = True
			except Exception as e:
				log.debugWarning(f"kTikTok ffmpeg post_process error: {e}")
			finally:
				try:
					if os.path.exists(tmp_out):
						os.remove(tmp_out)
				except Exception:
					pass

	if strip_meta:
		wiped, _dur = sanitize_mp4_atoms_inplace(input_path)
		if wiped > 0:
			result["metadata_stripped"] = True

	return result


def _finalize_clean_image_file(raw_path, strip_meta=True, ffmpeg_bin=None):
	"""
	Ensure downloaded slideshow images have exact matching extensions (converting WebP -> JPG
	when FFmpeg is available, or renaming to .webp/.png) and strip EXIF/XMP metadata.
	"""
	fmt = detect_media_format_from_file(raw_path)
	stem = os.path.splitext(raw_path)[0]
	if fmt == "webp":
		ff = ffmpeg_bin or find_binary("ffmpeg")
		if ff:
			jpg_out = stem + ".jpg"
			tmp_jpg = stem + ".conv.jpg"
			try:
				proc = subprocess.run(
					[ff, "-y", "-hide_banner", "-loglevel", "error", "-i", raw_path, "-map_metadata", "-1", "-q:v", "2", tmp_jpg],
					capture_output=True,
					timeout=25,
					**_hidden_subprocess_kwargs(),
				)
				if proc.returncode == 0 and os.path.isfile(tmp_jpg) and os.path.getsize(tmp_jpg) > 256:
					if raw_path != jpg_out and os.path.exists(raw_path):
						os.remove(raw_path)
					os.replace(tmp_jpg, jpg_out)
					if strip_meta:
						sanitize_jpeg_metadata_inplace(jpg_out)
					scrub_filesystem_traces(jpg_out)
					return jpg_out
			except Exception:
				pass
			finally:
				if os.path.exists(tmp_jpg):
					try:
						os.remove(tmp_jpg)
					except Exception:
						pass
		webp_path = stem + ".webp"
		if raw_path != webp_path:
			os.replace(raw_path, webp_path)
		if strip_meta:
			sanitize_webp_metadata_inplace(webp_path)
		scrub_filesystem_traces(webp_path)
		return webp_path
	elif fmt == "png":
		png_path = stem + ".png"
		if raw_path != png_path:
			os.replace(raw_path, png_path)
		if strip_meta:
			sanitize_png_metadata_inplace(png_path)
		scrub_filesystem_traces(png_path)
		return png_path
	else:
		jpg_path = stem + ".jpg"
		if raw_path != jpg_path:
			os.replace(raw_path, jpg_path)
		if strip_meta:
			sanitize_jpeg_metadata_inplace(jpg_path)
		scrub_filesystem_traces(jpg_path)
		return jpg_path


def _post_process_downloaded_audio(saved_path, out_dir, settings, status_cb=None):
	"""Ensure downloaded audio has accurate format/extension (.mp3 or .m4a) and zero metadata."""
	strip_meta = bool(settings.get("strip_metadata", True))
	auto_ff = bool(settings.get("auto_install_ffmpeg", True))
	fmt = detect_media_format_from_file(saved_path)

	ffmpeg_bin = find_binary("ffmpeg")
	if not ffmpeg_bin and auto_ff and fmt in ("mp4", "m4a", "ogg", "webm", "unknown"):
		ffmpeg_bin = _bootstrap_compact_ffmpeg_windows(status_cb=status_cb)

	if ffmpeg_bin:
		tmp_aud = f"{saved_path}.{threading.get_ident()}.clean.mp3"
		try:
			if fmt == "mp3":
				cmd = [
					ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
					"-i", saved_path, "-map_metadata", "-1",
					"-vn", "-c:a", "copy", tmp_aud,
				]
			else:
				cmd = [
					ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
					"-i", saved_path, "-map_metadata", "-1",
					"-vn", "-c:a", "libmp3lame", "-q:a", "2", tmp_aud,
				]
			proc = subprocess.run(
				cmd,
				capture_output=True,
				timeout=60,
				**_hidden_subprocess_kwargs(),
			)
			if proc.returncode == 0 and os.path.isfile(tmp_aud) and os.path.getsize(tmp_aud) > 512:
				final_mp3 = os.path.splitext(saved_path)[0] + ".mp3"
				if final_mp3 != saved_path and os.path.exists(final_mp3):
					final_mp3 = _unique_filepath(out_dir, os.path.basename(final_mp3))
				os.replace(tmp_aud, final_mp3)
				if final_mp3 != saved_path and os.path.exists(saved_path):
					os.remove(saved_path)
				if strip_meta:
					sanitize_mp3_metadata_inplace(final_mp3)
				scrub_filesystem_traces(final_mp3)
				return final_mp3, True
		except Exception as e:
			log.debugWarning(f"kTikTok audio post-process warning: {e}")
		finally:
			if os.path.exists(tmp_aud):
				try:
					os.remove(tmp_aud)
				except Exception:
					pass

	if fmt in ("m4a", "mp4"):
		if strip_meta:
			sanitize_mp4_atoms_inplace(saved_path)
		if not saved_path.lower().endswith(".m4a"):
			m4a_dest = _unique_filepath(out_dir, os.path.splitext(os.path.basename(saved_path))[0] + ".m4a")
			os.replace(saved_path, m4a_dest)
			return m4a_dest, strip_meta

	if strip_meta and fmt == "mp3":
		sanitize_mp3_metadata_inplace(saved_path)
		scrub_filesystem_traces(saved_path)
		return saved_path, True
	scrub_filesystem_traces(saved_path)
	return saved_path, False


# ----------------------------------------------------------------------
# Host-Aware Verified Stream Downloader & 8-Layer Clean Media Resolver
# ----------------------------------------------------------------------
def _default_headers_for_stream_url(stream_url):
	host = ""
	try:
		host = (urllib.parse.urlsplit(stream_url).hostname or "").lower()
	except Exception:
		host = ""

	if "tikwm.com" in host:
		ref = "https://www.tikwm.com/"
	elif "lovetik.com" in host:
		ref = "https://lovetik.com/"
	elif "github.com" in host or "githubusercontent.com" in host:
		ref = "https://github.com/"
	elif "pypi.org" in host or "pythonhosted.org" in host:
		ref = "https://pypi.org/"
	else:
		ref = "https://www.tiktok.com/"

	return {
		"User-Agent": USER_AGENT,
		"Accept": "*/*",
		"Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
		"Referer": ref,
	}


def _stream_url_to_file(
	stream_url,
	dest_path,
	headers=None,
	opener=None,
	timeout=35,
	max_total_sec=150,
	expected_kind="any",
	retries=2,
):
	"""
	Download stream_url to dest_path with host-aware Referer, automatic transient retry,
	total transfer deadline, and strict binary magic-byte / track verification.
	"""
	if not stream_url or not isinstance(stream_url, str):
		raise RuntimeError("URL tải trống.")

	req_headers = _default_headers_for_stream_url(stream_url)
	if headers:
		req_headers.update(headers)

	last_err = None
	for attempt in range(max(1, retries)):
		part_path = f"{dest_path}.{threading.get_ident()}.part"
		req = urllib.request.Request(stream_url, headers=req_headers)
		started = time.monotonic()
		try:
			if opener is not None:
				resp_ctx = opener.open(req, timeout=timeout)
			else:
				resp_ctx = urllib.request.urlopen(req, timeout=timeout, context=_make_ssl_context())

			with resp_ctx as resp:
				ctype = (resp.headers.get("Content-Type") or "").lower()
				if expected_kind in ("video", "audio", "image") and any(t in ctype for t in ("text/html", "application/json", "text/xml", "application/xml")):
					raise RuntimeError(f"Máy chủ từ chối luồng tải ({ctype}).")

				with open(part_path, "wb") as out_f:
					total = 0
					while True:
						if (time.monotonic() - started) > max_total_sec:
							raise TimeoutError("Quá thời gian tải luồng dữ liệu.")
						chunk = resp.read(256 * 1024)
						if not chunk:
							break
						out_f.write(chunk)
						total += len(chunk)

			valid, reason = validate_downloaded_media_file(part_path, expected_kind=expected_kind)
			if not valid:
				raise RuntimeError(reason)

			os.replace(part_path, dest_path)
			return True
		except urllib.error.HTTPError as he:
			last_err = he
			try:
				if os.path.exists(part_path):
					os.remove(part_path)
			except Exception:
				pass
			if he.code in (401, 403, 404, 410):
				break
			if attempt + 1 < retries:
				time.sleep(0.6 * (attempt + 1))
		except Exception as e:
			last_err = e
			try:
				if os.path.exists(part_path):
					os.remove(part_path)
			except Exception:
				pass
			if attempt + 1 < retries:
				time.sleep(0.5 * (attempt + 1))

	raise RuntimeError(f"Tải luồng thất bại: {last_err}")


def _wait_tikwm_rate_slot():
	"""Respect TikWM free-tier 1 req/sec rate limit across sequential/concurrent calls."""
	global _last_tikwm_req_ts
	with _tikwm_rate_lock:
		now = time.monotonic()
		elapsed = now - _last_tikwm_req_ts
		if elapsed < 1.06:
			time.sleep(1.06 - elapsed)
		_last_tikwm_req_ts = time.monotonic()


def _tikwm_post(path, form_dict):
	"""Call TikWM API endpoint with automatic rate-limit pacing, retry, and mirror fallback."""
	bases = ("https://www.tikwm.com", "https://tikwm.com")
	payload = urllib.parse.urlencode(form_dict).encode("utf-8")
	last_err = None
	for attempt in range(2):
		for base in bases:
			_wait_tikwm_rate_slot()
			try:
				req = urllib.request.Request(
					base + path,
					data=payload,
					headers={
						"User-Agent": USER_AGENT,
						"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
						"Accept": "application/json, text/plain, */*",
						"Accept-Encoding": "gzip",
						"Origin": base,
						"Referer": base + "/",
					},
					method="POST",
				)
				with urllib.request.urlopen(req, timeout=15, context=_make_ssl_context()) as resp:
					raw = _read_http_body(resp)
					body = json.loads(raw.decode("utf-8", errors="replace"))
				if isinstance(body, dict) and body.get("code") == 0 and body.get("data") is not None:
					return body["data"], base
				msg = str(body.get("msg") or "Invalid JSON") if isinstance(body, dict) else "Invalid JSON"
				last_err = msg
				if "limit" in msg.lower() or "1 time" in msg.lower():
					time.sleep(1.15)
					continue
			except urllib.error.HTTPError as he:
				last_err = f"HTTP {he.code}"
				if he.code == 429:
					time.sleep(1.25)
			except Exception as e:
				last_err = str(e)
		if attempt == 0 and last_err and ("limit" in last_err.lower() or "429" in last_err):
			continue
		break
	raise RuntimeError(f"TikWM error: {last_err}")


def _extract_tikwm_item_media(item, base_host, prefer_hd=True):
	def _abs(u):
		if not u or not isinstance(u, str):
			return ""
		u = u.strip()
		if u.startswith("//"):
			return "https:" + u
		if u.startswith("/"):
			return base_host + u
		return u

	images = [_abs(img) for img in (item.get("images") or []) if img]
	is_slideshow = len(images) > 0

	hd_url = _abs(item.get("hdplay")) if (prefer_hd and not is_slideshow) else ""
	clean_play_url = _abs(item.get("play"))
	music_url = _abs(item.get("music")) or _abs((item.get("music_info") or {}).get("play"))

	if is_slideshow:
		if not music_url and clean_play_url:
			music_url = clean_play_url
		video_candidates = []
	else:
		video_candidates = []
		for u in (hd_url, clean_play_url):
			if u and u not in video_candidates:
				video_candidates.append(u)

	vid_id = str(item.get("video_id") or item.get("id") or "")
	author_uid = str((item.get("author") or {}).get("unique_id") or "")
	canonical = build_url_from_video_id(vid_id, author_uid, is_photo=is_slideshow) if vid_id else ""

	return {
		"video_url": video_candidates[0] if video_candidates else "",
		"fallback_video_url": video_candidates[1] if len(video_candidates) > 1 else "",
		"video_candidates": video_candidates,
		"music_url": music_url,
		"images": images,
		"is_slideshow": is_slideshow,
		"title": str(item.get("title") or ""),
		"duration": float(item.get("duration") or 0.0),
		"canonical_url": canonical,
	}


def _resolve_via_tikwm(tiktok_url, prefer_hd=True):
	try:
		data, base_host = _tikwm_post("/api/", {"url": tiktok_url, "hd": "1" if prefer_hd else "0"})
		media = _extract_tikwm_item_media(data, base_host, prefer_hd=prefer_hd)
		if media["video_url"] or media["images"] or media["music_url"]:
			return media
	except Exception:
		if not prefer_hd:
			raise
	if prefer_hd:
		data, base_host = _tikwm_post("/api/", {"url": tiktok_url, "hd": "0"})
		media = _extract_tikwm_item_media(data, base_host, prefer_hd=False)
		if media["video_url"] or media["images"] or media["music_url"]:
			return media
	raise RuntimeError("Không tìm thấy luồng sạch từ TikWM.")


def _fetch_tiktok_oembed_info(tiktok_url):
	"""Query TikTok's official public oEmbed endpoint (zero-auth, fast) to recover author & caption."""
	if not tiktok_url or "tiktok.com/" not in tiktok_url.lower():
		return {}
	try:
		q = urllib.parse.urlencode({"url": tiktok_url})
		req = urllib.request.Request(
			f"https://www.tiktok.com/oembed?{q}",
			headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
		)
		with urllib.request.urlopen(req, timeout=8, context=_make_ssl_context()) as resp:
			data = json.loads(_read_http_body(resp).decode("utf-8", errors="replace"))
		if isinstance(data, dict):
			author_url = str(data.get("author_url") or "")
			m_u = re.search(r"/@([A-Za-z0-9_.-]+)", author_url)
			return {
				"title": str(data.get("title") or ""),
				"author_unique_id": m_u.group(1) if m_u else str(data.get("author_unique_id") or ""),
				"author_name": str(data.get("author_name") or ""),
			}
	except Exception:
		pass
	return {}


def _clean_caption_for_search(text):
	s = unicodedata.normalize("NFKC", str(text or ""))
	s = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\s*/\s*\d{1,2}:\d{2}(?::\d{2})?\b", " ", s)
	s = re.sub(r"\bcapcut\s*[·|•-]\s*editing\s+made\s+easy\b", " ", s, flags=re.IGNORECASE)
	s = re.sub(r"\bcontains\s+ai-generated\s+media\b", " ", s, flags=re.IGNORECASE)
	s = re.sub(r"\bsee\s+translation\b|\bxem\s+bản\s+dịch\b", " ", s, flags=re.IGNORECASE)
	s = re.sub(r"\S*(?:\.\.\.|…)+\s*$", " ", s.strip())
	s = re.sub(r"#\S+", " ", s)
	s = re.sub(r"[^\w\s\u00C0-\u1EF9]", " ", s, flags=re.UNICODE)
	return re.sub(r"\s+", " ", s).strip()


def resolve_video_by_creator_and_caption(
	creator_handle,
	caption_text="",
	prefer_hd=True,
	display_author="",
	expected_duration_sec=0.0,
):
	"""
	Precision Fallback Resolver (v3.3.0):
	Matches on-screen @creator / display_author ('Risoy') + clean caption + video duration ('01:00' = 60s).
	Enforces strict minimum confidence threshold (>= 0.52) so it NEVER downloads a random wrong video!
	"""
	handle = (creator_handle or "").strip().lstrip("@").split("/")[0].strip()
	disp_clean = re.sub(r"\s+", " ", (display_author or "").strip().lower())
	caption_clean = _clean_caption_for_search(caption_text).lower()
	caption_norm = re.sub(r"\s+", " ", (caption_text or "").strip().lower())
	exp_dur = float(expected_duration_sec or 0.0)

	candidates = []
	base_used = "https://www.tikwm.com"

	if handle:
		cursor = "0"
		for _page in range(2):
			try:
				u_data, base_used = _tikwm_post("/api/user/posts", {"unique_id": handle, "count": "25", "cursor": cursor})
				videos = u_data.get("videos") if isinstance(u_data, dict) else None
				if isinstance(videos, list) and videos:
					candidates.extend(videos)
				has_more = bool(u_data.get("hasMore")) if isinstance(u_data, dict) else False
				next_cur = str(u_data.get("cursor") or "") if isinstance(u_data, dict) else ""
				if not has_more or not next_cur or next_cur == cursor or caption_clean:
					break
				cursor = next_cur
			except Exception as e:
				log.debugWarning(f"kTikTok /api/user/posts lookup note: {e}")
				break

	best_item = None
	best_score = 0.0

	def _score_items(items):
		nonlocal best_item, best_score
		for it in items:
			if not isinstance(it, dict):
				continue
			author_dict = it.get("author") or {}
			it_uid = str(author_dict.get("unique_id") or "").strip().lower()
			it_nick = re.sub(r"\s+", " ", str(author_dict.get("nickname") or "").strip().lower())
			it_title_raw = re.sub(r"\s+", " ", str(it.get("title") or "").strip().lower())
			it_title_clean = _clean_caption_for_search(it_title_raw).lower()
			it_dur = float(it.get("duration") or 0.0)

			score = 0.0
			if handle and it_uid == handle.lower():
				score += 0.38
			elif disp_clean and it_nick:
				if disp_clean == it_nick:
					score += 0.34
				elif disp_clean in it_nick or it_nick in disp_clean:
					score += 0.22

			if caption_clean and it_title_clean:
				probe_len = min(32, len(caption_clean), len(it_title_clean))
				if probe_len >= 8 and (caption_clean[:probe_len] in it_title_clean or it_title_clean[:probe_len] in caption_clean):
					score += 0.65
				else:
					sim = difflib.SequenceMatcher(None, caption_clean[:110], it_title_clean[:110]).ratio()
					score += sim * 0.60
			elif caption_norm and it_title_raw:
				sim = difflib.SequenceMatcher(None, caption_norm[:110], it_title_raw[:110]).ratio()
				score += sim * 0.50

			if exp_dur >= 2.0 and it_dur >= 2.0:
				diff = abs(exp_dur - it_dur)
				if diff <= 1.6:
					score += 0.28
				elif diff <= 3.5:
					score += 0.12
				elif diff >= 8.0:
					score -= 0.30

			if score > best_score:
				best_score = score
				best_item = it

	_score_items(candidates)

	if best_score < 0.68 and (handle or disp_clean or len(caption_clean) >= 5):
		queries = []
		q1_parts = []
		if handle:
			q1_parts.append(handle)
		elif display_author:
			q1_parts.append(_clean_caption_for_search(display_author)[:35])
		if caption_clean:
			q1_parts.append(caption_clean[:65])
		if q1_parts:
			queries.append(" ".join(q1_parts).strip())
		if caption_clean and len(caption_clean) >= 12 and (handle or display_author):
			queries.append(caption_clean[:70])

		for q_str in queries:
			if not q_str:
				continue
			try:
				s_data, base_used = _tikwm_post("/api/feed/search", {"keywords": q_str, "count": "15", "cursor": "0"})
				s_videos = s_data.get("videos") if isinstance(s_data, dict) else None
				if isinstance(s_videos, list):
					_score_items(s_videos)
				if best_score >= 0.72:
					break
			except Exception as e:
				log.debugWarning(f"kTikTok /api/feed/search lookup note: {e}")

	# Strict confidence gate: NEVER download a random unrelated video!
	min_required = 0.52 if (caption_clean or exp_dur >= 2.0) else 0.75
	if best_item is not None and best_score >= min_required:
		vid_id = str(best_item.get("video_id") or best_item.get("id") or "")
		author_uid = str((best_item.get("author") or {}).get("unique_id") or handle or "_")
		is_photo = bool(best_item.get("images"))
		if prefer_hd and vid_id and not is_photo:
			try:
				exact_url = build_url_from_video_id(vid_id, author_uid, is_photo=False)
				return _resolve_via_tikwm(exact_url, prefer_hd=True)
			except Exception:
				pass
		return _extract_tikwm_item_media(best_item, base_used, prefer_hd=prefer_hd)

	raise RuntimeError("Chưa xác định chính xác mã ID video đang phát trên màn hình.")


# ----------------------------------------------------------------------
# Layer 2: TikTok Mobile App Aweme Feed API (Unwatermarked Direct Edge)
# ----------------------------------------------------------------------
def _resolve_and_download_via_mobile_aweme_api(aweme_id, dest_path, audio_only=False, prefer_hd=True):
	"""
	Query TikTok Mobile Aweme Feed endpoints with ephemeral anonymous device IDs (zero user cookies)
	to obtain direct unwatermarked H.264/HEVC play_addr or Photo Mode image_post_info.
	"""
	vid = str(aweme_id or "").strip()
	if not re.fullmatch(r"\d{17,21}", vid):
		raise RuntimeError("Không có aweme_id hợp lệ cho Mobile API.")

	rng = random.Random()
	device_id = str(rng.randint(7250000000000000000, 7449999999999999999))
	iid = str(rng.randint(7250000000000000000, 7449999999999999999))
	openudid = "".join(rng.choice("0123456789abcdef") for _ in range(16))

	params = urllib.parse.urlencode({
		"aweme_id": vid,
		"version_name": "35.1.3",
		"version_code": "2023501030",
		"build_number": "35.1.3",
		"manifest_version_code": "2023501030",
		"update_version_code": "2023501030",
		"openudid": openudid,
		"uuid": str(rng.randint(1000000000000000, 9999999999999999)),
		"_rticket": str(int(time.time() * 1000)),
		"ts": str(int(time.time())),
		"device_brand": "google",
		"device_type": "Pixel 7",
		"device_platform": "android",
		"resolution": "1080*2400",
		"dpi": "420",
		"os_version": "13",
		"os_api": "33",
		"carrier_region": "VN",
		"sys_region": "VN",
		"region": "VN",
		"app_name": "musical_ly",
		"app_language": "vi",
		"language": "vi",
		"timezone_name": "Asia/Ho_Chi_Minh",
		"ac": "wifi",
		"channel": "googleplay",
		"aid": "1233",
		"iid": iid,
		"device_id": device_id,
	})

	endpoints = (
		f"https://api22-normal-c-alisg.tiktokv.com/aweme/v1/feed/?{params}",
		f"https://api16-normal-c-alisg.tiktokv.com/aweme/v1/feed/?{params}",
		f"https://api16-normal-c-useast1a.tiktokv.com/aweme/v1/feed/?{params}",
	)

	target_item = None
	for ep in endpoints:
		try:
			req = urllib.request.Request(
				ep,
				headers={
					"User-Agent": MOBILE_APP_USER_AGENT,
					"Accept": "application/json",
					"Accept-Encoding": "gzip",
				},
			)
			with urllib.request.urlopen(req, timeout=12, context=_make_ssl_context()) as resp:
				data = json.loads(_read_http_body(resp).decode("utf-8", errors="replace"))
			aweme_list = data.get("aweme_list") if isinstance(data, dict) else None
			if isinstance(aweme_list, list):
				for aw in aweme_list:
					if isinstance(aw, dict) and str(aw.get("aweme_id") or "") == vid:
						target_item = aw
						break
				if target_item is None and aweme_list and isinstance(aweme_list[0], dict):
					if str(aweme_list[0].get("aweme_id") or "") == vid:
						target_item = aweme_list[0]
			if target_item is not None:
				break
		except Exception:
			continue

	if target_item is None:
		raise RuntimeError("Mobile Aweme API không trả về dữ liệu bài đăng.")

	title = str(target_item.get("desc") or "")
	music_info = target_item.get("music") or {}
	music_urls = ((music_info.get("play_url") or {}).get("url_list")) or []
	music_u = str(music_urls[0]).strip() if music_urls else ""

	if audio_only:
		if not music_u:
			raise RuntimeError("Không tìm thấy luồng âm thanh trên Mobile API.")
		_stream_url_to_file(music_u, dest_path, expected_kind="audio")
		return {"title": title, "is_slideshow": False}

	img_post = target_item.get("image_post_info") or {}
	raw_imgs = img_post.get("images") or []
	if isinstance(raw_imgs, list) and raw_imgs:
		img_urls = []
		for im in raw_imgs:
			if isinstance(im, dict):
				u_list = ((im.get("display_image") or im.get("owner_watermark_image") or {}).get("url_list")) or []
				if u_list:
					img_urls.append(str(u_list[0]).strip())
		if img_urls:
			return {"title": title, "is_slideshow": True, "images": img_urls, "music_url": music_u}

	vid_info = target_item.get("video") or {}
	bit_rates = list(vid_info.get("bit_rate") or [])
	if bit_rates:
		# Prefer 1080p native H.264 first (is_bytevc1 == 0) before ByteVC1 so Windows plays natively!
		bit_rates.sort(
			key=lambda b: (
				int(((b.get("play_addr") or {}).get("width")) or 0) >= (960 if prefer_hd else 540),
				0 if int(b.get("is_bytevc1") or b.get("is_h265") or 0) else 1,
				int(((b.get("play_addr") or {}).get("width")) or 0),
				int(b.get("bit_rate") or 0),
			),
			reverse=True,
		)

	stream_candidates = []
	for br in bit_rates:
		for u in ((br.get("play_addr") or {}).get("url_list") or []):
			if u and u not in stream_candidates:
				stream_candidates.append(str(u).strip())
	for addr_key in ("play_addr_h264", "play_addr"):
		for u in ((vid_info.get(addr_key) or {}).get("url_list") or []):
			if u and u not in stream_candidates:
				stream_candidates.append(str(u).strip())

	if not stream_candidates:
		raise RuntimeError("Không có play_addr sạch trong Mobile API.")

	last_err = None
	for su in stream_candidates[:6]:
		try:
			_stream_url_to_file(su, dest_path, headers={"User-Agent": MOBILE_APP_USER_AGENT}, expected_kind="video")
			return {"title": title, "is_slideshow": False}
		except Exception as e:
			last_err = e
	raise RuntimeError(f"Tải luồng Mobile API thất bại: {last_err}")


# ----------------------------------------------------------------------
# Layer 3 & 4: TikTok SSR Hydration Parser & Official Embed v2 Player
# ----------------------------------------------------------------------
def _find_item_struct_recursive(obj, target_aweme_id="", depth=0):
	if depth > 8 or not isinstance(obj, dict):
		return None

	# Priority 1: Direct canonical webapp.video-detail / webapp.reflow.video.detail path
	for scope_k in ("__DEFAULT_SCOPE__",):
		scope = obj.get(scope_k)
		if isinstance(scope, dict):
			for detail_k in ("webapp.video-detail", "webapp.reflow.video.detail"):
				det = scope.get(detail_k)
				if isinstance(det, dict):
					ist = ((det.get("itemInfo") or {}).get("itemStruct"))
					if isinstance(ist, dict) and (ist.get("video") or ist.get("imagePost")):
						if not target_aweme_id or str(ist.get("id") or "") == target_aweme_id:
							return ist

	if ("video" in obj or "imagePost" in obj) and ("id" in obj or "author" in obj or "desc" in obj):
		vid_v = obj.get("video")
		img_v = obj.get("imagePost")
		if isinstance(vid_v, dict) or isinstance(img_v, dict):
			if not target_aweme_id or str(obj.get("id") or "") == target_aweme_id:
				return obj

	if "itemStruct" in obj and isinstance(obj["itemStruct"], dict):
		hit = _find_item_struct_recursive(obj["itemStruct"], target_aweme_id=target_aweme_id, depth=depth + 1)
		if hit:
			return hit

	for _k, val in obj.items():
		if isinstance(val, dict):
			hit = _find_item_struct_recursive(val, target_aweme_id=target_aweme_id, depth=depth + 1)
			if hit:
				return hit
	return None


def _extract_ssr_item_struct(html, target_aweme_id=""):
	"""Extract exact TikTok itemStruct across __UNIVERSAL_DATA_FOR_REHYDRATION__, SIGI_STATE, or Embed state."""
	for script_id in ("__UNIVERSAL_DATA_FOR_REHYDRATION__", "SIGI_STATE", "__FRONTITY_CONNECT_STATE__", "__NEXT_DATA__"):
		m = re.search(
			r'<script[^>]+id=["\']' + re.escape(script_id) + r'["\'][^>]*>(.*?)</script>',
			html,
			re.DOTALL,
		)
		if not m:
			continue
		try:
			data = json.loads(m.group(1))
			if script_id == "SIGI_STATE" and isinstance(data, dict):
				item_mod = data.get("ItemModule") or {}
				if isinstance(item_mod, dict):
					if target_aweme_id and isinstance(item_mod.get(target_aweme_id), dict):
						return item_mod[target_aweme_id]
					for _k, val in item_mod.items():
						if isinstance(val, dict) and (val.get("video") or val.get("imagePost")):
							return val
			hit = _find_item_struct_recursive(data, target_aweme_id=target_aweme_id)
			if hit:
				return hit
			if target_aweme_id:
				hit_any = _find_item_struct_recursive(data, target_aweme_id="")
				if hit_any:
					return hit_any
		except Exception:
			continue
	return None


def _decode_escaped_url(u):
	if not u or not isinstance(u, str):
		return ""
	if "\\u002F" in u or "\\/" in u or "\\u0026" in u:
		try:
			u = json.loads(f'"{u}"')
		except Exception:
			u = u.replace("\\u002F", "/").replace("\\/", "/").replace("\\u0026", "&")
	return u


def _resolve_and_download_via_tiktok_ssr(tiktok_url, dest_path, audio_only=False, prefer_hd=True):
	target_id = extract_aweme_id_from_url_or_text(tiktok_url)
	urls_to_try = [tiktok_url]
	if "/video/" in tiktok_url:
		urls_to_try.append(tiktok_url.replace("/video/", "/photo/", 1))
	elif "/photo/" in tiktok_url:
		urls_to_try.append(tiktok_url.replace("/photo/", "/video/", 1))

	item_struct = None
	opener = None
	for try_u in urls_to_try:
		jar = http.cookiejar.CookieJar()
		https_handler = urllib.request.HTTPSHandler(context=_make_ssl_context())
		cur_opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), https_handler)
		try:
			req = urllib.request.Request(
				try_u,
				headers={
					"User-Agent": USER_AGENT,
					"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
					"Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
					"Accept-Encoding": "gzip",
					"Referer": "https://www.tiktok.com/",
				},
			)
			with cur_opener.open(req, timeout=16) as resp:
				html = _read_http_body(resp).decode("utf-8", errors="replace")
			found = _extract_ssr_item_struct(html, target_aweme_id=target_id)
			if found:
				item_struct = found
				opener = cur_opener
				break
		except Exception:
			continue

	if not item_struct:
		raise RuntimeError("Không tìm thấy dữ liệu gốc trên trang TikTok SSR.")

	title = str(item_struct.get("desc") or "")

	if audio_only:
		music = item_struct.get("music") or {}
		m_url = _decode_escaped_url(music.get("playUrl") or "")
		if not m_url:
			raise RuntimeError("Video này không có luồng âm thanh riêng.")
		_stream_url_to_file(m_url, dest_path, opener=opener, expected_kind="audio")
		return {"title": title, "is_slideshow": False}

	image_post = item_struct.get("imagePost") or {}
	post_images = image_post.get("images") or []
	if isinstance(post_images, list) and post_images:
		img_urls = []
		for img_obj in post_images:
			if isinstance(img_obj, dict):
				u_list = ((img_obj.get("imageURL") or {}).get("urlList")) or []
				if u_list:
					img_urls.append(_decode_escaped_url(u_list[0]))
		if img_urls:
			music_u = _decode_escaped_url(((item_struct.get("music") or {}).get("playUrl")) or "")
			return {"title": title, "is_slideshow": True, "images": img_urls, "music_url": music_u, "opener": opener}

	video_obj = item_struct.get("video") or {}
	bitrate_entries = list(video_obj.get("bitrateInfo") or [])
	if bitrate_entries:
		def _br_rank(b):
			pa = b.get("PlayAddr") or {}
			w = int(pa.get("Width") or 0)
			h = int(pa.get("Height") or 0)
			short_side = min(w, h) if (w and h) else w
			ctype = str(b.get("CodecType") or "").lower()
			is_h264 = 1 if ("h264" in ctype or "avc" in ctype) else 0
			hd_tier = 2 if (prefer_hd and short_side >= 960) else (1 if short_side >= 540 else 0)
			return (hd_tier, is_h264, short_side, int(b.get("Bitrate") or 0))
		bitrate_entries.sort(key=_br_rank, reverse=True)

	candidate_urls = []
	for br in bitrate_entries:
		play_addr = br.get("PlayAddr") or {}
		for u in (play_addr.get("UrlList") or []):
			dec_u = _decode_escaped_url(u)
			if dec_u and dec_u not in candidate_urls:
				candidate_urls.append(dec_u)

	direct_play = video_obj.get("playAddr")
	if isinstance(direct_play, str) and direct_play:
		dec_p = _decode_escaped_url(direct_play)
		if dec_p not in candidate_urls:
			candidate_urls.append(dec_p)
	elif isinstance(direct_play, dict):
		for u in (direct_play.get("UrlList") or []):
			if u:
				dec_p = _decode_escaped_url(u)
				if dec_p not in candidate_urls:
					candidate_urls.append(dec_p)

	if not candidate_urls:
		raise RuntimeError("Không tìm thấy luồng playAddr không logo.")

	last_err = None
	for stream_u in candidate_urls[:6]:
		try:
			_stream_url_to_file(stream_u, dest_path, opener=opener, expected_kind="video")
			return {"title": title, "is_slideshow": False}
		except Exception as e:
			last_err = e
			continue

	raise RuntimeError(f"Không thể tải luồng trực tiếp SSR: {last_err}")


def _resolve_and_download_via_tiktok_embed(tiktok_url, dest_path, audio_only=False, prefer_hd=True):
	"""Bypass creator-disabled Download button & Paid Partnership login walls via TikTok Embed v2."""
	aweme_id = extract_aweme_id_from_url_or_text(tiktok_url)
	if not aweme_id:
		raise RuntimeError("Không tách được mã ID cho trình phát nhúng.")
	embed_url = f"https://www.tiktok.com/embed/v2/{aweme_id}"
	return _resolve_and_download_via_tiktok_ssr(embed_url, dest_path, audio_only=audio_only, prefer_hd=prefer_hd)


# ----------------------------------------------------------------------
# Layer 5: LoveTik Clean No-Watermark Mirror API
# ----------------------------------------------------------------------
def _resolve_via_lovetik(tiktok_url):
	"""Independent clean no-watermark resolver fallback when TikWM is rate-limited or unreachable."""
	payload = urllib.parse.urlencode({"query": tiktok_url}).encode("utf-8")
	req = urllib.request.Request(
		"https://lovetik.com/api/ajax/search",
		data=payload,
		headers={
			"User-Agent": USER_AGENT,
			"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
			"Accept": "application/json, text/javascript, */*; q=0.01",
			"X-Requested-With": "XMLHttpRequest",
			"Origin": "https://lovetik.com",
			"Referer": "https://lovetik.com/",
		},
		method="POST",
	)
	with urllib.request.urlopen(req, timeout=14, context=_make_ssl_context()) as resp:
		data = json.loads(_read_http_body(resp).decode("utf-8", errors="replace"))

	if not isinstance(data, dict) or str(data.get("status") or "").lower() not in ("ok", "success"):
		raise RuntimeError("LoveTik không trả về luồng sạch.")

	links = data.get("links") or []
	images = [str(im).strip() for im in (data.get("images") or []) if im]
	video_urls = []
	audio_urls = []
	for lk in links:
		if not isinstance(lk, dict):
			continue
		u = str(lk.get("a") or "").strip()
		if not u:
			continue
		t_lbl = f"{lk.get('t', '')} {lk.get('s', '')}".lower()
		if "mp3" in t_lbl or "audio" in t_lbl:
			audio_urls.append(u)
		elif "watermark" not in t_lbl or "no watermark" in t_lbl or "without" in t_lbl:
			video_urls.append(u)

	return {
		"title": str(data.get("desc") or ""),
		"images": images,
		"is_slideshow": len(images) > 0,
		"video_candidates": video_urls,
		"music_url": audio_urls[0] if audio_urls else "",
	}


# ----------------------------------------------------------------------
# Layer 6: Auto-Self-Updating yt-dlp Engine
# ----------------------------------------------------------------------
def _download_via_ytdlp(tiktok_url, output_dir, audio_only=False, fn_mode="clean_timestamp", auto_bootstrap=False, status_cb=None):
	ytdlp_bin = find_binary("yt-dlp")
	if not ytdlp_bin and auto_bootstrap:
		ytdlp_bin = _bootstrap_ytdlp_windows(status_cb=status_cb)
	if not ytdlp_bin:
		raise RuntimeError("yt-dlp chưa được cài đặt.")

	for attempt in range(2):
		stamp = f"{time.strftime('%Y%m%d_%H%M%S')}_{threading.get_ident()}_{attempt}"
		ext = "m4a" if audio_only else "mp4"
		temp_target = os.path.join(output_dir, f"ktiktok_tmp_{stamp}.%(ext)s")

		cmd = [
			ytdlp_bin,
			"--no-playlist",
			"--no-warnings",
			"--no-embed-metadata",
			"--no-embed-info-json",
			"--print", "after_move:title",
		]

		ffmpeg_bin = find_binary("ffmpeg")
		if ffmpeg_bin:
			cmd.extend(["--ffmpeg-location", os.path.dirname(ffmpeg_bin)])

		if audio_only:
			if ffmpeg_bin:
				cmd.extend(["-x", "--audio-format", "mp3", "--audio-quality", "0"])
				ext = "mp3"
			else:
				cmd.extend(["-f", "ba/b"])
		else:
			cmd.extend([
				"-S", "codec:h264:m4a,res:1080,fps",
				"-f",
				"bv*[format_id!*=download]+ba/b[format_id!*=download]/b",
				"--merge-output-format", "mp4",
			])

		cmd.extend(["-o", temp_target, tiktok_url])

		proc = subprocess.run(
			cmd,
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			timeout=120,
			**_hidden_subprocess_kwargs(),
		)
		if proc.returncode == 0:
			extracted_title = ""
			if proc.stdout:
				lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
				if lines:
					extracted_title = lines[-1]

			created_file = None
			for entry in os.listdir(output_dir):
				if entry.startswith(f"ktiktok_tmp_{stamp}."):
					created_file = os.path.join(output_dir, entry)
					break

			if created_file and os.path.isfile(created_file):
				valid, _reason = validate_downloaded_media_file(created_file, expected_kind="audio" if audio_only else "video")
				if valid:
					actual_ext = os.path.splitext(created_file)[1] or f".{ext}"
					prefix = "Audio" if audio_only else "Video"
					final_name = build_clean_filename(extracted_title, ext=actual_ext, mode=fn_mode, prefix=prefix)
					final_path = _unique_filepath(output_dir, final_name)
					os.replace(created_file, final_path)
					return final_path
				try:
					os.remove(created_file)
				except Exception:
					pass

		# Clean up partial temp files before self-updating yt-dlp
		try:
			for entry in os.listdir(output_dir):
				if entry.startswith(f"ktiktok_tmp_{stamp}"):
					os.remove(os.path.join(output_dir, entry))
		except Exception:
			pass

		if attempt == 0 and auto_bootstrap and os.name == "nt":
			_bootstrap_ytdlp_windows(status_cb=status_cb, force_update=True)
		else:
			raise RuntimeError(f"yt-dlp thất bại: {(proc.stderr or proc.stdout or '').strip()[:160]}")

	raise RuntimeError("yt-dlp không tạo ra tệp hợp lệ.")


def _render_slideshow_mp4_with_ffmpeg(image_paths, audio_path, output_mp4, ffmpeg_bin, strip_meta=True):
	"""
	Synthesize a playable 1080x1920 H.264 + AAC MP4 video from Photo Mode slides + clean background
	audio so posts without a video Download button still produce a ready-to-use clean MP4 video!
	"""
	if not ffmpeg_bin or not image_paths:
		return False
	concat_txt = output_mp4 + ".concat.txt"
	tmp_mp4 = output_mp4 + ".tmp.mp4"
	try:
		aud_dur = 0.0
		if audio_path and os.path.isfile(audio_path):
			aud_info = probe_video_info(audio_path, ffmpeg_bin=ffmpeg_bin)
			aud_dur = aud_info.get("duration") or 0.0
		n_imgs = len(image_paths)
		if aud_dur >= 2.0:
			total_dur = min(120.0, aud_dur)
			per_slide = max(1.8, min(6.0, total_dur / max(1, n_imgs)))
		else:
			per_slide = 3.2
			total_dur = per_slide * n_imgs

		with open(concat_txt, "w", encoding="utf-8") as cf:
			loops = max(1, int(round(total_dur / max(0.5, per_slide * n_imgs))))
			sequence = (image_paths * loops) if loops > 1 else list(image_paths)
			step_dur = round(total_dur / max(1, len(sequence)), 3)
			for p in sequence:
				esc_p = os.path.abspath(p).replace("'", "'\\''")
				cf.write(f"file '{esc_p}'\n")
				cf.write(f"duration {step_dur:.3f}\n")
			esc_last = os.path.abspath(sequence[-1]).replace("'", "'\\''")
			cf.write(f"file '{esc_last}'\n")

		cmd = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", concat_txt]
		if audio_path and os.path.isfile(audio_path):
			cmd.extend(["-i", audio_path, "-shortest"])
		cmd.extend([
			"-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black,format=yuv420p",
			"-r", "25",
			"-c:v", "libx264",
			"-preset", "veryfast",
			"-crf", "19",
			"-tag:v", "avc1",
			"-flags:v", "+bitexact",
		])
		if audio_path and os.path.isfile(audio_path):
			cmd.extend(["-c:a", "aac", "-b:a", "192k", "-flags:a", "+bitexact"])
		if strip_meta:
			cmd.extend(["-fflags", "+bitexact", "-map_metadata", "-1", "-map_chapters", "-1", "-metadata", "encoder="])
		cmd.extend(["-movflags", "+faststart", tmp_mp4])

		proc = subprocess.run(cmd, capture_output=True, timeout=150, **_hidden_subprocess_kwargs())
		if proc.returncode == 0 and os.path.isfile(tmp_mp4) and os.path.getsize(tmp_mp4) > 2048:
			os.replace(tmp_mp4, output_mp4)
			if strip_meta:
				sanitize_mp4_atoms_inplace(output_mp4)
			else:
				scrub_filesystem_traces(output_mp4)
			return True
	except Exception as e:
		log.debugWarning(f"kTikTok _render_slideshow_mp4_with_ffmpeg warning: {e}")
	finally:
		for tmp_f in (concat_txt, tmp_mp4):
			if os.path.exists(tmp_f):
				try:
					os.remove(tmp_f)
				except Exception:
					pass
	return False


def _save_slideshow_album(img_urls, music_url, title, out_dir, fn_mode, settings, opener=None, status_cb=None):
	global _last_downloaded_path
	strip_meta = bool(settings.get("strip_metadata", True))
	auto_ff = bool(settings.get("auto_install_ffmpeg", True))
	ffmpeg_bin = find_binary("ffmpeg")
	if not ffmpeg_bin and auto_ff:
		ffmpeg_bin = _bootstrap_compact_ffmpeg_windows(status_cb=status_cb)

	folder_name = build_clean_filename(title, ext="", mode=fn_mode, prefix="Album")
	album_dir = _unique_filepath(out_dir, folder_name)
	os.makedirs(album_dir, exist_ok=True)
	downloaded_imgs = []
	for idx, img_u in enumerate(img_urls, start=1):
		raw_img_dest = os.path.join(album_dir, f"Anh_{idx:02d}.img")
		try:
			_stream_url_to_file(img_u, raw_img_dest, opener=opener, expected_kind="image")
			clean_img = _finalize_clean_image_file(raw_img_dest, strip_meta=strip_meta, ffmpeg_bin=ffmpeg_bin)
			downloaded_imgs.append(clean_img)
		except Exception as e_img:
			log.debugWarning(f"kTikTok slide {idx} download skipped: {e_img}")

	if not downloaded_imgs:
		try:
			os.rmdir(album_dir)
		except Exception:
			pass
		raise RuntimeError("Không tải được ảnh hợp lệ trong bộ ảnh trượt.")

	clean_audio_path = ""
	if music_url:
		try:
			raw_aud = os.path.join(album_dir, "Nhac_nen.mp3")
			_stream_url_to_file(music_url, raw_aud, opener=opener, expected_kind="audio")
			clean_audio_path, _ = _post_process_downloaded_audio(raw_aud, album_dir, settings, status_cb=status_cb)
		except Exception:
			clean_audio_path = ""

	synthesized_mp4 = os.path.join(album_dir, "Video_Ghep_Nhac.mp4")
	has_synth_video = _render_slideshow_mp4_with_ffmpeg(
		downloaded_imgs,
		clean_audio_path,
		synthesized_mp4,
		ffmpeg_bin,
		strip_meta=strip_meta,
	)

	primary_target = synthesized_mp4 if has_synth_video else downloaded_imgs[0]
	with _download_lock:
		_last_downloaded_path = primary_target
		_recent_history.appendleft({
			"time": time.strftime("%H:%M:%S %d/%m/%Y"),
			"path": primary_target,
			"type": f"Video ghép từ {len(downloaded_imgs)} ảnh sạch" if has_synth_video else f"Bộ ảnh sạch ({len(downloaded_imgs)} ảnh)",
		})

	return {
		"ok": True,
		"filepath": primary_target,
		"filename": os.path.basename(album_dir),
		"is_slideshow": True,
		"synthesized_video": has_synth_video,
		"image_count": len(downloaded_imgs),
		"trimmed_seconds": 0.0,
		"overlay_cleaned": False,
		"h264_normalized": has_synth_video,
		"metadata_stripped": strip_meta,
	}


# ----------------------------------------------------------------------
# Unified End-to-End 8-Layer Clean Download & Sanitizer Entry Points
# ----------------------------------------------------------------------
def download_clean_media_sync(target, audio_only=False, custom_settings=None, status_cb=None):
	"""
	target can be a URL string OR a context dict:
	  {'url': str, 'video_id': str, 'is_photo': bool, 'creator': str, 'display_author': str,
	   'caption': str, 'duration_sec': float, 'direct_video_src': str, 'direct_image_urls': list}
	Executes the 8-layer verified download pipeline, enforces strict container/codec validation,
	normalizes ByteVC1/HEVC to universal H.264, trims logo outros, and scrubs 100% of metadata.
	"""
	global _last_downloaded_path
	if is_secure_screen():
		return {"ok": False, "error": "Tính năng tải tệp bị khóa trên màn hình bảo mật Windows."}

	settings = custom_settings or load_download_settings()
	out_dir = settings.get("download_dir") or get_default_download_dir()
	os.makedirs(out_dir, exist_ok=True)

	raw_url = ""
	video_id = ""
	is_photo_hint = False
	creator = ""
	display_author = ""
	caption = ""
	duration_sec = 0.0
	direct_video_src = ""
	direct_image_urls = []

	if isinstance(target, dict):
		raw_url = str(target.get("url") or "").strip()
		video_id = str(target.get("video_id") or "").strip()
		is_photo_hint = bool(target.get("is_photo", False))
		creator = str(target.get("creator") or "").strip()
		display_author = str(target.get("display_author") or "").strip()
		caption = str(target.get("caption") or "").strip()
		duration_sec = float(target.get("duration_sec") or 0.0)
		direct_video_src = str(target.get("direct_video_src") or "").strip()
		direct_image_urls = list(target.get("direct_image_urls") or [])
		if not raw_url and video_id:
			raw_url = build_url_from_video_id(video_id, creator, is_photo=is_photo_hint)
	else:
		raw_url = str(target or "").strip()

	prefer_hd = bool(settings.get("prefer_hd", True))
	fn_mode = settings.get("filename_mode", "clean_timestamp")
	expected_kind = "audio" if audio_only else "video"

	clean_url = clean_tiktok_share_url(raw_url) if raw_url else ""
	resolved_url = resolve_short_url(clean_url) if (clean_url and "tiktok.com" in clean_url.lower()) else ""
	if not video_id and resolved_url:
		video_id = extract_aweme_id_from_url_or_text(resolved_url)

	# Enrich missing caption/author via public oEmbed if we have a specific URL
	if resolved_url and is_specific_video_url(resolved_url) and not caption:
		oemb = _fetch_tiktok_oembed_info(resolved_url)
		if oemb.get("title"):
			caption = oemb["title"]
		if oemb.get("author_unique_id") and not creator:
			creator = oemb["author_unique_id"]

	saved_path = ""
	meta = None
	errors = []

	# LAYER 1 & LAYER 7: TikWM Direct URL or Precision Creator+Caption+Duration Matcher
	try:
		if resolved_url and is_specific_video_url(resolved_url):
			meta = _resolve_via_tikwm(resolved_url, prefer_hd=prefer_hd)
		elif creator or display_author or caption:
			meta = resolve_video_by_creator_and_caption(
				creator,
				caption,
				prefer_hd=prefer_hd,
				display_author=display_author,
				expected_duration_sec=duration_sec,
			)
			if meta.get("canonical_url") and not resolved_url:
				resolved_url = meta["canonical_url"]
				if not video_id:
					video_id = extract_aweme_id_from_url_or_text(resolved_url)
	except Exception as e_meta:
		errors.append(str(e_meta))

	if not resolved_url and not video_id and meta is None and not direct_video_src and not direct_image_urls:
		return {
			"ok": False,
			"error": "Chưa xác định được đúng video đang mở trên màn hình. Hãy đảm bảo video đang hiển thị ở giữa cửa sổ TikTok rồi nhấn lại phím D.",
		}

	if meta is not None:
		try:
			title = meta.get("title", "") or caption
			if not audio_only and meta.get("images"):
				return _save_slideshow_album(
					meta["images"],
					meta.get("music_url", ""),
					title,
					out_dir,
					fn_mode,
					settings,
					status_cb=status_cb,
				)

			if audio_only:
				music_u = meta.get("music_url") or meta.get("video_url")
				if not music_u:
					raise RuntimeError("Không tìm thấy luồng âm thanh.")
				dest_name = build_clean_filename(title, ext=".mp3", mode=fn_mode, prefix="Audio")
				dest_path = _unique_filepath(out_dir, dest_name)
				_stream_url_to_file(music_u, dest_path, expected_kind="audio")
				saved_path = dest_path
			else:
				cands = list(meta.get("video_candidates") or [])
				if not cands:
					for k in ("video_url", "fallback_video_url"):
						if meta.get(k) and meta[k] not in cands:
							cands.append(meta[k])
				if not cands:
					raise RuntimeError("Không có URL video sạch từ TikWM.")
				dest_name = build_clean_filename(title, ext=".mp4", mode=fn_mode, prefix="Video")
				dest_path = _unique_filepath(out_dir, dest_name)
				dl_ok = False
				last_c_err = None
				for cand_u in cands:
					try:
						_stream_url_to_file(cand_u, dest_path, expected_kind="video")
						dl_ok = True
						break
					except Exception as ce:
						last_c_err = ce
				if not dl_ok:
					raise RuntimeError(str(last_c_err or "Luồng TikWM không hợp lệ."))
				saved_path = dest_path
		except Exception as e_dl:
			errors.append(str(e_dl))

	# LAYER 2: TikTok Mobile App Aweme v1 Feed API (direct unwatermarked edge!)
	if not saved_path and video_id:
		try:
			ext = ".m4a" if audio_only else ".mp4"
			prefix = "Audio" if audio_only else "Video"
			dest_path = _unique_filepath(out_dir, build_clean_filename(caption, ext=ext, mode=fn_mode, prefix=prefix))
			mob_res = _resolve_and_download_via_mobile_aweme_api(
				video_id,
				dest_path,
				audio_only=audio_only,
				prefer_hd=prefer_hd,
			)
			mob_title = mob_res.get("title") or caption
			if mob_res.get("is_slideshow") and mob_res.get("images"):
				return _save_slideshow_album(
					mob_res["images"],
					mob_res.get("music_url", ""),
					mob_title,
					out_dir,
					fn_mode,
					settings,
					status_cb=status_cb,
				)
			if fn_mode == "clean_title" and mob_title and not caption and os.path.isfile(dest_path):
				renamed = _unique_filepath(out_dir, build_clean_filename(mob_title, ext=ext, mode=fn_mode, prefix=prefix))
				os.replace(dest_path, renamed)
				dest_path = renamed
			saved_path = dest_path
		except Exception as e_mob:
			errors.append(str(e_mob))

	# LAYER 3: TikTok Web SSR Hydration Parser
	if not saved_path and resolved_url:
		try:
			ext = ".m4a" if audio_only else ".mp4"
			prefix = "Audio" if audio_only else "Video"
			dest_path = _unique_filepath(out_dir, build_clean_filename(caption, ext=ext, mode=fn_mode, prefix=prefix))
			ssr_res = _resolve_and_download_via_tiktok_ssr(
				resolved_url,
				dest_path,
				audio_only=audio_only,
				prefer_hd=prefer_hd,
			)
			ssr_title = ssr_res.get("title") or caption
			if ssr_res.get("is_slideshow") and ssr_res.get("images"):
				return _save_slideshow_album(
					ssr_res["images"],
					ssr_res.get("music_url", ""),
					ssr_title,
					out_dir,
					fn_mode,
					settings,
					opener=ssr_res.get("opener"),
					status_cb=status_cb,
				)
			if fn_mode == "clean_title" and ssr_title and not caption and os.path.isfile(dest_path):
				renamed = _unique_filepath(out_dir, build_clean_filename(ssr_title, ext=ext, mode=fn_mode, prefix=prefix))
				os.replace(dest_path, renamed)
				dest_path = renamed
			saved_path = dest_path
		except Exception as e_ssr:
			errors.append(str(e_ssr))

	# LAYER 4: TikTok Official Embed v2 Player
	if not saved_path and (resolved_url or video_id):
		try:
			ext = ".m4a" if audio_only else ".mp4"
			prefix = "Audio" if audio_only else "Video"
			dest_path = _unique_filepath(out_dir, build_clean_filename(caption, ext=ext, mode=fn_mode, prefix=prefix))
			emb_target = resolved_url or build_url_from_video_id(video_id, creator)
			emb_res = _resolve_and_download_via_tiktok_embed(
				emb_target,
				dest_path,
				audio_only=audio_only,
				prefer_hd=prefer_hd,
			)
			emb_title = emb_res.get("title") or caption
			if emb_res.get("is_slideshow") and emb_res.get("images"):
				return _save_slideshow_album(
					emb_res["images"],
					emb_res.get("music_url", ""),
					emb_title,
					out_dir,
					fn_mode,
					settings,
					opener=emb_res.get("opener"),
					status_cb=status_cb,
				)
			if fn_mode == "clean_title" and emb_title and not caption and os.path.isfile(dest_path):
				renamed = _unique_filepath(out_dir, build_clean_filename(emb_title, ext=ext, mode=fn_mode, prefix=prefix))
				os.replace(dest_path, renamed)
				dest_path = renamed
			saved_path = dest_path
		except Exception as e_emb:
			errors.append(str(e_emb))

	# LAYER 5: LoveTik Clean No-Watermark Mirror API
	if not saved_path and resolved_url:
		try:
			lt_meta = _resolve_via_lovetik(resolved_url)
			lt_title = lt_meta.get("title") or caption
			if not audio_only and lt_meta.get("images"):
				return _save_slideshow_album(
					lt_meta["images"],
					lt_meta.get("music_url", ""),
					lt_title,
					out_dir,
					fn_mode,
					settings,
					status_cb=status_cb,
				)
			if audio_only:
				m_u = lt_meta.get("music_url")
				if not m_u:
					raise RuntimeError("LoveTik không có luồng nhạc.")
				dest_path = _unique_filepath(out_dir, build_clean_filename(lt_title, ext=".mp3", mode=fn_mode, prefix="Audio"))
				_stream_url_to_file(m_u, dest_path, expected_kind="audio")
				saved_path = dest_path
			else:
				v_cands = lt_meta.get("video_candidates") or []
				if not v_cands:
					raise RuntimeError("LoveTik không có luồng video.")
				dest_path = _unique_filepath(out_dir, build_clean_filename(lt_title, ext=".mp4", mode=fn_mode, prefix="Video"))
				for vu in v_cands[:3]:
					try:
						_stream_url_to_file(vu, dest_path, expected_kind="video")
						saved_path = dest_path
						break
					except Exception:
						continue
		except Exception as e_lt:
			errors.append(str(e_lt))

	# LAYER 6: Auto-Self-Updating yt-dlp Engine
	auto_tools = bool(settings.get("auto_install_ffmpeg", True))
	if not saved_path and resolved_url and (find_binary("yt-dlp") or (auto_tools and os.name == "nt")):
		try:
			saved_path = _download_via_ytdlp(
				resolved_url,
				out_dir,
				audio_only=audio_only,
				fn_mode=fn_mode,
				auto_bootstrap=auto_tools,
				status_cb=status_cb,
			)
		except Exception as e_yt:
			errors.append(str(e_yt))

	# LAYER 8: Direct Active-Viewport <video> / <img> Stream Capture
	if not saved_path:
		if not audio_only and direct_image_urls:
			try:
				return _save_slideshow_album(
					direct_image_urls,
					"",
					caption,
					out_dir,
					fn_mode,
					settings,
					status_cb=status_cb,
				)
			except Exception as e_di:
				errors.append(str(e_di))
		if direct_video_src and direct_video_src.lower().startswith(("http://", "https://")):
			try:
				ext = ".mp3" if audio_only else ".mp4"
				prefix = "Audio" if audio_only else "Video"
				dest_path = _unique_filepath(out_dir, build_clean_filename(caption, ext=ext, mode=fn_mode, prefix=prefix))
				_stream_url_to_file(direct_video_src, dest_path, expected_kind=expected_kind)
				saved_path = dest_path
			except Exception as e_dv:
				errors.append(str(e_dv))

	if not saved_path or not os.path.isfile(saved_path):
		log.warning(f"kTikTok download failed across all engines: {' | '.join(errors)}")
		return {
			"ok": False,
			"error": "Không thể tải video hiện tại sau khi thử tất cả máy chủ giải mã. Hãy kiểm tra kết nối mạng hoặc thử lướt sang video kế tiếp rồi quay lại.",
			"details": " | ".join(errors),
		}

	# Automatic Post-Processing Sanitizer & Universal H.264 Normalizer
	post_info = {"trimmed_seconds": 0.0, "overlay_cleaned": False, "metadata_stripped": False, "h264_normalized": False}
	if not audio_only and saved_path.lower().endswith((".mp4", ".webm", ".mkv", ".mov")):
		if not saved_path.lower().endswith(".mp4"):
			mp4_renamed = _unique_filepath(out_dir, os.path.splitext(os.path.basename(saved_path))[0] + ".mp4")
			os.replace(saved_path, mp4_renamed)
			saved_path = mp4_renamed
		post_info = post_process_downloaded_video(saved_path, settings, status_cb=status_cb)
	elif audio_only:
		saved_path, stripped_ok = _post_process_downloaded_audio(saved_path, out_dir, settings, status_cb=status_cb)
		post_info["metadata_stripped"] = stripped_ok

	with _download_lock:
		_last_downloaded_path = saved_path
		_recent_history.appendleft({
			"time": time.strftime("%H:%M:%S %d/%m/%Y"),
			"path": saved_path,
			"type": "Âm thanh sạch" if audio_only else "Video H.264 sạch không logo",
		})

	return {
		"ok": True,
		"filepath": saved_path,
		"filename": os.path.basename(saved_path),
		"is_slideshow": False,
		"trimmed_seconds": post_info["trimmed_seconds"],
		"overlay_cleaned": post_info["overlay_cleaned"],
		"h264_normalized": post_info.get("h264_normalized", False),
		"metadata_stripped": post_info["metadata_stripped"],
	}


def start_clean_download_async(target, audio_only=False, on_complete=None, on_progress=None):
	t_key = make_target_key(target, audio_only=audio_only)

	def _worker():
		global _active_downloads
		with _download_lock:
			_active_downloads += 1
			if t_key:
				_inflight_targets.add(t_key)
		try:
			res = download_clean_media_sync(target, audio_only=audio_only, status_cb=on_progress)
		except Exception as e:
			log.warning(f"kTikTok start_clean_download_async crashed: {e}")
			res = {"ok": False, "error": f"Lỗi khi xử lý video: {e}"}
		finally:
			with _download_lock:
				_active_downloads = max(0, _active_downloads - 1)
				if t_key:
					_inflight_targets.discard(t_key)
		if callable(on_complete):
			on_complete(res)

	t = threading.Thread(target=_worker, name="kTikTokCleanDownloader", daemon=True)
	t.start()
	return t


def install_free_media_tools_async(on_status=None, on_done=None):
	def _notify(msg):
		if callable(on_status):
			try:
				on_status(msg)
			except Exception:
				pass

	def _worker():
		if is_secure_screen():
			if callable(on_done):
				on_done(False, [], "Màn hình bảo mật Windows không cho phép tải công cụ.")
			return
		tools_dir = get_tools_dir()
		installed = []
		try:
			status = get_tools_status()
			if not status["has_ytdlp"] and os.name == "nt":
				_notify("Đang tải công cụ yt-dlp miễn phí...")
				ytdlp_dest = os.path.join(tools_dir, "yt-dlp.exe")
				_stream_url_to_file(YTDLP_WIN_URL, ytdlp_dest, headers={"Referer": "https://github.com/"}, timeout=75, max_total_sec=110)
				installed.append("yt-dlp")

			if not status["has_ffmpeg"]:
				ff = _bootstrap_compact_ffmpeg_windows(status_cb=_notify)
				if ff:
					installed.append("FFmpeg")

			if callable(on_done):
				on_done(bool(find_binary("ffmpeg")), installed, "")
		except Exception as e:
			log.warning(f"kTikTok install_free_media_tools_async error: {e}")
			if callable(on_done):
				on_done(False, installed, str(e))

	t = threading.Thread(target=_worker, name="kTikTokToolsInstaller", daemon=True)
	t.start()
	return t


def open_downloaded_location(filepath=None):
	if is_secure_screen():
		return False, "Bị khóa trên màn hình bảo mật"
	target = filepath or get_last_downloaded_path()
	settings = load_download_settings()
	folder = settings.get("download_dir") or get_default_download_dir()
	os.makedirs(folder, exist_ok=True)

	if os.name == "nt":
		try:
			if target and os.path.exists(target):
				if os.path.isfile(target):
					subprocess.Popen(["explorer.exe", f"/select,{os.path.normpath(target)}"])
					return True, os.path.basename(target)
				elif os.path.isdir(target):
					os.startfile(target)
					return True, os.path.basename(target)
			os.startfile(folder)
			return True, folder
		except Exception as e:
			log.debugWarning(f"kTikTok open_downloaded_location failed: {e}")
			return False, str(e)
	return False, folder
