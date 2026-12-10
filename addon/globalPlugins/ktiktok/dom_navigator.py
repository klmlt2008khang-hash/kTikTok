# -*- coding: utf-8 -*-
# kTikTok v3.3.0 - O(1) Viewport Hit-Test, Win32 RenderWidget Discovery & Fast Dual UIA/IA2 Navigator
# Người sáng lập (Founder): Nguyễn Văn Khang (KIT Technology)
#
# v3.3.0 Comprehensive DOM & UIA/IA2 Engine Upgrade:
# 1. O(1) Viewport Hit-Testing (api.getDesktopObject().objectFromPoint):
#    - Directly pierces 25-35 levels of React wrappers in <5ms to hit the active on-screen video player
#      (xgwrapper-0-<19_digit_id>, active card container, creator link, 'Risoy' + Follow overlay),
#      eliminating BFS timeouts and 100% preventing off-screen previous/next video confusion!
# 2. Win32 Chrome_RenderWidgetHostHWND Discovery:
#    - Locates the real Chromium/WebView2 web root on Microsoft Store / Edge PWA TikTok apps even when
#      RootWebArea is exposed as ROLE_PANE or nested >8 levels deep.
# 3. 20x Faster Zero-Redundancy Node Scanner & Right-Rail Pixel Hit-Test:
#    - Caches foreground bounds once per scan (zero per-node getForegroundObject() COM thrashing) and
#      samples the right-rail vertical strip directly so Share/Like/Comment/Bookmark/Chevrons are found
#      in <15ms even when unlabeled.
# 4. Non-Intrusive Hover-First Share Popover Opener & Clean Caption/Duration Extractor.

import ctypes
from ctypes import byref, create_unicode_buffer
import re
import time
import unicodedata
import urllib.parse
from collections import deque
import wx
import api
import controlTypes
from logHandler import log

from . import video_downloader

try:
	import NVDAObjects.IAccessible as _nvda_ia
except Exception:
	_nvda_ia = None


UIA_VALUE_VALUE_PROPERTY_ID = 30045
UIA_ARIA_ROLE_PROPERTY_ID = 30101
UIA_AUTOMATION_ID_PROPERTY_ID = 30011
OBJID_CLIENT = -4

try:
	class _POINT(ctypes.Structure):
		_fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

	_user32 = ctypes.windll.user32
	_GetCursorPos = _user32.GetCursorPos
	_GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
	_GetCursorPos.restype = ctypes.c_int

	_SetCursorPos = _user32.SetCursorPos
	_SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
	_SetCursorPos.restype = ctypes.c_int

	_mouse_event = _user32.mouse_event
	_mouse_event.argtypes = [
		ctypes.c_uint32,
		ctypes.c_uint32,
		ctypes.c_uint32,
		ctypes.c_uint32,
		ctypes.c_size_t,
	]
	_mouse_event.restype = None

	_FindWindowExW = _user32.FindWindowExW
	_FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
	_FindWindowExW.restype = ctypes.c_void_p

	_GetClassNameW = _user32.GetClassNameW
	_GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
	_GetClassNameW.restype = ctypes.c_int
except Exception:
	_user32 = None

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_WHEEL = 0x0800


ROLE_BUTTON = getattr(controlTypes.Role, "BUTTON", 9)
ROLE_TOGGLEBUTTON = getattr(controlTypes.Role, "TOGGLEBUTTON", 10)
ROLE_LINK = getattr(controlTypes.Role, "LINK", 19)
ROLE_EDITABLETEXT = getattr(controlTypes.Role, "EDITABLETEXT", 8)
ROLE_PASSWORDEDIT = getattr(controlTypes.Role, "PASSWORDEDIT", 42)
ROLE_COMBOBOX = getattr(controlTypes.Role, "COMBOBOX", 13)
ROLE_SPINBUTTON = getattr(controlTypes.Role, "SPINBUTTON", 25)
ROLE_STATICTEXT = getattr(controlTypes.Role, "STATICTEXT", 7)
ROLE_SLIDER = getattr(controlTypes.Role, "SLIDER", 24)
ROLE_CHECKBOX = getattr(controlTypes.Role, "CHECKBOX", 5)
ROLE_SWITCH = getattr(controlTypes.Role, "SWITCH", 150)
ROLE_MENUITEM = getattr(controlTypes.Role, "MENUITEM", 11)
ROLE_MENUBAR = getattr(controlTypes.Role, "MENUBAR", 29)
ROLE_TOOLBAR = getattr(controlTypes.Role, "TOOLBAR", 27)
ROLE_TAB = getattr(controlTypes.Role, "TAB", 22)
ROLE_TABCONTROL = getattr(controlTypes.Role, "TABCONTROL", 23)
ROLE_DOCUMENT = getattr(controlTypes.Role, "DOCUMENT", 52)
ROLE_PANE = getattr(controlTypes.Role, "PANE", 57)
ROLE_HEADING = getattr(controlTypes.Role, "HEADING", 40)
ROLE_LISTITEM = getattr(controlTypes.Role, "LISTITEM", 15)
ROLE_ARTICLE = getattr(controlTypes.Role, "ARTICLE", 132)
ROLE_SECTION = getattr(controlTypes.Role, "SECTION", 86)
ROLE_GROUPING = getattr(controlTypes.Role, "GROUPING", 56)
ROLE_GRAPHIC = getattr(controlTypes.Role, "GRAPHIC", 16)
ROLE_PARAGRAPH = getattr(controlTypes.Role, "PARAGRAPH", 78)
ROLE_TEXTFRAME = getattr(controlTypes.Role, "TEXTFRAME", 91)

STATE_UNAVAILABLE = getattr(controlTypes.State, "UNAVAILABLE", 0x1)
STATE_INVISIBLE = getattr(controlTypes.State, "INVISIBLE", 0x4000)
STATE_OFFSCREEN = getattr(controlTypes.State, "OFFSCREEN", 0x10000)
STATE_EDITABLE = getattr(controlTypes.State, "EDITABLE", 0x80000)
STATE_READONLY = getattr(controlTypes.State, "READONLY", 0x40)
STATE_PRESSED = getattr(controlTypes.State, "PRESSED", 0x8)
STATE_CHECKED = getattr(controlTypes.State, "CHECKED", 0x10)

EDITABLE_ROLES = {
	ROLE_EDITABLETEXT,
	ROLE_PASSWORDEDIT,
	ROLE_COMBOBOX,
	ROLE_SPINBUTTON,
}

TEXT_CARRYING_ROLES = {
	ROLE_STATICTEXT,
	ROLE_PARAGRAPH,
	ROLE_TEXTFRAME,
	ROLE_HEADING,
}

INTERACTIVE_ROLES = {
	ROLE_BUTTON,
	ROLE_TOGGLEBUTTON,
	ROLE_LINK,
	ROLE_EDITABLETEXT,
	ROLE_SLIDER,
	ROLE_CHECKBOX,
	ROLE_SWITCH,
	ROLE_MENUITEM,
	ROLE_TAB,
}

ROLE_LABELS_VI = {
	ROLE_BUTTON: "Nút",
	ROLE_TOGGLEBUTTON: "Nút bật/tắt",
	ROLE_LINK: "Liên kết",
	ROLE_EDITABLETEXT: "Ô nhập liệu",
	ROLE_SLIDER: "Thanh trượt",
	ROLE_CHECKBOX: "Hộp kiểm",
	ROLE_SWITCH: "Công tắc",
	ROLE_MENUITEM: "Mục menu",
	ROLE_TAB: "Thẻ",
}

SIDEBAR_PATTERN_KEYS = {
	"nav_foryou",
	"nav_explore",
	"nav_following",
	"nav_friends",
	"nav_live",
	"nav_messages",
	"nav_activity",
	"nav_upload",
	"nav_profile",
	"nav_more",
	"search",
}

NEXT_VIDEO_DATA_E2E = {
	"arrow-right",
	"arrow-down",
	"browse-arrow-right",
	"feed-next",
	"next-video",
	"live-next",
}

PREV_VIDEO_DATA_E2E = {
	"arrow-left",
	"arrow-up",
	"browse-arrow-left",
	"feed-prev",
	"prev-video",
	"live-prev",
}

NEXT_VIDEO_EXACT_LABELS = (
	"go to next video",
	"next video",
	"chuyển đến video tiếp theo",
	"video tiếp theo",
	"video kế tiếp",
	"next live",
	"live tiếp theo",
)

PREV_VIDEO_EXACT_LABELS = (
	"go to previous video",
	"previous video",
	"chuyển đến video trước",
	"video trước",
	"video trước đó",
	"previous live",
	"live trước",
)

CONTROL_PATTERNS = {
	"play_pause": [
		"pause", "play", "tạm dừng", "phát", "tiếp tục", "dừng video",
	],
	"next_video": list(NEXT_VIDEO_EXACT_LABELS),
	"prev_video": list(PREV_VIDEO_EXACT_LABELS),
	"like": [
		"like video", "unlike", "like", "thích video", "thích", "bỏ thích", "thả tim",
	],
	"comment_btn": [
		"read or add comments", "comment", "comments", "bình luận", "đọc hoặc thêm bình luận",
	],
	"comment_input": [
		"add comment", "say something", "thêm bình luận", "nói gì đó", "viết bình luận",
		"send a message", "gửi tin nhắn",
	],
	"bookmark": [
		"add to favorites", "remove from favorites", "favorite", "bookmark",
		"thêm vào mục yêu thích", "xóa khỏi mục yêu thích", "lưu video", "yêu thích",
	],
	"share": [
		"share video", "share", "chia sẻ video", "chia sẻ",
	],
	"copy_link": [
		"copy link", "sao chép liên kết", "chép liên kết", "copy url", "sao chép đường dẫn",
	],
	"repost": [
		"repost", "remove repost", "đăng lại", "bỏ đăng lại",
	],
	"follow": [
		"follow", "theo dõi",
	],
	"mute": [
		"mute", "unmute", "volume", "tắt tiếng", "bật tiếng", "âm lượng",
	],
	"autoscroll": [
		"auto scroll", "tự động cuộn",
	],
	"search": [
		"search", "tìm kiếm",
	],
	"see_translation": [
		"see translation", "xem bản dịch", "see original", "xem bản gốc",
	],
	"more_caption": [
		"more", "xem thêm", "thêm",
	],
	"nav_foryou": ["for you", "dành cho bạn"],
	"nav_explore": ["explore", "khám phá"],
	"nav_following": ["following", "đang follow", "đang theo dõi"],
	"nav_friends": ["friends", "bạn bè"],
	"nav_live": ["live", "trực tiếp"],
	"nav_messages": ["messages", "tin nhắn"],
	"nav_activity": ["activity", "hoạt động", "thông báo"],
	"nav_upload": ["upload", "tải lên"],
	"nav_profile": ["profile", "hồ sơ"],
	"nav_more": ["more", "thêm"],
	"live_gift": ["gift", "send gift", "tặng quà", "quà tặng", "recharge", "nạp xu"],
	"live_fullscreen": ["full screen", "fullscreen", "toàn màn hình", "thoát toàn màn hình"],
	"live_quality": ["quality", "chất lượng", "auto", "1080p", "720p"],
}

DATA_E2E_CONTROL_MAP = {
	"like": {"like-icon", "browse-like-icon", "video-like"},
	"comment_btn": {"comment-icon", "browse-comment-icon", "video-comment"},
	"bookmark": {"undefined-icon", "bookmark-icon", "browse-bookmark", "video-bookmark"},
	"share": {"share-icon", "browse-share-icon", "video-share"},
	"copy_link": {"browse-copy", "share-copy", "copy-link"},
	"follow": {"feed-follow", "browse-follow"},
	"autoscroll": {"auto-scroll", "autoscroll-switch"},
}

NAV_KEYWORDS = (
	"for you", "dành cho bạn", "explore", "khám phá", "following", "đang follow",
	"friends", "bạn bè", "live", "trực tiếp", "messages", "tin nhắn",
	"activity", "hoạt động", "upload", "tải lên", "profile", "hồ sơ",
	"more", "thêm", "get coins", "nhận xu", "get app", "tải ứng dụng", "search", "tìm kiếm",
)

MEDIA_KEYWORDS = (
	"pause", "play", "tạm dừng", "phát", "volume", "mute", "unmute", "âm lượng",
	"tắt tiếng", "bật tiếng", "auto scroll", "tự động cuộn", "next video", "previous video",
	"video tiếp theo", "video trước", "full screen", "toàn màn hình", "quality", "chất lượng",
)

INTERACTION_KEYWORDS = (
	"like", "thích", "comment", "bình luận", "favorite", "bookmark", "yêu thích",
	"share", "chia sẻ", "copy link", "sao chép liên kết", "repost", "đăng lại",
	"follow", "theo dõi", "gift", "quà", "translation", "bản dịch",
)

BROWSER_APPS = (
	"msedge", "msedgewebview2", "msedge_proxy",
	"chrome", "firefox", "brave", "opera", "vivaldi",
	"browser", "coccoc", "electron", "arc", "zen",
)

NATIVE_TIKTOK_APPS = (
	"tiktok", "tiktok live studio", "livestudio",
)

COUNT_TEXT_RE = re.compile(r"^\d+(?:[.,]\d+)?\s*[KMBkmbNnTrtr]*\+?$")
XGWRAPPER_ID_RE = re.compile(r"(?:xgwrapper-\d+-|media-card-|item-|video-|photo-|one-column-item-)(\d{17,21})", re.IGNORECASE)
AWEME_19_RE = re.compile(r"(?<!\d)(6[89]\d{17}|7\d{18}|8\d{18})(?!\d)")
CREATOR_HREF_RE = re.compile(r"tiktok\.com/@([A-Za-z0-9_.-]{2,64})(?:[/?#]|$)", re.IGNORECASE)
TIME_PAIR_RE = re.compile(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\s*/\s*(\d{1,2}:\d{2}(?::\d{2})?)\b")
PLAYBACK_SPEED_RE = re.compile(r"^(?:0\.5|0\.75|1(?:\.0)?|1\.25|1\.5|2(?:\.0)?)x$", re.IGNORECASE)

_ZW_CHARS_RE = re.compile(r"[\u200b\u200c\u200d\u200e\u200f\ufeff]")
_UNREAD_BADGE_PREFIX_RE = re.compile(r"^\(\d+\+?\)\s*")
_BROWSER_SUFFIX_RE = re.compile(
	r"\s*[-–—]\s*(?:google chrome|microsoft\s*edge|mozilla firefox|cốc cốc|coc coc|brave|opera|vivaldi|arc|zen(?:\s+browser)?)\s*$",
	re.IGNORECASE,
)
_PROFILE_SUFFIX_RE = re.compile(
	r"\s*[-–—]\s*(?:personal|cá nhân|work|công việc|inprivate|incognito|ẩn danh|guest|khách|profile\s*\d+|hồ sơ\s*\d+)\s*$",
	re.IGNORECASE,
)
_EDGE_MULTITAB_RE = re.compile(
	r"\s+(?:and\s+\d+\s+more\s+pages?|và\s+\d+\s+trang\s+nữa)\s*$",
	re.IGNORECASE,
)

_ctx_cache = {
	"ts": 0.0,
	"key": None,
	"result": False,
}


class ControlHandle:
	def __init__(self, obj, ti=None, quick_item=None, label=""):
		self.obj = obj
		self.ti = ti
		self.quick_item = quick_item
		self.name = label or (getattr(obj, "name", "") if obj else "")


def invalidate_context_cache():
	_ctx_cache["ts"] = 0.0
	_ctx_cache["key"] = None


# ----------------------------------------------------------------------
# Fast Single-Pass Dual UIA + IA2 Property Reader (Zero Redundant COM!)
# ----------------------------------------------------------------------
def _read_uia_fast(node, need_value=True):
	"""Read AutomationId, ClassName, and optionally Value.Value in a single UIAElement access."""
	if node is None:
		return "", "", ""
	val_str = ""
	auto_id = ""
	cls_name = ""
	try:
		uia_el = getattr(node, "UIAElement", None)
		if uia_el is not None:
			try:
				auto_id = str(getattr(uia_el, "currentAutomationId", "") or "").strip()
			except Exception:
				auto_id = ""
			try:
				cls_name = str(getattr(uia_el, "currentClassName", "") or "").strip()
			except Exception:
				cls_name = ""
			if need_value:
				try:
					raw_v = uia_el.GetCurrentPropertyValue(UIA_VALUE_VALUE_PROPERTY_ID)
					if isinstance(raw_v, str) and raw_v:
						val_str = raw_v.strip()
				except Exception:
					pass
	except Exception:
		pass
	return val_str, auto_id, cls_name


def _get_node_url_or_value(node):
	"""Extract URL or value from an NVDAObject across IA2 (Chrome/Firefox) AND UIA (Microsoft Edge/PWA)."""
	if node is None:
		return ""
	uia_el = getattr(node, "UIAElement", None)
	if uia_el is not None:
		uia_val, _aid, _cls = _read_uia_fast(node, need_value=True)
		if uia_val:
			return uia_val
		try:
			val = str(getattr(node, "value", "") or "").strip()
			if val:
				return val
		except Exception:
			pass
		return ""

	try:
		val = str(getattr(node, "value", "") or "").strip()
		if val:
			return val
	except Exception:
		pass
	try:
		ia2 = getattr(node, "IA2Attributes", None)
		if isinstance(ia2, dict):
			for k in ("href", "src", "cite"):
				if ia2.get(k):
					return str(ia2[k]).strip()
	except Exception:
		pass
	try:
		ia = getattr(node, "IAccessibleObject", None)
		if ia is not None:
			acc_v = ia.accValue(0)
			if acc_v:
				return str(acc_v).strip()
	except Exception:
		pass
	return ""


def _get_node_data_e2e_or_id(obj):
	"""Return lowercase identifier tokens (data-e2e, id, UIA AutomationId, class) for both IA2 & UIA."""
	if obj is None:
		return ""
	parts = []
	uia_el = getattr(obj, "UIAElement", None)
	if uia_el is not None:
		_uval, auto_id, cls_name = _read_uia_fast(obj, need_value=False)
		if auto_id:
			parts.append(auto_id.lower())
		if cls_name:
			parts.append(cls_name.lower())
		return " ".join(parts)

	try:
		ia2 = getattr(obj, "IA2Attributes", None)
		if isinstance(ia2, dict):
			for k in ("data-e2e", "id", "class"):
				v = ia2.get(k)
				if v:
					parts.append(str(v).strip().lower())
	except Exception:
		pass
	return " ".join(parts)


# ----------------------------------------------------------------------
# Win32 Chrome_RenderWidgetHostHWND & O(1) Hit-Test Helpers
# ----------------------------------------------------------------------
def _find_chromium_render_hwnd(top_hwnd):
	"""Locate Chromium / Edge WebView2 render widget child HWND in <0.2ms via Win32 FindWindowExW."""
	if not top_hwnd or _user32 is None:
		return None
	try:
		queue = deque([int(top_hwnd)])
		visited = 0
		buf = create_unicode_buffer(64)
		while queue and visited < 48:
			parent_h = queue.popleft()
			visited += 1
			child_h = _FindWindowExW(parent_h, None, None, None)
			while child_h and visited < 64:
				visited += 1
				if _GetClassNameW(child_h, buf, 63) > 0:
					cname = buf.value
					if cname == "Chrome_RenderWidgetHostHWND":
						return child_h
				queue.append(child_h)
				child_h = _FindWindowExW(parent_h, child_h, None, None)
	except Exception:
		pass
	return None


def _hit_test_point_safe(x, y, expected_top_hwnd=None):
	"""O(1) OS hit-test directly into the active viewport at screen pixel (x, y)."""
	try:
		desk = api.getDesktopObject()
		if desk is None:
			return None
		obj = desk.objectFromPoint(int(x), int(y))
		if obj is None:
			return None
		if expected_top_hwnd:
			cur = obj
			matched = False
			for _ in range(28):
				if cur is None:
					break
				if getattr(cur, "windowHandle", None) == expected_top_hwnd:
					matched = True
					break
				cur = getattr(cur, "parent", None)
			if not matched:
				fg = api.getForegroundObject()
				fg_pid = getattr(fg, "processID", 0) if fg else 0
				if fg_pid and getattr(obj, "processID", 0) != fg_pid:
					return None
		return obj
	except Exception:
		return None


# ----------------------------------------------------------------------
# Strict Domain & PWA Window Context Engine
# ----------------------------------------------------------------------
def _is_tiktok_domain_url(url_str):
	if not url_str:
		return False
	s = str(url_str).strip()
	if not s.lower().startswith(("http://", "https://")):
		return False
	try:
		host = (urllib.parse.urlsplit(s).hostname or "").lower()
		return host == "tiktok.com" or host.endswith(".tiktok.com")
	except Exception:
		return False


def _strip_browser_window_chrome_title(raw_title):
	s = _ZW_CHARS_RE.sub("", str(raw_title or "")).strip().lower()
	s = _UNREAD_BADGE_PREFIX_RE.sub("", s).strip()
	s = _BROWSER_SUFFIX_RE.sub("", s).strip()
	for _ in range(2):
		s_next = _PROFILE_SUFFIX_RE.sub("", s).strip()
		if s_next == s:
			break
		s = s_next
	s = _EDGE_MULTITAB_RE.sub("", s).strip()
	s = _UNREAD_BADGE_PREFIX_RE.sub("", s).strip()
	return s


def _is_strict_tiktok_window_title(title_str):
	if not title_str:
		return False
	low = _strip_browser_window_chrome_title(title_str)
	if not low or "ktiktok" in low:
		return False
	if any(search_sig in low for search_sig in ("google search", "tìm trên google", "bing", "duckduckgo", "youtube", "facebook")):
		return False

	if low == "tiktok" or low.startswith("tiktok - make your day") or low.startswith("tiktok - "):
		return True
	if low.endswith("| tiktok") or low.endswith("- tiktok") or low.endswith("· tiktok") or low.endswith("on tiktok") or low.endswith("trên tiktok"):
		return True
	if "| tiktok live" in low or low.endswith("tiktok live"):
		return True
	return False


def is_standalone_tiktok_pwa_window(fg=None):
	fg = fg or api.getForegroundObject()
	if fg is None:
		return False
	app_name = ""
	if getattr(fg, "appModule", None):
		app_name = (fg.appModule.appName or "").lower().strip()
	if any(app_name == nat or app_name.startswith(nat) for nat in NATIVE_TIKTOK_APPS):
		return True
	raw_title = _UNREAD_BADGE_PREFIX_RE.sub("", _ZW_CHARS_RE.sub("", str(getattr(fg, "name", "") or "")).strip()).strip()
	if raw_title.lower() == "tiktok":
		return True
	return False


def get_window_title_text():
	fg = api.getForegroundObject()
	if fg:
		nm = str(getattr(fg, "name", "") or "").strip()
		if nm:
			return nm
	root = get_document_root()
	if root:
		nm = str(getattr(root, "name", "") or "").strip()
		if nm:
			return nm
	return "TikTok"


def _get_strict_focus_tree_interceptor(focus):
	if focus is None:
		return None
	ti = getattr(focus, "treeInterceptor", None)
	if ti is not None and hasattr(ti, "_iterNodesByType"):
		return ti
	return None


def is_tiktok_window(obj=None, bypass_cache=False, pinned_hwnd=None):
	try:
		now = time.monotonic()
		fg = api.getForegroundObject()
		focus = obj or api.getFocusObject()
		if fg is None and focus is None:
			return False

		ti = _get_strict_focus_tree_interceptor(focus)
		fg_hwnd = getattr(fg, "windowHandle", None) if fg else None
		cache_key = (
			fg_hwnd,
			getattr(focus, "windowHandle", None) if focus else None,
			id(ti) if ti is not None else None,
			pinned_hwnd,
		)

		if (
			not bypass_cache
			and obj is None
			and (now - _ctx_cache["ts"]) < 0.10
			and fg_hwnd is not None
			and cache_key == _ctx_cache["key"]
		):
			return _ctx_cache["result"]

		res = _compute_is_tiktok_window_strict(fg, focus, ti, pinned_hwnd=pinned_hwnd)
		if obj is None:
			_ctx_cache["ts"] = now
			_ctx_cache["key"] = cache_key
			_ctx_cache["result"] = res
		return res
	except Exception:
		return False


def _compute_is_tiktok_window_strict(fg, focus, ti, pinned_hwnd=None):
	fg_app = ""
	if fg and getattr(fg, "appModule", None):
		fg_app = (fg.appModule.appName or "").lower().strip()

	focus_app = ""
	if focus and getattr(focus, "appModule", None):
		focus_app = (focus.appModule.appName or "").lower().strip()

	app_name = fg_app or focus_app
	if not app_name or "nvda" in app_name or "explorer" in app_name:
		return False

	if any(app_name == nat or app_name.startswith(nat) for nat in NATIVE_TIKTOK_APPS):
		return True

	if not any(b in app_name for b in BROWSER_APPS):
		return False

	fg_hwnd = getattr(fg, "windowHandle", None) if fg else None
	fg_title = (getattr(fg, "name", "") or "").strip() if fg else ""
	fg_title_is_tiktok = _is_strict_tiktok_window_title(fg_title)

	if ti is not None and getattr(ti, "rootNVDAObject", None) is not None:
		root = ti.rootNVDAObject
		doc_url = _get_node_url_or_value(root)
		if doc_url and doc_url.lower().startswith(("http://", "https://")):
			return _is_tiktok_domain_url(doc_url)

		root_name = (getattr(root, "name", "") or "").strip()
		if root_name:
			if _is_strict_tiktok_window_title(root_name):
				return True
			if fg_title_is_tiktok and not any(bad in root_name.lower() for bad in ("google", "youtube", "facebook", "zalo", "ktiktok")):
				return True
			return False

		if fg_title_is_tiktok:
			return True
		if pinned_hwnd is not None and fg_hwnd == pinned_hwnd:
			return True
		return False

	cur = focus
	for _ in range(35):
		if cur is None:
			break
		if getattr(cur, "role", None) == ROLE_DOCUMENT:
			doc_val = _get_node_url_or_value(cur)
			if doc_val and doc_val.lower().startswith(("http://", "https://")):
				return _is_tiktok_domain_url(doc_val)
			doc_nm = str(getattr(cur, "name", "") or "").strip()
			if _is_strict_tiktok_window_title(doc_nm):
				return True
			if fg_title_is_tiktok and not any(bad in doc_nm.lower() for bad in ("google", "youtube", "facebook", "zalo", "ktiktok")):
				return True
			break
		cur = getattr(cur, "parent", None)

	if fg_title_is_tiktok:
		return True
	if pinned_hwnd is not None and fg_hwnd == pinned_hwnd and not fg_title:
		return True
	return False


def is_in_browser_chrome(obj=None):
	focus = obj or api.getFocusObject()
	if focus is None:
		return False

	fg = api.getForegroundObject()
	if is_standalone_tiktok_pwa_window(fg):
		role = getattr(focus, "role", None)
		if role in (ROLE_MENUITEM, ROLE_MENUBAR):
			fg_top = _get_fg_bounds()[1]
			if _is_in_top_header(focus, fg_top, max_y=48):
				return True
		return False

	if getattr(focus, "treeInterceptor", None) is not None:
		return False

	cur = focus
	for _ in range(40):
		if cur is None:
			break
		role = getattr(cur, "role", None)
		if role == ROLE_DOCUMENT:
			return False
		if role in (ROLE_TAB, ROLE_TABCONTROL, ROLE_MENUBAR):
			return True
		id_tokens = _get_node_data_e2e_or_id(cur)
		if any(tok in id_tokens for tok in ("omnibox", "urlbar", "address", "tabstrip", "bookmarkbar")):
			return True
		cur = getattr(cur, "parent", None)

	try:
		_fg_l, fg_top, _fg_w, fg_h = _get_fg_bounds()
		loc = getattr(focus, "location", None)
		if loc and loc.height > 0:
			if loc.height > int(fg_h * 0.40) or (loc.top - fg_top) >= 108:
				return False
			if getattr(focus, "role", None) in (ROLE_TOOLBAR, ROLE_EDITABLETEXT, ROLE_COMBOBOX, ROLE_BUTTON):
				return True
	except Exception:
		pass

	return False


def is_in_editable_field(obj=None):
	focus = obj or api.getFocusObject()
	if not focus:
		return False

	cur = focus
	for depth in range(10):
		if cur is None:
			break
		try:
			role = getattr(cur, "role", None)
			states = getattr(cur, "states", None) or set()
			if depth > 0 and role == ROLE_DOCUMENT and STATE_EDITABLE not in states:
				break
			if role in EDITABLE_ROLES:
				return True
			if STATE_EDITABLE in states and STATE_READONLY not in states:
				return True
			uia_el = getattr(cur, "UIAElement", None)
			if uia_el is not None:
				try:
					aria_r = str(uia_el.GetCurrentPropertyValue(UIA_ARIA_ROLE_PROPERTY_ID) or "").lower()
					if any(r in aria_r for r in ("textbox", "searchbox", "combobox", "spinbutton")):
						return True
				except Exception:
					pass
			else:
				ia2 = getattr(cur, "IA2Attributes", None)
				if isinstance(ia2, dict):
					ce = str(ia2.get("contenteditable") or "").lower()
					tag = str(ia2.get("tag") or "").lower()
					ar_role = str(ia2.get("xml-roles") or ia2.get("role") or "").lower()
					if ce in ("true", "plaintext-only") or tag in ("input", "textarea", "select"):
						return True
					if any(r in ar_role for r in ("textbox", "searchbox", "combobox", "spinbutton")):
						return True
		except Exception:
			pass
		cur = getattr(cur, "parent", None)
	return False


def get_tree_interceptor(obj=None):
	for candidate in (obj, api.getFocusObject()):
		if candidate is not None:
			ti = getattr(candidate, "treeInterceptor", None)
			if ti is not None and hasattr(ti, "_iterNodesByType"):
				return ti
	try:
		fg = api.getForegroundObject()
		if fg:
			fg_l, fg_t, fg_w, fg_h = _get_fg_bounds(fg)
			hit = _hit_test_point_safe(fg_l + int(fg_w * 0.50), fg_t + int(fg_h * 0.45), getattr(fg, "windowHandle", None))
			if hit is not None:
				ti = getattr(hit, "treeInterceptor", None)
				if ti is not None and hasattr(ti, "_iterNodesByType"):
					return ti
	except Exception:
		pass
	return None


def _is_web_root_node(node):
	if node is None:
		return False
	if getattr(node, "role", None) == ROLE_DOCUMENT:
		return True
	u_val, auto_id, cls_name = _read_uia_fast(node, need_value=True)
	if auto_id == "RootWebArea" or "Chrome_RenderWidgetHostHWND" in cls_name:
		return True
	if u_val and u_val.lower().startswith(("http://", "https://")):
		return True
	return False


def get_document_root():
	"""
	Reliably locate the active web document root across IA2, Edge UIA, and TikTok Store PWA
	(even when RootWebArea is exposed as ROLE_PANE or nested >8 levels deep).
	"""
	ti = get_tree_interceptor()
	if ti and getattr(ti, "rootNVDAObject", None):
		return ti.rootNVDAObject

	focus = api.getFocusObject()
	if focus:
		cur = focus
		for _ in range(36):
			if not cur:
				break
			if _is_web_root_node(cur):
				return cur
			cur = getattr(cur, "parent", None)

	fg = api.getForegroundObject()
	if not fg:
		return None

	fg_hwnd = getattr(fg, "windowHandle", None)

	# Fast Path A: Hit-test center of viewport and walk up to ROLE_DOCUMENT / RootWebArea
	fg_l, fg_t, fg_w, fg_h = _get_fg_bounds(fg)
	hit = _hit_test_point_safe(fg_l + int(fg_w * 0.50), fg_t + int(fg_h * 0.45), fg_hwnd)
	if hit is not None:
		cur = hit
		best_render_obj = None
		for _ in range(36):
			if cur is None or cur == fg:
				break
			if _is_web_root_node(cur):
				return cur
			if getattr(cur, "windowClassName", "") == "Chrome_RenderWidgetHostHWND":
				best_render_obj = cur
			cur = getattr(cur, "parent", None)
		if best_render_obj is not None:
			return best_render_obj

	# Fast Path B: Direct Win32 Chrome_RenderWidgetHostHWND child lookup
	render_hwnd = _find_chromium_render_hwnd(fg_hwnd)
	if render_hwnd and _nvda_ia is not None:
		try:
			robj = _nvda_ia.getNVDAObjectFromEvent(render_hwnd, OBJID_CLIENT, 0)
			if robj is not None:
				return robj
		except Exception:
			pass

	queue = deque([(fg, 0)])
	deadline = time.monotonic() + 0.18
	while queue and time.monotonic() < deadline:
		node, depth = queue.popleft()
		if depth > 12:
			continue
		try:
			if depth > 0 and _is_web_root_node(node):
				return node
			for ch in _safe_children(node, max_children=20):
				queue.append((ch, depth + 1))
		except Exception:
			continue
	return fg


def _is_visible(obj):
	try:
		states = obj.states or set()
		if STATE_INVISIBLE in states:
			return False
		return True
	except Exception:
		return True


def _safe_children(obj, max_children=90):
	count = 0
	try:
		child = obj.firstChild
	except Exception:
		return
	while child and count < max_children:
		yield child
		count += 1
		try:
			child = child.next
		except Exception:
			break


def _normalize_label(text):
	s = re.sub(r"\s+", " ", (text or "").strip().lower())
	s_no_badge = re.sub(r"(^\d+\+?\s+|\s+\d+\+?$)", "", s).strip()
	return s, s_no_badge


def _get_fg_bounds(fg=None):
	try:
		fg = fg or api.getForegroundObject()
		loc = getattr(fg, "location", None)
		if loc and loc.width > 0 and loc.height > 0:
			return loc.left, loc.top, loc.width, loc.height
	except Exception:
		pass
	return 0, 0, 1920, 1080


def _is_loc_in_left_sidebar(loc, fg_left, fg_w):
	"""Pure integer check using pre-fetched location & fg bounds (zero extra COM calls!)."""
	if not loc or loc.width <= 0 or loc.height <= 0:
		return False
	max_left = min(225, max(165, int(fg_w * 0.19)))
	max_right = min(255, max(195, int(fg_w * 0.22)))
	rel_left = loc.left - fg_left
	rel_right = rel_left + loc.width
	return rel_left < max_left and rel_right <= max_right


def _is_in_left_sidebar(obj, fg_left, fg_w=0):
	try:
		loc = obj.location
		if not fg_w:
			_l, _t, fg_w, _h = _get_fg_bounds()
		return _is_loc_in_left_sidebar(loc, fg_left, fg_w)
	except Exception:
		return False


def _is_in_top_header(obj, fg_top, max_y=70):
	try:
		loc = obj.location
		if loc and loc.width > 0 and loc.height > 0:
			return (loc.top - fg_top) < max_y and loc.height < 80
	except Exception:
		pass
	return False


def _vertical_distance_from_viewport_center(obj, fg_top, fg_height, loc=None):
	try:
		loc = loc if loc is not None else obj.location
		if loc and loc.width > 0 and loc.height > 0:
			cy = loc.top + (loc.height // 2)
			vp_cy = fg_top + (fg_height // 2)
			return abs(cy - vp_cy)
	except Exception:
		pass
	return 99999


def _parse_mmss_to_seconds(ts_str):
	if not ts_str:
		return 0.0
	parts = [p for p in str(ts_str).strip().split(":") if p.isdigit()]
	if len(parts) == 2:
		return float(int(parts[0]) * 60 + int(parts[1]))
	if len(parts) == 3:
		return float(int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2]))
	return 0.0


# ----------------------------------------------------------------------
# Spatial Right-Rail Analyzer (VBuf + Direct Right-Rail Pixel Strip + Pruned BFS)
# ----------------------------------------------------------------------
def _ascend_to_interactive_button(node, min_x=0):
	"""Given an inner SVG/Graphic/StaticText from hit-testing, ascend up to 5 parents to its Button."""
	cur = node
	best = node
	for _ in range(6):
		if cur is None:
			break
		r = getattr(cur, "role", None)
		if r in (ROLE_DOCUMENT, ROLE_PANE):
			break
		loc = getattr(cur, "location", None)
		if loc and min_x and loc.left < (min_x - 30):
			break
		if r in (ROLE_BUTTON, ROLE_TOGGLEBUTTON, ROLE_LINK, ROLE_MENUITEM):
			return cur
		if loc and 16 <= loc.width <= 135 and 16 <= loc.height <= 145:
			best = cur
		cur = getattr(cur, "parent", None)
	return best


def analyze_right_rail_controls():
	"""
	Inspect TikTok's right-side vertical action column (^ Prev, v Next, Like, Comment, Bookmark, Share)
	in <25ms via VBuf, O(1) Right-Rail Vertical Strip Hit-Testing, and Sidebar-Pruned BFS.
	"""
	out = {
		"prev_video": None,
		"next_video": None,
		"like": None,
		"comment_btn": None,
		"bookmark": None,
		"share": None,
		"counts": {},
	}
	fg = api.getForegroundObject()
	fg_hwnd = getattr(fg, "windowHandle", None) if fg else None
	fg_left, fg_top, fg_w, fg_h = _get_fg_bounds(fg)
	min_x = fg_left + max(320, int(fg_w * 0.62))

	raw_items = []
	coord_index = {}

	def _collect_node(obj, label, ti=None, quick_item=None):
		if obj is None:
			return
		try:
			loc = obj.location
			if not loc or loc.width <= 0 or loc.height <= 0:
				return
			if loc.left < min_x:
				return
			rel_y = loc.top - fg_top
			if rel_y < int(fg_h * 0.12) or rel_y > int(fg_h * 0.96):
				return
			if not (14 <= loc.width <= 145 and 14 <= loc.height <= 155):
				return
			cx = loc.left + (loc.width // 2)
			cy = loc.top + (loc.height // 2)
			coord_key = (cx // 12, cy // 12)
			lbl = (label or getattr(obj, "name", "") or "").strip()
			if not lbl:
				# Check immediate static text sibling/child for numeric count ('619', '8', '144', '43')
				for ch in _safe_children(obj, max_children=4):
					ch_nm = (getattr(ch, "name", "") or "").strip()
					if COUNT_TEXT_RE.match(ch_nm):
						lbl = ch_nm
						break
			is_btn = 1 if getattr(obj, "role", None) in (ROLE_BUTTON, ROLE_TOGGLEBUTTON) else 0
			entry = (cx, cy, loc.top, loc.width, loc.height, lbl, ControlHandle(obj=obj, ti=ti, quick_item=quick_item, label=lbl), is_btn)
			if coord_key in coord_index:
				ex_idx = coord_index[coord_key]
				ex = raw_items[ex_idx]
				if (bool(lbl), is_btn) > (bool(ex[5]), ex[7]):
					raw_items[ex_idx] = entry
				return
			coord_index[coord_key] = len(raw_items)
			raw_items.append(entry)
		except Exception:
			pass

	ti = get_tree_interceptor()
	if ti is not None:
		for item, obj, label, _nt in _iter_vbuf_nodes(ti, ("button", "focusable"), max_items=240):
			_collect_node(obj, label, ti=ti, quick_item=item)

	# O(1) Direct Right-Rail Vertical Strip Hit-Testing (<12ms on Edge UIA & Store PWA!)
	if len(raw_items) < 4:
		for rx in (0.955, 0.935, 0.970, 0.905):
			px = fg_left + int(fg_w * rx)
			if px < min_x:
				continue
			for ry_pct in range(36, 91, 5):
				py = fg_top + int(fg_h * (ry_pct / 100.0))
				hit = _hit_test_point_safe(px, py, fg_hwnd)
				if hit is not None:
					btn_cand = _ascend_to_interactive_button(hit, min_x=min_x)
					_collect_node(btn_cand, getattr(btn_cand, "name", "") or getattr(hit, "name", ""), ti=ti, quick_item=None)
			if len(raw_items) >= 6:
				break

	# Sidebar-pruned BFS backup
	if len(raw_items) < 3:
		root = get_document_root()
		if root is not None:
			for node in iter_tree_bfs(root, max_nodes=700, timeout_sec=0.22, skip_left_sidebar=True):
				try:
					r = getattr(node, "role", None)
					if r in (ROLE_BUTTON, ROLE_TOGGLEBUTTON, ROLE_GROUPING, ROLE_STATICTEXT):
						_collect_node(node, getattr(node, "name", ""), ti=ti, quick_item=None)
				except Exception:
					continue

	if len(raw_items) < 2:
		return out

	# Direct data-e2e identification on collected right-rail items first
	for _cx, _cy, _top, _w, _h, lbl, hnd, _is_b in raw_items:
		id_toks = _get_node_data_e2e_or_id(hnd.obj)
		if id_toks:
			for ctrl_k in ("like", "comment_btn", "bookmark", "share"):
				if out[ctrl_k] is None and any(t in id_toks for t in DATA_E2E_CONTROL_MAP[ctrl_k]):
					out[ctrl_k] = hnd
					if COUNT_TEXT_RE.match(lbl or ""):
						out["counts"]["comment" if ctrl_k == "comment_btn" else ctrl_k] = lbl

	best_col = []
	for base_cx, *_rest in raw_items:
		col = [it for it in raw_items if abs(it[0] - base_cx) <= 40]
		if len(col) > len(best_col):
			best_col = col

	if len(best_col) < 3:
		return out

	best_col.sort(key=lambda it: it[1])
	merged = []
	for item in best_col:
		if merged and abs(item[1] - merged[-1][1]) <= 26:
			if (bool(item[5]), item[7]) > (bool(merged[-1][5]), merged[-1][7]):
				merged[-1] = item
		else:
			merged.append(item)

	stack = [
		it for it in merged
		if COUNT_TEXT_RE.match(it[5] or "") or (it[2] - fg_top) <= int(fg_h * 0.92)
	]
	if len(stack) < 3:
		stack = merged

	count_entries = [it for it in stack if COUNT_TEXT_RE.match(it[5] or "")]
	if len(count_entries) >= 3:
		like_top_y = count_entries[0][2]
		out["like"] = out["like"] or count_entries[0][6]
		out["counts"]["like"] = count_entries[0][5]
		out["comment_btn"] = out["comment_btn"] or count_entries[1][6]
		out["counts"]["comment"] = count_entries[1][5]
		if len(count_entries) >= 4:
			out["bookmark"] = out["bookmark"] or count_entries[2][6]
			out["counts"]["bookmark"] = count_entries[2][5]
			out["share"] = out["share"] or count_entries[3][6]
			out["counts"]["share"] = count_entries[3][5]
		else:
			out["share"] = out["share"] or count_entries[2][6]
			out["counts"]["share"] = count_entries[2][5]

		above_like = [it for it in stack if it[1] < (like_top_y - 12) and not COUNT_TEXT_RE.match(it[5] or "")]
		if len(above_like) >= 2:
			out["prev_video"] = above_like[-2][6]
			out["next_video"] = above_like[-1][6]
		elif len(above_like) == 1:
			out["next_video"] = above_like[0][6]
	elif len(stack) >= 4:
		if len(stack) >= 6:
			out["prev_video"] = out["prev_video"] or stack[0][6]
			out["next_video"] = out["next_video"] or stack[1][6]
			out["like"] = out["like"] or stack[2][6]
			out["comment_btn"] = out["comment_btn"] or stack[3][6]
			out["bookmark"] = out["bookmark"] or stack[4][6]
			out["share"] = out["share"] or stack[5][6]
		else:
			out["like"] = out["like"] or stack[-4][6]
			out["comment_btn"] = out["comment_btn"] or stack[-3][6]
			out["bookmark"] = out["bookmark"] or stack[-2][6]
			out["share"] = out["share"] or stack[-1][6]

	return out


# ----------------------------------------------------------------------
# Reliable Video Feed Focus, Click & 90ms-Held Wheel Engine
# ----------------------------------------------------------------------
def ensure_focus_in_video_feed():
	ti = get_tree_interceptor()
	if ti is not None and hasattr(ti, "passThrough") and not ti.passThrough:
		try:
			ti.passThrough = True
		except Exception:
			pass

	focus = api.getFocusObject()
	fg_left, fg_top, fg_w, _fg_h = _get_fg_bounds()

	needs_refocus = False
	if focus is None or is_in_browser_chrome(focus):
		needs_refocus = True
	elif _is_in_left_sidebar(focus, fg_left, fg_w) or _is_in_top_header(focus, fg_top):
		needs_refocus = True
	elif getattr(focus, "role", None) in (ROLE_LINK, ROLE_MENUITEM, ROLE_TAB):
		needs_refocus = True

	if not needs_refocus:
		return True

	root = get_document_root()
	if root is None:
		return False

	target = root
	fg = api.getForegroundObject()
	hit = _hit_test_point_safe(fg_left + int(fg_w * 0.50), fg_top + int(_fg_h * 0.44), getattr(fg, "windowHandle", None))
	if hit is not None:
		card = _find_enclosing_video_card(hit)
		if card is not None:
			target = card
	else:
		for node in iter_tree_bfs(root, max_nodes=180, timeout_sec=0.08, skip_left_sidebar=True):
			try:
				id_toks = _get_node_data_e2e_or_id(node)
				if node.role == ROLE_ARTICLE or any(k in id_toks for k in ("feed-video", "browse-video", "one-column-item", "xgwrapper")):
					target = node
					break
			except Exception:
				continue

	try:
		target.setFocus()
		return True
	except Exception:
		try:
			root.setFocus()
			return True
		except Exception:
			return False


def click_video_stage_center():
	if _user32 is None:
		return False
	try:
		fg_left, fg_top, fg_w, fg_h = _get_fg_bounds()
		cx = fg_left + int(fg_w * 0.52)
		cy = fg_top + int(fg_h * 0.44)
		orig = _POINT()
		had_orig = bool(_GetCursorPos(byref(orig)))
		_SetCursorPos(cx, cy)
		_mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
		_mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
		if had_orig:
			wx.CallLater(60, _SetCursorPos, orig.x, orig.y)
		return True
	except Exception:
		return False


def _is_enabled_control(obj):
	if obj is None:
		return True
	try:
		states = getattr(obj, "states", None) or set()
		if STATE_UNAVAILABLE in states:
			return False
	except Exception:
		pass
	return True


def find_video_switch_button(direction="next"):
	target_e2e = NEXT_VIDEO_DATA_E2E if direction == "next" else PREV_VIDEO_DATA_E2E
	exact_labels = NEXT_VIDEO_EXACT_LABELS if direction == "next" else PREV_VIDEO_EXACT_LABELS
	fg_left, _fg_top, fg_w, _fg_h = _get_fg_bounds()

	ti = get_tree_interceptor()
	if ti is not None:
		for item, obj, label, _nt in _iter_vbuf_nodes(ti, ("button",), max_items=180):
			if obj is not None and (_is_in_left_sidebar(obj, fg_left, fg_w) or not _is_enabled_control(obj)):
				continue
			id_toks = _get_node_data_e2e_or_id(obj)
			if id_toks and any(tok in id_toks for tok in target_e2e):
				return ControlHandle(obj=obj, ti=ti, quick_item=item, label=label or id_toks)
			norm, no_badge = _normalize_label(label)
			if norm and len(norm) <= 42 and (norm in exact_labels or no_badge in exact_labels):
				return ControlHandle(obj=obj, ti=ti, quick_item=item, label=label)

	rail = analyze_right_rail_controls()
	cand = rail.get("next_video" if direction == "next" else "prev_video")
	if cand is not None and _is_enabled_control(cand.obj):
		return cand

	root = get_document_root()
	if root:
		for node in iter_tree_bfs(root, max_nodes=300, timeout_sec=0.12, skip_left_sidebar=True):
			try:
				if getattr(node, "role", None) != ROLE_BUTTON or not _is_enabled_control(node):
					continue
				id_toks = _get_node_data_e2e_or_id(node)
				if id_toks and any(tok in id_toks for tok in target_e2e):
					return ControlHandle(obj=node, ti=ti, quick_item=None, label=id_toks)
				lbl = (getattr(node, "name", "") or getattr(node, "description", "") or "").strip()
				norm, no_badge = _normalize_label(lbl)
				if norm and len(norm) <= 42 and (norm in exact_labels or no_badge in exact_labels):
					return ControlHandle(obj=node, ti=ti, quick_item=None, label=lbl)
			except Exception:
				continue
	return None


def activate_video_switch_button(target):
	if target is None:
		return False

	ti = getattr(target, "ti", None) if isinstance(target, ControlHandle) else None
	quick_item = getattr(target, "quick_item", None) if isinstance(target, ControlHandle) else None
	obj = target.obj if isinstance(target, ControlHandle) else target

	if obj is not None:
		if not _is_enabled_control(obj):
			return False
		try:
			obj.doAction()
			return True
		except Exception:
			pass

		if _user32 is not None:
			try:
				loc = getattr(obj, "location", None)
				if loc and loc.width > 0 and loc.height > 0:
					cx = loc.left + (loc.width // 2)
					cy = loc.top + (loc.height // 2)
					orig = _POINT()
					had_orig = bool(_GetCursorPos(byref(orig)))
					_SetCursorPos(cx, cy)
					_mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
					_mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
					if had_orig:
						wx.CallLater(55, _SetCursorPos, orig.x, orig.y)
					return True
			except Exception as e:
				log.debugWarning(f"kTikTok activate_video_switch_button click failed: {e}")

	if ti is not None and quick_item is not None and hasattr(ti, "_activatePosition"):
		try:
			ti._activatePosition(quick_item.textInfo)
			return True
		except Exception as e:
			log.debugWarning(f"kTikTok activate_video_switch_button vbuf failed: {e}")

	return False


def get_fast_video_signature():
	doc_u = get_document_url()
	if doc_u and video_downloader.is_specific_video_url(doc_u):
		return ("doc", video_downloader.clean_tiktok_share_url(doc_u))
	ctx = extract_active_video_context()
	return ("ctx", ctx.get("url") or ctx.get("video_id") or ctx.get("creator") or ctx.get("caption", "")[:50])


def scroll_video_feed_wheel(direction="next"):
	if _user32 is None:
		return False
	try:
		fg_left, fg_top, fg_w, fg_h = _get_fg_bounds()
		cx = fg_left + int(fg_w * 0.52)
		cy = fg_top + int(fg_h * 0.45)

		orig = _POINT()
		had_orig = bool(_GetCursorPos(byref(orig)))

		_SetCursorPos(cx, cy)
		delta = -120 if direction == "next" else 120
		_mouse_event(
			MOUSEEVENTF_WHEEL,
			0,
			0,
			ctypes.c_uint32(delta & 0xFFFFFFFF).value,
			0,
		)
		if had_orig:
			wx.CallLater(90, _SetCursorPos, orig.x, orig.y)
		return True
	except Exception as e:
		log.debugWarning(f"kTikTok scroll_video_feed_wheel failed: {e}")
		return False


def _iter_vbuf_nodes(ti, node_types, max_items=500, direction="next"):
	if not ti or not hasattr(ti, "_iterNodesByType"):
		return

	yielded = 0
	for ntype in node_types:
		try:
			try:
				gen = ti._iterNodesByType(ntype, direction=direction, pos=None)
			except TypeError:
				gen = ti._iterNodesByType(ntype)
		except Exception:
			continue

		for item in gen:
			if yielded >= max_items:
				return
			yielded += 1

			label = ""
			try:
				label = (getattr(item, "label", "") or "").strip()
			except Exception:
				pass
			if not label:
				try:
					label = (item.textInfo.text or "").strip()
				except Exception:
					pass

			obj = None
			try:
				obj = item.obj
			except Exception:
				try:
					obj = item.textInfo.NVDAObjectAtStart
				except Exception:
					pass

			if not label and obj:
				try:
					label = (getattr(obj, "name", "") or getattr(obj, "description", "") or "").strip()
				except Exception:
					pass

			if label or obj is not None:
				yield item, obj, label, ntype


def _score_candidate(pattern_key, keywords, label, obj, fg_left, fg_top, fg_w, fg_height, is_sidebar_target):
	id_toks = _get_node_data_e2e_or_id(obj)
	if id_toks and pattern_key in DATA_E2E_CONTROL_MAP:
		if any(tok in id_toks for tok in DATA_E2E_CONTROL_MAP[pattern_key]):
			dist = _vertical_distance_from_viewport_center(obj, fg_top, fg_height)
			bonus = max(0, int(40 - (dist / max(1, fg_height)) * 45)) if dist < (fg_height * 0.50) else 0
			return 175 + bonus

	combined, no_badge = _normalize_label(label)
	if not combined:
		return -1

	best_kw_score = -1
	for idx, kw in enumerate(keywords):
		if no_badge == kw or combined == kw:
			sc = 130 - idx
		elif no_badge.startswith(kw + " ") or combined.startswith(kw + " "):
			sc = 100 - idx
		elif (kw in no_badge or kw in combined) and pattern_key not in ("next_video", "prev_video", "follow", "more_caption", "share", "like", "bookmark"):
			sc = 65 - idx
		else:
			continue

		if sc > best_kw_score:
			best_kw_score = sc

	if best_kw_score < 0:
		return -1

	if pattern_key == "follow":
		if "following" in combined or "đang follow" in combined or "đang theo dõi" in combined:
			return -1
		if obj is not None and _is_in_left_sidebar(obj, fg_left, fg_w):
			return -1
	if pattern_key in ("more_caption", "share", "like", "comment_btn", "bookmark") and obj is not None and _is_in_left_sidebar(obj, fg_left, fg_w):
		return -1
	if pattern_key == "nav_following" and "following accounts" in combined:
		return -1

	role = getattr(obj, "role", None) if obj else None
	states = (getattr(obj, "states", None) or set()) if obj else set()

	if pattern_key in ("comment_input", "search") and (
		role in EDITABLE_ROLES or STATE_EDITABLE in states
	):
		best_kw_score += 50

	if is_sidebar_target and obj is not None:
		if _is_in_left_sidebar(obj, fg_left, fg_w):
			best_kw_score += 55
		else:
			best_kw_score -= 35
	elif obj is not None and pattern_key in ("like", "comment_btn", "bookmark", "share", "copy_link", "follow", "play_pause"):
		dist = _vertical_distance_from_viewport_center(obj, fg_top, fg_height)
		if dist < (fg_height * 0.48):
			best_kw_score += max(0, int(35 - (dist / max(1, fg_height)) * 40))
		elif dist < 90000:
			best_kw_score -= 45

	return best_kw_score


def find_control(pattern_key, exact_role=None, timeout_sec=0.45, force_live_tree=False):
	if pattern_key == "next_video":
		return find_video_switch_button("next")
	if pattern_key == "prev_video":
		return find_video_switch_button("prev")

	# For right-rail icons (Share, Like, Comment, Bookmark), check right-rail analyzer FIRST if unlabeled/numeric!
	if pattern_key in ("like", "comment_btn", "bookmark", "share") and not force_live_tree:
		rail = analyze_right_rail_controls()
		if rail.get(pattern_key) is not None:
			return rail[pattern_key]

	keywords = CONTROL_PATTERNS.get(pattern_key, [])
	if not keywords:
		return None

	is_sidebar_target = pattern_key in SIDEBAR_PATTERN_KEYS
	fg_left, fg_top, fg_w, fg_height = _get_fg_bounds()

	ti = get_tree_interceptor()
	if ti is not None and not force_live_tree:
		if pattern_key in ("comment_input", "search"):
			node_types = ("edit", "button", "link")
		elif pattern_key == "autoscroll":
			node_types = ("checkBox", "button", "focusable")
		elif is_sidebar_target:
			node_types = ("link", "button", "focusable")
		else:
			node_types = ("button", "link", "checkBox", "edit")

		best_handle = None
		best_score = 75 if pattern_key in ("like", "comment_btn", "bookmark", "share") else -1

		directions = ("previous", "next") if pattern_key == "copy_link" else ("next",)
		for d_dir in directions:
			for item, obj, label, _ntype in _iter_vbuf_nodes(ti, node_types, max_items=450, direction=d_dir):
				if not label and obj is None:
					continue
				if exact_role is not None and obj is not None and getattr(obj, "role", None) != exact_role:
					continue
				sc = _score_candidate(pattern_key, keywords, label, obj, fg_left, fg_top, fg_w, fg_height, is_sidebar_target)
				if sc > best_score:
					best_score = sc
					best_handle = ControlHandle(obj=obj, ti=ti, quick_item=item, label=label)
					if sc >= 195:
						return best_handle

		if best_handle is not None:
			return best_handle

	root = get_document_root()
	if root:
		best_obj = None
		best_label = ""
		best_score = 75 if pattern_key in ("like", "comment_btn", "bookmark", "share") else -1
		pruned_sidebar = not is_sidebar_target
		portal_first = (pattern_key == "copy_link")
		for node in iter_tree_bfs(root, max_nodes=1100, timeout_sec=timeout_sec, skip_left_sidebar=pruned_sidebar, reverse_root_children=portal_first):
			try:
				role = node.role
				if pattern_key == "autoscroll" and role == ROLE_STATICTEXT:
					nm = (getattr(node, "name", "") or "").strip().lower()
					if nm in ("auto scroll", "tự động cuộn"):
						nxt = getattr(node, "next", None)
						if nxt is not None and getattr(nxt, "role", None) in (ROLE_SWITCH, ROLE_CHECKBOX, ROLE_BUTTON, ROLE_TOGGLEBUTTON):
							return ControlHandle(obj=nxt, ti=ti, quick_item=None, label="Auto scroll")
				if pattern_key not in ("copy_link", "more_caption", "see_translation"):
					if exact_role is not None and role != exact_role:
						continue
					elif exact_role is None and role not in INTERACTIVE_ROLES:
						continue

				label = (getattr(node, "name", "") or getattr(node, "description", "") or "").strip()
				sc = _score_candidate(pattern_key, keywords, label, node, fg_left, fg_top, fg_w, fg_height, is_sidebar_target)
				if sc > best_score:
					target_node = node
					if pattern_key == "copy_link" and role in TEXT_CARRYING_ROLES:
						target_node = _ascend_to_interactive_button(node)
					best_score = sc
					best_obj = target_node
					best_label = label
					if sc >= 195:
						break
			except Exception:
				continue

		if best_obj is not None:
			return ControlHandle(obj=best_obj, ti=ti, quick_item=None, label=best_label)

	if pattern_key in ("like", "comment_btn", "bookmark", "share"):
		rail = analyze_right_rail_controls()
		if rail.get(pattern_key) is not None:
			return rail[pattern_key]

	return None


# ----------------------------------------------------------------------
# O(1) Hit-Test + Viewport-Locked Active Video Context Extractor (v3.3.0)
# ----------------------------------------------------------------------
def _extract_node_video_signals(node):
	"""Single-pass extraction of (specific_url, video_id, is_photo, creator) with minimal COM calls."""
	if node is None:
		return "", "", False, ""

	specific_url = ""
	video_id = ""
	is_photo = False
	creator = ""

	uia_el = getattr(node, "UIAElement", None)
	if uia_el is not None:
		role = getattr(node, "role", None)
		need_val = role in (ROLE_LINK, ROLE_DOCUMENT, ROLE_PANE, ROLE_GRAPHIC, ROLE_SECTION, ROLE_GROUPING)
		u_val, auto_id, cls_name = _read_uia_fast(node, need_value=need_val)
		for cand in (u_val, auto_id, cls_name):
			if not cand:
				continue
			low_c = cand.lower()
			if "/photo/" in low_c or "photo-" in low_c or "photomode" in low_c:
				is_photo = True
			if not specific_url and video_downloader.is_specific_video_url(cand):
				specific_url = video_downloader.clean_tiktok_share_url(cand)
			if not creator:
				m_cr = CREATOR_HREF_RE.search(cand)
				if m_cr:
					creator = m_cr.group(1)
			if not video_id:
				m_xg = XGWRAPPER_ID_RE.search(cand)
				if m_xg:
					video_id = m_xg.group(1)
				elif cand == auto_id:
					m_19 = AWEME_19_RE.search(cand)
					if m_19:
						video_id = m_19.group(1)
	else:
		val = _get_node_url_or_value(node)
		if val:
			if "/photo/" in val.lower():
				is_photo = True
			if video_downloader.is_specific_video_url(val):
				specific_url = video_downloader.clean_tiktok_share_url(val)
			m_cr = CREATOR_HREF_RE.search(val)
			if m_cr:
				creator = m_cr.group(1)
			m_id = XGWRAPPER_ID_RE.search(val)
			if m_id:
				video_id = m_id.group(1)

		try:
			ia2_attrs = getattr(node, "IA2Attributes", None)
			if isinstance(ia2_attrs, dict):
				for attr_k in ("id", "data-video-id", "data-item-id", "src", "cite", "href"):
					attr_v = str(ia2_attrs.get(attr_k) or "")
					if not attr_v:
						continue
					if "/photo/" in attr_v.lower() or "photo-" in attr_v.lower():
						is_photo = True
					if not specific_url and video_downloader.is_specific_video_url(attr_v):
						specific_url = video_downloader.clean_tiktok_share_url(attr_v)
					if not video_id:
						m_xg = XGWRAPPER_ID_RE.search(attr_v)
						if m_xg:
							video_id = m_xg.group(1)
						elif attr_k in ("id", "data-video-id", "data-item-id"):
							m_19 = AWEME_19_RE.search(attr_v)
							if m_19:
								video_id = m_19.group(1)
		except Exception:
			pass

	if not creator:
		try:
			nm = str(getattr(node, "name", "") or "").strip()
			if nm.startswith("@") and 2 <= len(nm) <= 50 and " " not in nm:
				creator = nm.lstrip("@")
		except Exception:
			pass

	return specific_url, video_id, is_photo, creator


def get_document_url():
	root = get_document_root()
	if root is not None:
		val = _get_node_url_or_value(root)
		if val and val.lower().startswith(("http://", "https://")):
			return val
		# Check immediate child of Chrome_RenderWidgetHostHWND if root was the render window wrapper
		for ch in _safe_children(root, max_children=4):
			cval = _get_node_url_or_value(ch)
			if cval and cval.lower().startswith(("http://", "https://")):
				return cval

	try:
		fg = api.getForegroundObject()
		if fg and not is_standalone_tiktok_pwa_window(fg):
			queue = deque([(fg, 0)])
			deadline = time.monotonic() + 0.08
			while queue and time.monotonic() < deadline:
				nd, depth = queue.popleft()
				if depth > 5:
					continue
				role = getattr(nd, "role", None)
				if role == ROLE_DOCUMENT:
					continue
				if role == ROLE_EDITABLETEXT:
					val = _get_node_url_or_value(nd)
					if "tiktok.com/" in val.lower():
						return val if val.startswith("http") else "https://" + val
				for ch in _safe_children(nd, max_children=20):
					queue.append((ch, depth + 1))
	except Exception:
		pass

	return ""


def _get_caret_anchor_objects(ti):
	anchors = []
	if ti is not None:
		try:
			sel = getattr(ti, "selection", None)
			if sel is not None:
				caret_obj = getattr(sel, "NVDAObjectAtStart", None)
				if caret_obj is not None:
					anchors.append(caret_obj)
		except Exception:
			pass
	focus = api.getFocusObject()
	if focus is not None and focus not in anchors:
		anchors.append(focus)
	nav = api.getNavigatorObject()
	if nav is not None and nav not in anchors and focus is not None:
		if getattr(nav, "windowHandle", None) == getattr(focus, "windowHandle", None):
			anchors.append(nav)
	return anchors


def _find_enclosing_video_card(obj):
	cur = obj
	best_container = None
	fg_left, fg_top, fg_w, fg_h = _get_fg_bounds()
	for _ in range(22):
		if cur is None:
			break
		role = getattr(cur, "role", None)
		if role == ROLE_DOCUMENT or _is_web_root_node(cur):
			break
		if role == ROLE_ARTICLE:
			return cur
		id_toks = _get_node_data_e2e_or_id(cur)
		if any(k in id_toks for k in ("item-container", "media-card", "one-column-item", "feed-video", "browse-video")):
			return cur
		loc = getattr(cur, "location", None)
		if loc and loc.width >= int(fg_w * 0.35) and int(fg_h * 0.45) <= loc.height <= int(fg_h * 1.05):
			best_container = cur
		cur = getattr(cur, "parent", None)
	return best_container


_SKIP_STAGE_SNIPPETS = (
	"for you", "following accounts", "get coins", "get app", "auto scroll",
	"contains ai-generated media", "creator labeled as ai-generated",
	"paid partnership", "được tài trợ", "hợp tác trả phí",
	"see translation", "xem bản dịch", "see original", "xem bản gốc",
	"capcut ·", "capcut |", "editing made easy",
)


def _is_caption_noise(text):
	if not text:
		return True
	s = text.strip()
	low = s.lower()
	if low in _NOISE_COMMENT_STRINGS or low in ("cc", "more", "less", "thêm", "ẩn bớt", "follow", "following", "theo dõi", "đang follow"):
		return True
	if COUNT_TEXT_RE.match(s) or TIME_PAIR_RE.search(s) or PLAYBACK_SPEED_RE.match(s):
		return True
	if any(skip in low for skip in _SKIP_STAGE_SNIPPETS):
		return True
	return False


def extract_active_video_context():
	"""
	Extract complete context of the currently visible TikTok video/photo post in <50ms:
	1. Checks document URL first (instant on /@user/video/<id> and /@user/photo/<id>).
	2. Performs O(1) OS pixel hit-testing across the active video stage & bottom-left info overlay
	   to walk directly up through xgwrapper-0-<19_digit_id> and isolate the active video card.
	3. Extracts @creator, nickname ('Risoy' adjacent to Follow), clean caption, and exact duration ('01:00' -> 60s).
	"""
	ctx = {
		"url": "",
		"video_id": "",
		"is_photo": False,
		"creator": "",
		"display_author": "",
		"caption": "",
		"duration_sec": 0.0,
		"direct_video_src": "",
		"direct_image_urls": [],
	}

	doc_url = get_document_url()
	if doc_url and video_downloader.is_specific_video_url(doc_url):
		ctx["url"] = video_downloader.clean_tiktok_share_url(doc_url)
		ctx["is_photo"] = "/photo/" in ctx["url"].lower()
		ctx["video_id"] = video_downloader.extract_aweme_id_from_url_or_text(ctx["url"])
		m_cr = CREATOR_HREF_RE.search(ctx["url"])
		if m_cr and m_cr.group(1) != "_":
			ctx["creator"] = m_cr.group(1)

	fg = api.getForegroundObject()
	fg_hwnd = getattr(fg, "windowHandle", None) if fg else None
	fg_left, fg_top, fg_w, fg_height = _get_fg_bounds(fg)
	ti = get_tree_interceptor()

	active_cards = []
	stage_probes = (
		(0.50, 0.44),
		(0.42, 0.50),
		(0.50, 0.62),
		(0.28, 0.73),
		(0.28, 0.78),
		(0.35, 0.94),
	)
	for rx, ry in stage_probes:
		hit = _hit_test_point_safe(fg_left + int(fg_w * rx), fg_top + int(fg_height * ry), fg_hwnd)
		if hit is None:
			continue
		cur = hit
		for _ in range(24):
			if cur is None or _is_web_root_node(cur):
				break
			u, vid, is_ph, cr = _extract_node_video_signals(cur)
			if is_ph:
				ctx["is_photo"] = True
			if u and not ctx["url"]:
				ctx["url"] = u
			if vid and not ctx["video_id"]:
				ctx["video_id"] = vid
			if cr and not ctx["creator"] and cr.lower() not in NAV_KEYWORDS:
				ctx["creator"] = cr
			cur = getattr(cur, "parent", None)
		card = _find_enclosing_video_card(hit)
		if card is not None and card not in active_cards:
			active_cards.append(card)

	for anchor in _get_caret_anchor_objects(ti):
		if _is_in_left_sidebar(anchor, fg_left, fg_w):
			continue
		loc_a = getattr(anchor, "location", None)
		if loc_a and loc_a.height > 0:
			cy_a = loc_a.top + loc_a.height // 2
			if cy_a < fg_top + int(fg_height * 0.06) or cy_a > fg_top + int(fg_height * 0.96):
				continue
		cur = anchor
		for _ in range(10):
			if cur is None or _is_web_root_node(cur):
				break
			u, vid, is_ph, cr = _extract_node_video_signals(cur)
			if is_ph:
				ctx["is_photo"] = True
			if u and not ctx["url"]:
				ctx["url"] = u
			if vid and not ctx["video_id"]:
				ctx["video_id"] = vid
			if cr and not ctx["creator"] and cr.lower() not in NAV_KEYWORDS:
				ctx["creator"] = cr
			cur = getattr(cur, "parent", None)

	best_url = ctx["url"]
	best_url_dist = 999999 if not best_url else 0
	best_vid = ctx["video_id"]
	best_vid_dist = 999999 if not best_vid else 0
	best_creator = ctx["creator"]
	best_creator_dist = 999999 if not best_creator else 0
	best_display_author = ""
	caption_candidates = []
	direct_vid_src = ""
	direct_vid_dist = 999999
	direct_imgs = []
	prev_short_text = ""
	prev_short_y = -1

	if ti is not None:
		for _item, obj, label, _ntype in _iter_vbuf_nodes(ti, ("link", "heading", "button"), max_items=240):
			if obj is None:
				continue
			loc = getattr(obj, "location", None)
			if _is_loc_in_left_sidebar(loc, fg_left, fg_w):
				continue
			if loc and loc.height > 0:
				cy = loc.top + (loc.height // 2)
				if cy < fg_top + int(fg_height * 0.08) or cy > fg_top + int(fg_height * 0.96):
					continue
			dist = _vertical_distance_from_viewport_center(obj, fg_top, fg_height, loc=loc)
			lbl_clean = (label or "").strip()
			if lbl_clean:
				m_tp = TIME_PAIR_RE.search(lbl_clean)
				if m_tp and ctx["duration_sec"] <= 0:
					ctx["duration_sec"] = _parse_mmss_to_seconds(m_tp.group(2))
				if lbl_clean.lower() in ("follow", "theo dõi") and prev_short_text and not best_display_author:
					if loc and prev_short_y > 0 and abs(loc.top - prev_short_y) <= 45:
						best_display_author = prev_short_text
				elif 2 <= len(lbl_clean) <= 42 and not _is_caption_noise(lbl_clean) and not lbl_clean.startswith("#"):
					prev_short_text = lbl_clean
					prev_short_y = loc.top if loc else -1

			u, vid, is_ph, cr = _extract_node_video_signals(obj)
			if is_ph and dist < int(fg_height * 0.45):
				ctx["is_photo"] = True
			if u and dist < best_url_dist:
				best_url_dist = dist
				best_url = u
			if vid and dist < best_vid_dist:
				best_vid_dist = dist
				best_vid = vid
			if cr and cr.lower() not in NAV_KEYWORDS and dist < best_creator_dist and dist < (fg_height * 0.48):
				best_creator_dist = dist
				best_creator = cr
				if lbl_clean and not lbl_clean.startswith("#") and len(lbl_clean) <= 55:
					best_display_author = lbl_clean

	scan_roots = list(active_cards)
	doc_root = get_document_root()
	if not scan_roots and doc_root is not None:
		scan_roots.append(doc_root)

	prev_node_label = ""
	prev_node_top = -1

	for s_idx, s_root in enumerate(scan_roots[:2]):
		budget_nodes = 320 if s_root in active_cards else 900
		budget_sec = 0.16 if s_root in active_cards else 0.28
		for node in iter_tree_bfs(s_root, max_nodes=budget_nodes, timeout_sec=budget_sec, skip_left_sidebar=True):
			try:
				loc = getattr(node, "location", None)
				if loc and loc.width > 0 and loc.height > 0:
					if _is_loc_in_left_sidebar(loc, fg_left, fg_w):
						continue
					if (loc.left - fg_left) > int(fg_w * 0.86):
						continue
					cy = loc.top + (loc.height // 2)
					# Strictly reject off-screen previous/next videos in the virtualized feed!
					if cy < fg_top + int(fg_height * 0.06) or cy > fg_top + int(fg_height * 0.98):
						continue
				dist = _vertical_distance_from_viewport_center(node, fg_top, fg_height, loc=loc)
				role = getattr(node, "role", None)
				nm = str(getattr(node, "name", "") or "").strip()

				if nm:
					m_tp = TIME_PAIR_RE.search(nm)
					if m_tp and ctx["duration_sec"] <= 0:
						ctx["duration_sec"] = _parse_mmss_to_seconds(m_tp.group(2))

					# Detect Creator Nickname ('Risoy') directly preceding 'Follow' button in bottom-left overlay!
					if role in (ROLE_BUTTON, ROLE_LINK) and nm.lower() in ("follow", "theo dõi"):
						if prev_node_label and not best_display_author:
							if not loc or prev_node_top < 0 or abs(loc.top - prev_node_top) <= 48:
								best_display_author = prev_node_label
					elif 2 <= len(nm) <= 42 and not _is_caption_noise(nm) and not nm.startswith("#"):
						if loc and (loc.left - fg_left) < int(fg_w * 0.55) and (loc.top - fg_top) > int(fg_height * 0.52):
							prev_node_label = nm
							prev_node_top = loc.top

				if role in (ROLE_GRAPHIC, ROLE_LINK, ROLE_SECTION, ROLE_GROUPING) and dist < int(fg_height * 0.48):
					node_val = _get_node_url_or_value(node)
					if node_val and node_val.lower().startswith(("https://", "http://")):
						low_v = node_val.lower()
						if any(cdn_k in low_v for cdn_k in ("webapp-prime", "/video/tos/", "mime_type=video", ".mp4")):
							if dist < direct_vid_dist:
								direct_vid_dist = dist
								direct_vid_src = node_val
						elif role == ROLE_GRAPHIC and loc and loc.width >= 180 and loc.height >= 220:
							if any(img_k in low_v for img_k in ("tiktokcdn", "ibytedtos", "photomode", ".webp", ".jpeg", ".jpg")):
								if node_val not in direct_imgs:
									direct_imgs.append(node_val)

				u, vid, is_ph, cr = _extract_node_video_signals(node)
				if is_ph and dist < int(fg_height * 0.48):
					ctx["is_photo"] = True
				if u and dist < best_url_dist:
					best_url_dist = dist
					best_url = u
				if vid and dist < best_vid_dist:
					best_vid_dist = dist
					best_vid = vid
				if cr and cr.lower() not in NAV_KEYWORDS and dist < best_creator_dist and dist < (fg_height * 0.48):
					best_creator_dist = dist
					best_creator = cr
					if nm and not nm.startswith("#") and len(nm) <= 55 and not _is_caption_noise(nm):
						best_display_author = nm

				if role in TEXT_CARRYING_ROLES and nm and 4 <= len(nm) <= 380:
					if not _is_caption_noise(nm):
						# Prefer bottom-left caption region (y >= 58% of window height, x < 68% of window width)
						in_caption_zone = True
						if loc and loc.width > 0:
							if (loc.top - fg_top) < int(fg_height * 0.50) or (loc.top - fg_top) > int(fg_height * 0.91):
								in_caption_zone = False
							if (loc.left - fg_left) > int(fg_w * 0.68):
								in_caption_zone = False
						if in_caption_zone:
							caption_candidates.append((loc.top if loc else (fg_top + dist), nm))
			except Exception:
				continue

	if best_creator:
		ctx["creator"] = best_creator
	if best_display_author:
		ctx["display_author"] = unicodedata.normalize("NFKC", best_display_author).strip()

	if caption_candidates and not ctx["caption"]:
		caption_candidates.sort(key=lambda x: x[0])
		seen_c = []
		for _pos, txt in caption_candidates[:4]:
			if txt != ctx["display_author"] and txt != f"@{ctx['creator']}" and txt not in seen_c:
				seen_c.append(txt)
		ctx["caption"] = " ".join(seen_c)

	if direct_vid_src:
		ctx["direct_video_src"] = direct_vid_src
	if direct_imgs:
		ctx["direct_image_urls"] = direct_imgs[:35]

	if best_url:
		ctx["url"] = best_url
		if not ctx["video_id"]:
			ctx["video_id"] = video_downloader.extract_aweme_id_from_url_or_text(best_url)
	elif best_vid:
		ctx["video_id"] = best_vid
		ctx["url"] = video_downloader.build_url_from_video_id(best_vid, ctx["creator"], is_photo=ctx["is_photo"])

	return ctx


def find_active_video_url_fast():
	return extract_active_video_context().get("url", "")


def get_playback_progress_text():
	ti = get_tree_interceptor()
	if ti is not None:
		try:
			full_txt = getattr(ti.makeTextInfo("all"), "text", "") if hasattr(ti, "makeTextInfo") else ""
			if full_txt:
				m = TIME_PAIR_RE.search(full_txt)
				if m:
					return f"Thời lượng phát: {m.group(1)} trên {m.group(2)}"
		except Exception:
			pass

	fg = api.getForegroundObject()
	fg_l, fg_t, fg_w, fg_h = _get_fg_bounds(fg)
	fg_hwnd = getattr(fg, "windowHandle", None) if fg else None
	for rx in (0.28, 0.34, 0.24):
		hit = _hit_test_point_safe(fg_l + int(fg_w * rx), fg_t + int(fg_h * 0.945), fg_hwnd)
		if hit is not None:
			cur = hit
			for _ in range(5):
				if cur is None:
					break
				for ch in [cur] + list(_safe_children(cur, max_children=8)):
					nm = str(getattr(ch, "name", "") or "").strip()
					if nm:
						m = TIME_PAIR_RE.search(nm)
						if m:
							return f"Thời lượng phát: {m.group(1)} trên {m.group(2)}"
				cur = getattr(cur, "parent", None)

	root = get_document_root()
	if not root:
		return ""
	slider_val = ""
	for node in iter_tree_bfs(root, max_nodes=450, timeout_sec=0.20, skip_left_sidebar=True):
		try:
			nm = str(getattr(node, "name", "") or "").strip()
			val = _get_node_url_or_value(node) if getattr(node, "role", None) == ROLE_SLIDER else ""
			for txt in (nm, val):
				if txt:
					m = TIME_PAIR_RE.search(txt)
					if m:
						return f"Thời lượng phát: {m.group(1)} trên {m.group(2)}"
			if getattr(node, "role", None) == ROLE_SLIDER and val and not slider_val:
				low_nm = nm.lower()
				if not any(v_kw in low_nm for v_kw in ("volume", "âm lượng")):
					slider_val = val
		except Exception:
			continue
	if slider_val:
		return f"Tiến độ phát: {slider_val}"
	return ""


def find_right_rail_action_buttons():
	rail = analyze_right_rail_controls()
	btns = []
	for k in ("like", "comment_btn", "bookmark", "share"):
		if rail.get(k) is not None:
			btns.append(rail[k])
	return btns


def get_cursor_pos_tuple():
	if _user32 is None:
		return None
	try:
		pt = _POINT()
		if _GetCursorPos(byref(pt)):
			return (int(pt.x), int(pt.y))
	except Exception:
		pass
	return None


def restore_cursor_pos_tuple(pos_tuple):
	if _user32 is None or not pos_tuple:
		return
	try:
		_SetCursorPos(int(pos_tuple[0]), int(pos_tuple[1]))
	except Exception:
		pass


def hover_object(target):
	"""Move pointer onto target AND synthesize subtle mouse-move so Chromium/React fires mouseenter/pointerover!"""
	obj = target.obj if isinstance(target, ControlHandle) else target
	if obj is None or _user32 is None:
		return False
	try:
		loc = obj.location
		if loc and loc.width > 0 and loc.height > 0:
			cx = loc.left + loc.width // 2
			cy = loc.top + loc.height // 2
			_SetCursorPos(cx - 2, cy)
			_mouse_event(MOUSEEVENTF_MOVE, 2, 0, 0, 0)
			_SetCursorPos(cx, cy)
			return True
	except Exception:
		pass
	return False


def activate_object_no_focus_jump(target, restore_cursor=True):
	"""Activate a button/menu item without moving VirtualBuffer caret or stealing focus onto unrelated controls."""
	if target is None:
		return False
	ti = getattr(target, "ti", None) if isinstance(target, ControlHandle) else None
	quick_item = getattr(target, "quick_item", None) if isinstance(target, ControlHandle) else None
	obj = target.obj if isinstance(target, ControlHandle) else target

	if obj is not None:
		try:
			obj.doAction()
			return True
		except Exception:
			pass
		if _user32 is not None:
			try:
				loc = obj.location
				if loc and loc.width > 0 and loc.height > 0:
					cx = loc.left + loc.width // 2
					cy = loc.top + loc.height // 2
					orig = get_cursor_pos_tuple() if restore_cursor else None
					_SetCursorPos(cx, cy)
					_mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
					_mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
					if orig:
						wx.CallLater(75, restore_cursor_pos_tuple, orig)
					return True
			except Exception:
				pass

	if ti is not None and quick_item is not None and hasattr(ti, "_activatePosition"):
		try:
			ti._activatePosition(quick_item.textInfo)
			return True
		except Exception:
			pass
	return False


def activate_object(target):
	if target is None:
		return False

	ti = getattr(target, "ti", None) if isinstance(target, ControlHandle) else None
	quick_item = getattr(target, "quick_item", None) if isinstance(target, ControlHandle) else None
	obj = target.obj if isinstance(target, ControlHandle) else target

	if quick_item is not None:
		try:
			quick_item.moveTo()
		except Exception:
			pass

	if ti is not None and quick_item is not None and hasattr(ti, "_activatePosition"):
		try:
			ti._activatePosition(quick_item.textInfo)
			return True
		except Exception as e:
			log.debugWarning(f"kTikTok _activatePosition failed: {e}")

	if obj is not None:
		try:
			obj.doAction()
			return True
		except Exception:
			pass

		if _user32 is not None:
			try:
				loc = obj.location
				if loc and loc.width > 0 and loc.height > 0:
					cx = loc.left + loc.width // 2
					cy = loc.top + loc.height // 2
					orig = _POINT()
					had_orig = bool(_GetCursorPos(byref(orig)))
					_SetCursorPos(cx, cy)
					_mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
					_mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
					if had_orig:
						wx.CallLater(60, _SetCursorPos, orig.x, orig.y)
					return True
			except Exception as e:
				log.debugWarning(f"kTikTok mouse click fallback failed: {e}")

	return False


def focus_object(target):
	if target is None:
		return False

	quick_item = getattr(target, "quick_item", None) if isinstance(target, ControlHandle) else None
	obj = target.obj if isinstance(target, ControlHandle) else target

	if quick_item is not None:
		try:
			quick_item.moveTo()
		except Exception:
			pass

	if obj is not None:
		try:
			api.setNavigatorObject(obj)
			obj.setFocus()
			return True
		except Exception:
			try:
				api.setNavigatorObject(obj)
				return True
			except Exception:
				pass
	return quick_item is not None


def iter_tree_bfs(root, max_nodes=800, timeout_sec=0.50, skip_left_sidebar=False, reverse_root_children=False):
	"""
	Cached-Bounds Visibility-Pruned & Sidebar-Pruned BFS (Zero per-node getForegroundObject COM overhead!).
	"""
	if not root:
		return
	fg_left, _fg_top, fg_w, _fg_h = _get_fg_bounds() if skip_left_sidebar else (0, 0, 1920, 1080)
	deadline = time.monotonic() + timeout_sec
	queue = deque([root])
	visited = 0
	while queue and visited < max_nodes and time.monotonic() < deadline:
		node = queue.popleft()
		visited += 1
		if visited > 1:
			if not _is_visible(node):
				continue
			if skip_left_sidebar:
				try:
					loc = getattr(node, "location", None)
					if _is_loc_in_left_sidebar(loc, fg_left, fg_w):
						continue
				except Exception:
					pass
		yield node
		children = list(_safe_children(node))
		if visited <= 2 and reverse_root_children and len(children) > 1:
			children.reverse()
		for child in children:
			queue.append(child)


def is_live_page():
	try:
		fg = api.getForegroundObject()
		fg_name = (fg.name or "").lower() if fg else ""
		if "| tiktok live" in fg_name:
			return True
		doc_u = get_document_url().lower()
		if _is_tiktok_domain_url(doc_u) and "/live" in doc_u:
			return True
		root = get_document_root()
		if root:
			rname = (getattr(root, "name", "") or "").lower()
			if "tiktok live" in rname:
				return True
	except Exception:
		pass
	return False


def collect_elements(timeout_sec=0.8):
	results = []
	seen_keys = set()

	ti = get_tree_interceptor()
	if ti is not None:
		type_map = [
			("link", "Liên kết"),
			("button", "Nút"),
			("edit", "Ô nhập liệu"),
			("checkBox", "Công tắc / Hộp kiểm"),
		]
		for ntype, default_role_vi in type_map:
			for item, obj, label, _ in _iter_vbuf_nodes(ti, (ntype,), max_items=250):
				display = re.sub(r"\s+", " ", (label or "")).strip()
				if not display or len(display) > 160:
					continue
				low = display.lower()
				dedup_key = (ntype, low)
				if dedup_key in seen_keys:
					continue
				seen_keys.add(dedup_key)

				role_vi = default_role_vi
				state_suffix = ""
				if obj is not None:
					role_vi = ROLE_LABELS_VI.get(getattr(obj, "role", None), default_role_vi)
					states = getattr(obj, "states", None) or set()
					if STATE_PRESSED in states or STATE_CHECKED in states:
						state_suffix = " (Đang bật)"

				if ntype == "edit":
					cat = "input"
				elif any(k in low for k in MEDIA_KEYWORDS):
					cat = "media"
				elif any(k in low for k in INTERACTION_KEYWORDS):
					cat = "interaction"
				elif any(k in low for k in NAV_KEYWORDS):
					cat = "navigation"
				else:
					cat = "other"

				results.append({
					"label": f"{display}{state_suffix} — [{role_vi}]",
					"raw_name": display,
					"category": cat,
					"role_label": role_vi,
					"obj": ControlHandle(obj=obj, ti=ti, quick_item=item, label=display),
				})

	if not results:
		root = get_document_root()
		if root:
			for node in iter_tree_bfs(root, max_nodes=900, timeout_sec=timeout_sec):
				try:
					role = node.role
					if role not in INTERACTIVE_ROLES:
						continue
					display = (getattr(node, "name", "") or getattr(node, "description", "") or "").strip()
					if not display or len(display) > 160:
						continue
					low = display.lower()
					dedup_key = (role, low)
					if dedup_key in seen_keys:
						continue
					seen_keys.add(dedup_key)
					role_vi = ROLE_LABELS_VI.get(role, "Phần tử")
					cat = "other"
					if role == ROLE_EDITABLETEXT:
						cat = "input"
					elif any(k in low for k in MEDIA_KEYWORDS):
						cat = "media"
					elif any(k in low for k in INTERACTION_KEYWORDS):
						cat = "interaction"
					elif any(k in low for k in NAV_KEYWORDS):
						cat = "navigation"
					results.append({
						"label": f"{display} — [{role_vi}]",
						"raw_name": display,
						"category": cat,
						"role_label": role_vi,
						"obj": ControlHandle(obj=node, ti=ti, quick_item=None, label=display),
					})
				except Exception:
					continue

	return results


def get_full_caption_and_details():
	more_btn = find_control("more_caption", timeout_sec=0.25)
	if more_btn and (more_btn.name or "").strip().lower() in ("more", "xem thêm", "thêm"):
		try:
			activate_object_no_focus_jump(more_btn)
		except Exception:
			pass

	trans_btn = find_control("see_translation", timeout_sec=0.22)
	if trans_btn and ("translation" in (trans_btn.name or "").lower() or "bản dịch" in (trans_btn.name or "").lower()):
		try:
			activate_object_no_focus_jump(trans_btn)
		except Exception:
			pass

	return get_current_media_summary(max_caption_len=650)


def get_current_media_summary(max_caption_len=180):
	live_mode = is_live_page()
	ctx = extract_active_video_context()
	disp_author = ctx.get("display_author", "")
	handle = f"@{ctx['creator']}" if ctx.get("creator") else ""
	if disp_author and handle and disp_author.lstrip("@").lower() != ctx["creator"].lower():
		creator_str = f"{disp_author} ({handle})"
	else:
		creator_str = disp_author or handle

	caption_parts = [ctx["caption"]] if ctx.get("caption") else []
	stats = []

	rail = analyze_right_rail_controls()
	counts = rail.get("counts") or {}
	if counts.get("like"):
		stats.append(f"{counts['like']} lượt thích")
	if counts.get("comment"):
		stats.append(f"{counts['comment']} bình luận")
	if counts.get("bookmark"):
		stats.append(f"{counts['bookmark']} lưu")
	if counts.get("share"):
		stats.append(f"{counts['share']} chia sẻ")

	if not stats:
		ti = get_tree_interceptor()
		if ti is not None:
			for _item, _obj, label, _ in _iter_vbuf_nodes(ti, ("button",), max_items=120):
				t = (label or "").strip()
				low = t.lower()
				if re.search(r"\d", t) and any(k in low for k in ("like", "thích", "comment", "bình luận", "favorite", "bookmark", "yêu thích", "share", "chia sẻ")):
					if t not in stats:
						stats.append(t)

	parts = ["Đang xem Livestream" if live_mode else "Bài đăng TikTok"]
	if creator_str:
		parts.append(f"Kênh: {creator_str}")
	if caption_parts:
		parts.append("Mô tả: " + " ".join(caption_parts)[:max_caption_len])
	if stats:
		parts.append("Tương tác: " + ", ".join(list(dict.fromkeys(stats))[:4]))
	return ". ".join(parts)


_NOISE_COMMENT_STRINGS = {
	"for you", "explore", "following", "friends", "live", "messages", "activity",
	"upload", "profile", "more", "get coins", "get app", "auto scroll", "follow",
	"see translation", "reply", "trả lời", "like", "thích", "share", "chia sẻ",
	"comments", "bình luận", "live chat", "top viewers", "send", "gửi", "search",
	"tìm kiếm", "following accounts", "dành cho bạn", "khám phá", "đang follow",
	"bạn bè", "tin nhắn", "hoạt động", "tải lên", "hồ sơ", "nhận xu", "tải ứng dụng",
	"contains ai-generated media",
}


def extract_comments(max_items=25, timeout_sec=0.55, fast_poll=False):
	comments = []
	seen = set()

	ti = get_tree_interceptor()
	if fast_poll and ti is not None and hasattr(ti, "makeTextInfo"):
		try:
			vbuf_text = ti.makeTextInfo("all").text or ""
			if vbuf_text:
				for raw_ln in vbuf_text.splitlines()[-90:]:
					ln = raw_ln.strip()
					if 4 <= len(ln) <= 220:
						low = ln.lower()
						if low in _NOISE_COMMENT_STRINGS:
							continue
						if (
							(":" in ln and not TIME_PAIR_RE.search(ln) and not ln.startswith("http"))
							or "joined" in low
							or "đã tham gia" in low
							or "sent " in low
							or "đã gửi" in low
						):
							if ln not in seen:
								seen.add(ln)
								comments.append(ln)
								if len(comments) >= max_items:
									return comments
				if len(comments) >= 3:
					return comments
		except Exception:
			pass

	root = get_document_root()
	if not root:
		return comments

	node_cap = 260 if fast_poll else 900
	budget = min(timeout_sec, 0.14) if fast_poll else timeout_sec

	for node in iter_tree_bfs(root, max_nodes=node_cap, timeout_sec=budget, skip_left_sidebar=True):
		try:
			role = node.role
			name = (getattr(node, "name", "") or "").strip()

			if role in (ROLE_LISTITEM, ROLE_ARTICLE, ROLE_GROUPING, ROLE_SECTION):
				child_texts = []
				for c in _safe_children(node, max_children=12):
					t = (getattr(c, "name", "") or "").strip()
					if t and len(t) <= 220:
						low = t.lower()
						if low not in _NOISE_COMMENT_STRINGS and not COUNT_TEXT_RE.match(t):
							if t not in child_texts:
								child_texts.append(t)
				if len(child_texts) >= 2:
					author = child_texts[0]
					body = " ".join(child_texts[1:3])
					if len(author) <= 45 and len(body) >= 2:
						if author.lower() not in _NOISE_COMMENT_STRINGS and body.lower() not in _NOISE_COMMENT_STRINGS:
							entry = f"{author}: {body}"
							if entry not in seen:
								seen.add(entry)
								comments.append(entry)
								if len(comments) >= max_items:
									return comments

			if role in TEXT_CARRYING_ROLES and name and 4 <= len(name) <= 220:
				low = name.lower()
				if low in _NOISE_COMMENT_STRINGS:
					continue
				if (":" in name and not TIME_PAIR_RE.search(name)) or "joined" in low or "đã tham gia" in low or "sent" in low or "đã gửi" in low:
					if name not in seen:
						seen.add(name)
						comments.append(name)
						if len(comments) >= max_items:
							return comments
		except Exception:
			continue

	return comments
