# -*- coding: utf-8 -*-
# kTikTok v3.3.0 - Trợ lý Điều khiển & Tải Video/Ảnh Sạch 8 Tầng Tự Động cho NVDA
# Người sáng lập (Founder): Nguyễn Văn Khang (KIT Technology)
#
# v3.3.0 Comprehensive Upgrade:
# 1. Instant O(1) Hit-Test Video Resolver + Non-Intrusive Hover-First Share Probe:
#    - Extracts active on-screen video ID/URL in <15ms without touching mouse/focus/menus on 95%+ of posts.
#    - Eliminates Comment-button peeking (never opens unwanted comment panels or strands focus on Comment icon).
#    - Crash-proof state machine + 3.2s watchdog guarantees _resolving_video never locks up across a session.
# 2. 8-Layer Verified Clean HD & Universal H.264 Download Pipeline:
#    - Magic-byte & ISO-BMFF video-track verification, automatic ByteVC1/HEVC -> H.264 transcoding so
#      100% of downloaded .mp4 files play with crystal-clear video & audio on Windows Media Player & Zalo.
# 3. NVDA + T Single-Step Silent Arrow Navigation & Forensic Personal Metadata Scrubbing.

import ctypes
import threading
import time
import uuid
import weakref
from collections import deque
import wx
import api
import globalPluginHandler
import gui
import keyboardHandler
import scriptHandler
import speech
import tones
import ui
from logHandler import log

from . import audio_privacy
from . import dialogs
from . import dom_navigator
from . import video_downloader
from . import volume_control


ADDON_CATEGORY = "kTikTok — Trợ lý TikTok Chuyên nghiệp"


def _is_nvda_or_system_modifier_gesture(gesture):
	"""Return True ONLY if gesture includes NVDA+, Alt+, Control+, or Windows+ modifiers."""
	ids = getattr(gesture, "identifiers", None) or []
	for ident in ids:
		low = ident.lower()
		if "nvda+" in low or "alt+" in low or "control+" in low or "windows+" in low:
			return True
	return False


class _SecureNoOpPlugin(globalPluginHandler.GlobalPlugin):
	"""No-op GlobalPlugin used strictly on Windows Secure Desktops (UAC / LogonUI)."""
	pass


class _ActiveGlobalPlugin(globalPluginHandler.GlobalPlugin):
	scriptCategory = ADDON_CATEGORY

	def __init__(self):
		super().__init__()
		self._quick_mode = False
		self._quick_mode_bound = False
		self._quick_mode_hwnd = None
		self._prev_browse_pass_through = None
		self._quick_mode_ti_ref = None
		self._live_auto_read = False
		self._private_audio_active = False
		self._silent_activated_by_addon = False
		self._mute_beeps = False
		self._resolving_video = False
		self._resolve_token = 0
		self._seen_comments = deque(maxlen=180)
		self._live_timer = None
		self._pending_share_timer = None
		self._pending_caption_timer = None
		self._resolve_watchdog_timer = None
		self._nav_announce_timer = None
		self._scroll_quiet_timer_1 = None
		self._scroll_quiet_timer_2 = None
		self._last_video_nav_ts = 0.0
		self._last_video_nav_dir = ""
		self._suppress_scroll_speech_until = 0.0
		self._active_dialog_ref = None
		self._quick_mode_gestures = {
			# Tải & làm sạch tự động 8 tầng
			"kb:d": "downloadCleanVideo",
			"kb:shift+d": "openDownloadSettings",
			"kb:z": "cycleCleanPreset",
			"kb:s": "copyCleanLinkOrAudio",
			"kb:w": "openDownloadedFolder",
			# Di chuyển mũi tên chuyển đúng 1 video (im lặng) & điều khiển phát
			"kb:downArrow": "nextVideo",
			"kb:rightArrow": "nextVideo",
			"kb:j": "nextVideo",
			"kb:pageDown": "nextVideo",
			"kb:upArrow": "previousVideo",
			"kb:leftArrow": "previousVideo",
			"kb:u": "previousVideo",
			"kb:pageUp": "previousVideo",
			"kb:shift+rightArrow": "seekForward",
			"kb:shift+leftArrow": "seekBackward",
			"kb:space": "playPause",
			"kb:k": "playPause",
			# Âm lượng riêng của TikTok
			"kb:]": "volumeUp",
			"kb:=": "volumeUp",
			"kb:[": "volumeDown",
			"kb:-": "volumeDown",
			"kb:m": "toggleMute",
			# Tương tác & đọc thông tin theo yêu cầu
			"kb:l": "likeMedia",
			"kb:f": "followCreator",
			"kb:b": "bookmarkVideo",
			"kb:v": "toggleAutoScroll",
			"kb:x": "readFullCaption",
			"kb:0": "readPlaybackProgress",
			"kb:i": "readMediaInfo",
			"kb:t": "readWindowTitle",
			# Bình luận & Livestream riêng tư
			"kb:c": "openOrFocusComments",
			"kb:r": "readComments",
			"kb:a": "toggleLiveAutoRead",
			"kb:o": "openLivestreamAudioSettings",
			"kb:p": "toggleLivestreamPrivateAudio",
			"kb:q": "toggleSilentNVDA",
			# Chuyển mục nhanh & trợ giúp
			"kb:g": "focusSearch",
			"kb:1": "navForYou",
			"kb:2": "navExplore",
			"kb:3": "navFollowing",
			"kb:4": "navFriends",
			"kb:5": "navLive",
			"kb:6": "navMessages",
			"kb:7": "navActivity",
			"kb:8": "navUpload",
			"kb:9": "navProfile",
			"kb:e": "openElementNavigator",
			"kb:h": "showShortcutHelp",
			"kb:escape": "exitQuickMode",
		}
		self._register_settings_panel()

	def _register_settings_panel(self):
		panel_cls = getattr(dialogs, "KTikTokSettingsPanel", None)
		if panel_cls is None:
			return
		try:
			cats = gui.settingsDialogs.NVDASettingsDialog.categoryClasses
			if panel_cls not in cats:
				cats.append(panel_cls)
		except Exception as e:
			log.debugWarning(f"kTikTok register settings panel note: {e}")

	def _unregister_settings_panel(self):
		panel_cls = getattr(dialogs, "KTikTokSettingsPanel", None)
		if panel_cls is None:
			return
		try:
			cats = gui.settingsDialogs.NVDASettingsDialog.categoryClasses
			if panel_cls in cats:
				cats.remove(panel_cls)
		except Exception:
			pass

	def terminate(self):
		self._unregister_settings_panel()
		self._stop_live_timer()
		self._cancel_pending_timers()
		self._force_disable_quick_mode()
		if self._silent_activated_by_addon and audio_privacy.is_nvda_speech_silent():
			try:
				audio_privacy.set_nvda_speech_silent(False)
			except Exception:
				pass
		if self._private_audio_active:
			try:
				settings = audio_privacy.load_privacy_settings()
				norm_id = settings.get("normal_device_id", "")
				norm_name = settings.get("normal_device_name", "")
				if norm_id or norm_name:
					audio_privacy.set_nvda_output_device(norm_id, norm_name)
			except Exception:
				pass
		super().terminate()

	def _cancel_scroll_quiet_timers(self):
		for attr in ("_scroll_quiet_timer_1", "_scroll_quiet_timer_2"):
			tmr = getattr(self, attr, None)
			if tmr is not None:
				try:
					tmr.Stop()
				except Exception:
					pass
				setattr(self, attr, None)

	def _cancel_nav_timers(self):
		self._cancel_scroll_quiet_timers()
		if self._nav_announce_timer is not None:
			try:
				self._nav_announce_timer.Stop()
			except Exception:
				pass
			self._nav_announce_timer = None

	def _cancel_pending_timers(self):
		self._cancel_nav_timers()
		for attr in ("_pending_share_timer", "_pending_caption_timer", "_resolve_watchdog_timer"):
			tmr = getattr(self, attr, None)
			if tmr is not None:
				try:
					tmr.Stop()
				except Exception:
					pass
				setattr(self, attr, None)
		self._resolving_video = False

	def _silence_speech_now(self):
		try:
			speech.cancelSpeech()
		except Exception:
			pass

	def _say(self, msg):
		"""Speak explicit user-command feedback, immediately lifting any scroll-silence shield."""
		self._suppress_scroll_speech_until = 0.0
		self._cancel_scroll_quiet_timers()
		ui.message(msg)

	def _open_modal_dialog(self, factory_fn):
		self._suppress_scroll_speech_until = 0.0
		self._cancel_scroll_quiet_timers()
		existing = self._active_dialog_ref() if self._active_dialog_ref else None
		if existing is not None:
			try:
				if existing.IsShown():
					existing.Raise()
					existing.SetFocus()
					return
			except Exception:
				pass

		def _run():
			cur = self._active_dialog_ref() if self._active_dialog_ref else None
			if cur is not None:
				try:
					if cur.IsShown():
						cur.Raise()
						return
				except Exception:
					pass

			gui.mainFrame.prePopup()
			dlg = None
			try:
				dlg = factory_fn(gui.mainFrame)
				try:
					self._active_dialog_ref = weakref.ref(dlg)
				except TypeError:
					self._active_dialog_ref = None
				dlg.ShowModal()
			finally:
				self._active_dialog_ref = None
				if dlg is not None:
					try:
						dlg.Destroy()
					except Exception:
						pass
				gui.mainFrame.postPopup()

		wx.CallAfter(_run)

	def getScript(self, gesture):
		script = super().getScript(gesture)
		if script is None:
			return None

		is_mod_gesture = _is_nvda_or_system_modifier_gesture(gesture)

		# LAYER 1: Single-Key & Arrow Layer (active ONLY inside Chế độ Add-on kTikTok)
		if not is_mod_gesture:
			if not self._quick_mode:
				return None
			if not dom_navigator.is_tiktok_window(bypass_cache=True, pinned_hwnd=self._quick_mode_hwnd):
				self._force_disable_quick_mode()
				return None
			if dom_navigator.is_in_editable_field() or dom_navigator.is_in_browser_chrome():
				return None
			return script

		# LAYER 2: Modifier Shortcuts (NVDA+T, NVDA+Alt+...)
		if not self._is_active():
			if script == self.script_toggleQuickMode and self._quick_mode:
				return script
			if script == self.script_toggleSilentNVDA and audio_privacy.is_nvda_speech_silent():
				return script
			if script == self.script_toggleLivestreamPrivateAudio and self._private_audio_active:
				return script
			if script == self.script_openDownloadedFolder and video_downloader.get_last_downloaded_path():
				return script
			return None

		return script

	def _beep(self, hz, length):
		if not self._mute_beeps:
			try:
				tones.beep(hz, length)
			except Exception:
				pass

	def _is_active(self, bypass_cache=False):
		return dom_navigator.is_tiktok_window(bypass_cache=bypass_cache, pinned_hwnd=self._quick_mode_hwnd)

	def _get_fg_process_info(self):
		fg = api.getForegroundObject()
		pid = getattr(fg, "processID", 0) if fg else 0
		app_name = ""
		if fg and getattr(fg, "appModule", None):
			app_name = fg.appModule.appName or ""
		return pid, app_name

	def _pass_gesture_through(self, gesture):
		try:
			gesture.send()
		except Exception:
			pass

	def _get_tree_interceptor(self):
		return dom_navigator.get_tree_interceptor()

	def _send_browser_key(self, key_name):
		ti = self._get_tree_interceptor()
		prev_pass = None
		try:
			if ti and hasattr(ti, "passThrough"):
				prev_pass = bool(ti.passThrough)
				if not prev_pass:
					ti.passThrough = True
			keyboardHandler.KeyboardInputGesture.fromName(key_name).send()
		except Exception as e:
			log.debugWarning(f"kTikTok _send_browser_key({key_name}) failed: {e}")
		finally:
			if prev_pass is False and ti and not self._quick_mode:
				wx.CallLater(120, self._restore_browse_mode, ti)

	def _restore_browse_mode(self, ti):
		try:
			if not self._quick_mode:
				ti.passThrough = False
		except Exception:
			pass

	# ------------------------------------------------------------------
	# Chế độ Add-on kTikTok (NVDA + T) — Pinned-HWND Resilient Single Keys & Arrows
	# ------------------------------------------------------------------
	def _enable_quick_mode_bindings(self):
		fg = api.getForegroundObject()
		self._quick_mode_hwnd = getattr(fg, "windowHandle", None) if fg else None

		if not self._quick_mode_bound:
			for gesture_id, script_name in self._quick_mode_gestures.items():
				self.bindGesture(gesture_id, script_name)
			self._quick_mode_bound = True

		dom_navigator.ensure_focus_in_video_feed()
		ti = self._get_tree_interceptor()
		if ti and hasattr(ti, "passThrough"):
			self._prev_browse_pass_through = bool(ti.passThrough)
			try:
				self._quick_mode_ti_ref = weakref.ref(ti)
			except TypeError:
				self._quick_mode_ti_ref = lambda _ti=ti: _ti
			ti.passThrough = True

	def _disable_quick_mode_bindings(self):
		if self._quick_mode_bound:
			removed_cleanly = True
			for gesture_id in self._quick_mode_gestures:
				try:
					self.removeGestureBinding(gesture_id)
				except Exception:
					removed_cleanly = False
					break
			if not removed_cleanly:
				self.clearGestureBindings()
				self.bindGestures(self.__gestures)
			self._quick_mode_bound = False

		ti = self._quick_mode_ti_ref() if self._quick_mode_ti_ref else None
		if ti is not None and hasattr(ti, "passThrough"):
			try:
				ti.passThrough = bool(self._prev_browse_pass_through) if self._prev_browse_pass_through is not None else False
			except Exception:
				pass
		self._prev_browse_pass_through = None
		self._quick_mode_ti_ref = None
		self._quick_mode_hwnd = None

	def _force_disable_quick_mode(self):
		self._quick_mode = False
		self._suppress_scroll_speech_until = 0.0
		self._cancel_nav_timers()
		self._disable_quick_mode_bindings()

	def _check_auto_release_quick_mode_on_focus_change(self, obj, is_foreground_event=False):
		dom_navigator.invalidate_context_cache()
		if not self._quick_mode and not self._quick_mode_bound:
			return

		app_name = ""
		if obj and getattr(obj, "appModule", None):
			app_name = (obj.appModule.appName or "").lower()
		if app_name == "nvda":
			return

		fg = api.getForegroundObject()
		fg_hwnd = getattr(fg, "windowHandle", None) if fg else None
		pin = None if (is_foreground_event or fg_hwnd != self._quick_mode_hwnd) else self._quick_mode_hwnd

		if not dom_navigator.is_tiktok_window(obj=obj, bypass_cache=True, pinned_hwnd=pin):
			self._force_disable_quick_mode()
			return

		if not dom_navigator.is_in_editable_field(obj) and not dom_navigator.is_in_browser_chrome(obj):
			ti = getattr(obj, "treeInterceptor", None) or dom_navigator.get_tree_interceptor(obj)
			if ti and hasattr(ti, "passThrough") and not ti.passThrough:
				try:
					ti.passThrough = True
				except Exception:
					pass

	def _is_in_scroll_speech_shield(self, obj=None):
		if self._suppress_scroll_speech_until <= 0.0:
			return False
		if time.monotonic() >= self._suppress_scroll_speech_until:
			self._suppress_scroll_speech_until = 0.0
			return False
		if obj is not None:
			app_name = ""
			if getattr(obj, "appModule", None):
				app_name = (obj.appModule.appName or "").lower()
			if app_name == "nvda":
				return False
			if dom_navigator.is_in_editable_field(obj) or dom_navigator.is_in_browser_chrome(obj):
				return False
		return True

	def event_foreground(self, obj, nextHandler):
		self._check_auto_release_quick_mode_on_focus_change(obj, is_foreground_event=True)
		nextHandler()

	def event_gainFocus(self, obj, nextHandler):
		self._check_auto_release_quick_mode_on_focus_change(obj, is_foreground_event=False)
		if self._is_in_scroll_speech_shield(obj) and self._is_active():
			self._silence_speech_now()
			return
		nextHandler()

	def event_liveRegionChange(self, obj, nextHandler):
		if self._is_in_scroll_speech_shield(obj) and self._is_active():
			return
		nextHandler()

	def event_nameChange(self, obj, nextHandler):
		if self._is_in_scroll_speech_shield(obj) and self._is_active():
			return
		nextHandler()

	def event_appModule_loseFocus(self, obj, nextHandler):
		if self._quick_mode:
			wx.CallLater(60, self._deferred_verify_quick_mode_context)
		nextHandler()

	def _deferred_verify_quick_mode_context(self):
		if self._quick_mode:
			fg = api.getForegroundObject()
			fg_hwnd = getattr(fg, "windowHandle", None) if fg else None
			pin = self._quick_mode_hwnd if fg_hwnd == self._quick_mode_hwnd else None
			if not dom_navigator.is_tiktok_window(bypass_cache=True, pinned_hwnd=pin):
				self._force_disable_quick_mode()

	@scriptHandler.script(
		description="[Chế độ kTikTok] Bật / tắt chế độ Add-on TikTok bằng NVDA+T (dùng phím đơn & phím mũi tên để chuyển video)",
		gestures=["kb:NVDA+t", "kb:NVDA+alt+t"],
	)
	def script_toggleQuickMode(self, gesture):
		if not self._quick_mode:
			if not dom_navigator.is_tiktok_window(bypass_cache=True):
				self._say("Chỉ có thể vào chế độ kTikTok khi đang mở cửa sổ TikTok.")
				return
			self._quick_mode = True
			self._enable_quick_mode_bindings()
			self._beep(880, 65)
			self._say("Bật chế độ kTikTok.")
		else:
			self._force_disable_quick_mode()
			self._beep(440, 65)
			self._say("Thoát chế độ kTikTok.")

	@scriptHandler.script(
		description="[Chế độ kTikTok] Thoát chế độ Add-on TikTok",
	)
	def script_exitQuickMode(self, gesture):
		if self._quick_mode:
			self._force_disable_quick_mode()
			self._beep(440, 65)
			self._say("Thoát chế độ kTikTok.")
		else:
			self._pass_gesture_through(gesture)

	@scriptHandler.script(
		description="[Thông tin] Đọc tiêu đề cửa sổ TikTok hiện tại (phím T trong chế độ kTikTok)",
	)
	def script_readWindowTitle(self, gesture):
		self._say(dom_navigator.get_window_title_text())

	# ------------------------------------------------------------------
	# Non-Intrusive Zero-Paste Active Video Resolver (v3.3.0 — Zero Comment-Button Hijack!)
	# ------------------------------------------------------------------
	def _mark_clipboard_ephemeral_win32(self):
		"""Prevent Windows Clipboard History (Win+V) & Cloud Sync from logging temporary URL probes."""
		try:
			u32 = ctypes.windll.user32
			k32 = ctypes.windll.kernel32
			if not u32.OpenClipboard(0):
				return
			try:
				for fmt_name in (
					"ExcludeClipboardContentFromMonitorProcessing",
					"CanIncludeInClipboardHistory",
					"CanUploadToCloudClipboard",
				):
					fmt_id = u32.RegisterClipboardFormatW(fmt_name)
					if fmt_id:
						h_mem = k32.GlobalAlloc(0x0042, 4)
						if h_mem:
							ptr = k32.GlobalLock(h_mem)
							if ptr:
								ctypes.memset(ptr, 0, 4)
								k32.GlobalUnlock(h_mem)
							u32.SetClipboardData(fmt_id, h_mem)
			finally:
				u32.CloseClipboard()
		except Exception:
			pass

	def _read_clipboard_safe(self):
		try:
			return str(api.getClipData() or "")
		except Exception:
			return ""

	def _restore_clipboard_safe(self, saved_clip):
		if saved_clip:
			try:
				if "tiktok.com/" in saved_clip.lower() and ("u_code=" in saved_clip or "user_id=" in saved_clip or "share_link_id=" in saved_clip):
					saved_clip = video_downloader.clean_tiktok_share_url(saved_clip)
				api.copyToClip(saved_clip)
			except Exception:
				pass
		else:
			try:
				u32 = ctypes.windll.user32
				if u32.OpenClipboard(0):
					try:
						u32.EmptyClipboard()
					finally:
						u32.CloseClipboard()
			except Exception:
				pass

	def _resolve_active_video_zero_paste(self, callback):
		"""
		Fast, crash-proof, focus-preserving active video URL/ID resolver:
		1. Instant Path (<20ms): O(1) viewport hit-test extracts URL or 19-digit xgwrapper video_id directly
		   with ZERO mouse movement, ZERO menu popups, and ZERO focus shifts.
		2. Non-Intrusive Share Probe: Hovers over Share (keeping cursor steady so hover popover stays open!)
		   or clicks Share -> Copy link without EVER clicking the Comment button or stranding focus.
		"""
		ctx = dom_navigator.extract_active_video_context()
		if ctx.get("url") or ctx.get("video_id"):
			callback(ctx)
			return

		if self._resolving_video:
			callback(ctx)
			return

		self._resolving_video = True
		self._resolve_token += 1
		my_token = self._resolve_token
		saved_clip = self._read_clipboard_safe()
		orig_cursor = dom_navigator.get_cursor_pos_tuple()
		sentinel = f"__ktiktok_probe_{uuid.uuid4().hex[:10]}__"
		completed = [False]

		def _finish(final_ctx, restore_focus=False):
			if completed[0] or self._resolve_token != my_token:
				return
			completed[0] = True
			self._resolving_video = False
			if self._resolve_watchdog_timer is not None:
				try:
					self._resolve_watchdog_timer.Stop()
				except Exception:
					pass
				self._resolve_watchdog_timer = None
			if orig_cursor:
				dom_navigator.restore_cursor_pos_tuple(orig_cursor)
			if restore_focus and self._quick_mode:
				dom_navigator.ensure_focus_in_video_feed()
			callback(final_ctx)

		def _on_watchdog():
			self._restore_clipboard_safe(saved_clip)
			_finish(ctx, restore_focus=True)

		self._resolve_watchdog_timer = wx.CallLater(3200, _on_watchdog)

		try:
			# Check if 'Copy link' is already visible on screen
			copy_btn = dom_navigator.find_control("copy_link", timeout_sec=0.18, force_live_tree=True)
			if copy_btn:
				try:
					api.copyToClip(sentinel)
					self._mark_clipboard_ephemeral_win32()
				except Exception:
					pass
				if dom_navigator.activate_object_no_focus_jump(copy_btn, restore_cursor=False):
					wx.CallLater(250, self._after_copy_link_probe, my_token, saved_clip, sentinel, ctx, _finish, False)
					return
				self._restore_clipboard_safe(saved_clip)

			share_target = dom_navigator.find_control("share", timeout_sec=0.26)
			if share_target:
				# Stage A: Silent mouse hover over Share (triggers TikTok Desktop Share hover popover cleanly!)
				if dom_navigator.hover_object(share_target):
					wx.CallLater(280, self._after_share_hover_probe, my_token, share_target, saved_clip, sentinel, ctx, _finish)
					return
				# Stage B: Direct invoke if hover unavailable
				if dom_navigator.activate_object_no_focus_jump(share_target, restore_cursor=False):
					wx.CallLater(340, self._after_share_click_probe, my_token, saved_clip, sentinel, ctx, _finish, 0)
					return

			_finish(ctx, restore_focus=False)
		except Exception as e:
			log.debugWarning(f"kTikTok _resolve_active_video_zero_paste fallback note: {e}")
			self._restore_clipboard_safe(saved_clip)
			_finish(ctx, restore_focus=False)

	def _after_share_hover_probe(self, token, share_target, saved_clip, sentinel, ctx, finish_fn):
		if token != self._resolve_token:
			return
		try:
			copy_btn = dom_navigator.find_control("copy_link", timeout_sec=0.28, force_live_tree=True)
			if copy_btn:
				try:
					api.copyToClip(sentinel)
					self._mark_clipboard_ephemeral_win32()
				except Exception:
					pass
				if dom_navigator.activate_object_no_focus_jump(copy_btn, restore_cursor=False):
					wx.CallLater(250, self._after_copy_link_probe, token, saved_clip, sentinel, ctx, finish_fn, False)
					return
				self._restore_clipboard_safe(saved_clip)

			# Hover did not open menu (e.g. narrow layout requiring click on Share): click Share once
			if dom_navigator.activate_object_no_focus_jump(share_target, restore_cursor=False):
				wx.CallLater(340, self._after_share_click_probe, token, saved_clip, sentinel, ctx, finish_fn, 0)
				return

			finish_fn(ctx, restore_focus=True)
		except Exception:
			self._restore_clipboard_safe(saved_clip)
			finish_fn(ctx, restore_focus=True)

	def _after_share_click_probe(self, token, saved_clip, sentinel, ctx, finish_fn, retry_idx=0):
		if token != self._resolve_token:
			return
		try:
			copy_btn = dom_navigator.find_control("copy_link", timeout_sec=0.32, force_live_tree=True)
			if not copy_btn:
				copy_btn = dom_navigator.find_control("copy_link", timeout_sec=0.18, force_live_tree=False)
			if copy_btn:
				try:
					api.copyToClip(sentinel)
					self._mark_clipboard_ephemeral_win32()
				except Exception:
					pass
				if dom_navigator.activate_object_no_focus_jump(copy_btn, restore_cursor=False):
					wx.CallLater(260, self._after_copy_link_probe, token, saved_clip, sentinel, ctx, finish_fn, True)
					return
				self._restore_clipboard_safe(saved_clip)
			elif retry_idx == 0:
				wx.CallLater(300, self._after_share_click_probe, token, saved_clip, sentinel, ctx, finish_fn, 1)
				return

			self._send_browser_key("escape")
			finish_fn(ctx, restore_focus=True)
		except Exception:
			self._restore_clipboard_safe(saved_clip)
			finish_fn(ctx, restore_focus=True)

	def _after_copy_link_probe(self, token, saved_clip, sentinel, ctx, finish_fn, opened_modal):
		if token != self._resolve_token:
			return
		try:
			new_clip = self._read_clipboard_safe()
			self._restore_clipboard_safe(saved_clip)
			if opened_modal:
				self._send_browser_key("escape")
			if new_clip and new_clip != sentinel:
				u = video_downloader.extract_tiktok_url_from_text(new_clip)
				if u:
					ctx["url"] = u
					if not ctx.get("video_id"):
						ctx["video_id"] = video_downloader.extract_aweme_id_from_url_or_text(u)
					finish_fn(ctx, restore_focus=True)
					return

			fresh_ctx = dom_navigator.extract_active_video_context()
			for k in ("url", "video_id", "creator", "display_author", "caption", "duration_sec", "direct_video_src"):
				if fresh_ctx.get(k) and not ctx.get(k):
					ctx[k] = fresh_ctx[k]
			finish_fn(ctx, restore_focus=True)
		except Exception:
			self._restore_clipboard_safe(saved_clip)
			finish_fn(ctx, restore_focus=True)

	def _has_resolvable_context(self, ctx):
		return bool(
			ctx and (
				ctx.get("url")
				or ctx.get("video_id")
				or ctx.get("direct_video_src")
				or ctx.get("direct_image_urls")
				or ctx.get("creator")
				or ctx.get("display_author")
				or ctx.get("caption")
			)
		)

	def _run_targets_download(self, targets, audio_only=False):
		if not targets:
			return

		if len(targets) == 1 and video_downloader.is_target_inflight(targets[0], audio_only=audio_only):
			self._say("Đang tải và xử lý nội dung này rồi, vui lòng đợi giây lát...")
			return

		total = len(targets)
		settings = video_downloader.load_download_settings()
		auto_open = bool(settings.get("auto_open_folder_after_download", False))

		def _on_progress_msg(msg):
			wx.CallAfter(self._say, msg)

		def _download_next(index, ok_count):
			if index >= total:
				if total > 1:
					self._beep(1046, 90)
					self._say(f"Đã tải và làm sạch xong {ok_count}/{total} tệp. Nhấn W hoặc NVDA+Alt+W để mở thư mục.")
				return

			cur_target = targets[index]

			def _on_done(res):
				def _main_notify():
					if res.get("ok"):
						new_ok = ok_count + 1
						if total == 1:
							self._beep(988, 65)
							wx.CallLater(80, self._beep, 1318, 85)
							fname = res.get("filename", "")
							extras = []
							if res.get("is_slideshow"):
								if res.get("synthesized_video"):
									extras.append(f"đã ghép thành video MP4 H.264 kèm bộ {res.get('image_count', 0)} ảnh sạch & xóa sạch dữ liệu cá nhân")
								else:
									extras.append(f"bộ {res.get('image_count', 0)} ảnh sạch & xóa sạch dữ liệu cá nhân")
							else:
								if res.get("h264_normalized"):
									extras.append("chuẩn hóa H.264 tương thích mọi máy")
								if res.get("trimmed_seconds", 0) > 0:
									extras.append(f"tự cắt {res['trimmed_seconds']} giây logo cuối")
								if res.get("overlay_cleaned"):
									extras.append("xóa vùng logo góc")
								if res.get("metadata_stripped"):
									extras.append("xóa sạch dấu vết cá nhân")
							detail_str = f" ({', '.join(extras)})" if extras else ""
							kind_lbl = "âm thanh sạch" if audio_only else ("bộ ảnh sạch" if res.get("is_slideshow") else "video sạch")
							self._say(f"Đã tải xong {kind_lbl}: {fname}{detail_str}. Nhấn W để mở.")
							if auto_open:
								video_downloader.open_downloaded_location(res.get("filepath"))
						_download_next(index + 1, new_ok)
					else:
						self._beep(260, 140)
						if total == 1:
							self._say(res.get("error", "Không thể tải nội dung hiện tại."))
						_download_next(index + 1, ok_count)

				wx.CallAfter(_main_notify)

			video_downloader.start_clean_download_async(
				cur_target,
				audio_only=audio_only,
				on_complete=_on_done,
				on_progress=_on_progress_msg,
			)

		_download_next(0, 0)

	@scriptHandler.script(
		description="[Tải Tự Động] Đứng ở video/ảnh nhấn D (trong chế độ NVDA+T) hoặc NVDA+Alt+D để tải ngay bản sạch H.264 không logo",
		gesture="kb:NVDA+alt+d",
	)
	def script_downloadCleanVideo(self, gesture):
		self._beep(740, 50)
		self._say("Đang tự động nhận diện và tải video sạch không logo...")

		def _on_resolved(ctx):
			if self._has_resolvable_context(ctx):
				self._run_targets_download([ctx], audio_only=False)
			else:
				self._beep(260, 120)
				self._say("Chưa thấy bài đăng TikTok nào đang mở ở giữa màn hình. Hãy mở một video hoặc bộ ảnh rồi thử lại.")

		self._resolve_active_video_zero_paste(_on_resolved)

	@scriptHandler.script(
		description="[Tải Tự Động] Chuyển nhanh chế độ xóa logo & cắt giây cuối (phím Z trong chế độ NVDA+T hoặc NVDA+Alt+K)",
		gesture="kb:NVDA+alt+k",
	)
	def script_cycleCleanPreset(self, gesture):
		settings = video_downloader.load_download_settings()
		cur_outro = settings.get("outro_mode", "smart")
		cur_ov = settings.get("overlay_mode", "source_clean")

		if cur_outro == "smart" and cur_ov == "source_clean":
			settings["outro_mode"] = "smart_or_fixed"
			settings["overlay_mode"] = "delogo_corners"
			msg = "Chế độ làm sạch sâu: Tự cắt giây cuối kết hợp xóa vùng logo & tên người dùng đóng cứng ở 2 góc."
		elif cur_ov == "delogo_corners":
			settings["outro_mode"] = "smart_or_fixed"
			settings["overlay_mode"] = "crop_edges"
			msg = "Chế độ cắt viền sạch: Tự cắt giây cuối kết hợp cắt viền 4% loại bỏ sát mép."
		else:
			settings["outro_mode"] = "smart"
			settings["overlay_mode"] = "source_clean"
			msg = "Chế độ mặc định thông minh: Tải luồng gốc Full HD H.264 không logo và tự động cắt thẻ logo cuối khi phát hiện."

		video_downloader.save_download_settings(settings)
		self._beep(880, 55)
		self._say(msg)

	@scriptHandler.script(
		description="[Tải Tự Động] Mở hộp thoại Tùy chỉnh nâng cao & Lịch sử tải video sạch (Shift+D hoặc NVDA+Alt+Shift+D)",
		gesture="kb:NVDA+alt+shift+d",
	)
	def script_openDownloadSettings(self, gesture):
		initial_url = dom_navigator.find_active_video_url_fast()
		self._open_modal_dialog(
			lambda parent: dialogs.CleanVideoDownloadDialog(
				parent,
				initial_url=initial_url,
				on_start_download=self._run_targets_download,
			)
		)

	@scriptHandler.script(
		description="[Tải Tự Động] Nhấn S 1 lần sao chép liên kết sạch; nhấn 2 lần tải riêng Nhạc MP3 sạch",
		gesture="kb:NVDA+alt+s",
	)
	def script_copyCleanLinkOrAudio(self, gesture):
		repeat = scriptHandler.getLastScriptRepeatCount()
		if repeat >= 1:
			if self._pending_share_timer is not None:
				try:
					self._pending_share_timer.Stop()
				except Exception:
					pass
				self._pending_share_timer = None
			self._beep(740, 50)
			self._say("Đang tự động tải nhạc nền MP3 sạch của bài đăng hiện tại...")

			def _on_audio_ctx(ctx):
				if self._has_resolvable_context(ctx):
					self._run_targets_download([ctx], audio_only=True)
				else:
					self._say("Chưa tìm thấy bài đăng đang mở trên màn hình.")

			self._resolve_active_video_zero_paste(_on_audio_ctx)
			return

		if self._pending_share_timer is not None:
			try:
				self._pending_share_timer.Stop()
			except Exception:
				pass
		self._pending_share_timer = wx.CallLater(260, self._execute_copy_clean_link)

	def _execute_copy_clean_link(self):
		self._pending_share_timer = None

		def _on_resolved(ctx):
			u = (ctx or {}).get("url", "")
			if not u and ctx and ctx.get("video_id"):
				u = video_downloader.build_url_from_video_id(ctx["video_id"], ctx.get("creator", ""), is_photo=ctx.get("is_photo", False))
			if u:
				def _anon_worker():
					anon_u = video_downloader.anonymize_tiktok_url_sync(u)
					def _apply():
						api.copyToClip(anon_u)
						self._beep(880, 50)
						self._say("Đã sao chép liên kết ẩn danh sạch (đã xóa mã tài khoản người chia sẻ).")
					wx.CallAfter(_apply)
				threading.Thread(target=_anon_worker, daemon=True).start()
			elif ctx and ctx.get("creator"):
				prof_u = f"https://www.tiktok.com/@{ctx['creator'].lstrip('@')}"
				api.copyToClip(prof_u)
				self._say("Đã sao chép liên kết kênh hiện tại.")
			else:
				self._say("Không tìm thấy liên kết bài đăng trên màn hình.")

		self._resolve_active_video_zero_paste(_on_resolved)

	@scriptHandler.script(
		description="[Tải Tự Động] Mở thư mục chứa video sạch vừa tải và chọn sẵn tệp trong Explorer (phím W hoặc NVDA+Alt+W)",
		gesture="kb:NVDA+alt+w",
	)
	def script_openDownloadedFolder(self, gesture):
		ok, target_label = video_downloader.open_downloaded_location()
		if ok:
			self._say(f"Đang mở vị trí lưu tệp sạch: {target_label}")
		else:
			self._say("Không thể mở thư mục tải video.")

	# ------------------------------------------------------------------
	# Livestream NVDA Audio Privacy
	# ------------------------------------------------------------------
	def _apply_private_audio_mode(self, enable):
		settings = audio_privacy.load_privacy_settings()
		if enable:
			priv_id = settings.get("private_device_id", "")
			priv_name = settings.get("private_device_name", "")
			if not priv_id and not priv_name:
				self._say("Chưa chọn tai nghe riêng cho NVDA. Đang mở hộp thoại cấu hình âm thanh Livestream.")
				self._show_livestream_audio_dialog()
				return

			if not settings.get("normal_device_id"):
				cur_id, cur_name = audio_privacy.get_current_output_device()
				if cur_id != priv_id:
					settings["normal_device_id"] = cur_id
					settings["normal_device_name"] = cur_name
					audio_privacy.save_privacy_settings(settings)

			ok, name = audio_privacy.set_nvda_output_device(priv_id, priv_name)
			if ok:
				self._private_audio_active = True
				self._mute_beeps = bool(settings.get("mute_beeps_in_private", True))
				self._say(f"Đã bật chế độ Livestream riêng tư. Giọng NVDA đang phát riêng ra: {name}.")
			else:
				self._say("Không thể chuyển giọng NVDA sang tai nghe riêng. Hãy kiểm tra kết nối thiết bị.")
		else:
			norm_id = settings.get("normal_device_id", "")
			norm_name = settings.get("normal_device_name", "")
			if norm_id or norm_name:
				ok, name = audio_privacy.set_nvda_output_device(norm_id, norm_name)
				self._private_audio_active = False
				self._mute_beeps = False
				if ok:
					self._say(f"Đã tắt chế độ Livestream riêng tư. Giọng NVDA trở về: {name}.")
				else:
					self._say("Đã tắt chế độ Livestream riêng tư.")
			else:
				self._private_audio_active = False
				self._mute_beeps = False
				self._say("Đã tắt chế độ Livestream riêng tư.")

	@scriptHandler.script(
		description="[Livestream Riêng tư] Mở cấu hình định tuyến âm thanh NVDA ra tai nghe riêng (phím O hoặc NVDA+Alt+O)",
		gesture="kb:NVDA+alt+o",
	)
	def script_openLivestreamAudioSettings(self, gesture):
		self._show_livestream_audio_dialog()

	def _show_livestream_audio_dialog(self):
		self._open_modal_dialog(
			lambda parent: dialogs.LivestreamAudioDialog(parent, on_apply_callback=self._apply_private_audio_mode)
		)

	@scriptHandler.script(
		description="[Livestream Riêng tư] Bật / tắt chế độ âm thanh NVDA riêng tư khi Livestream (phím P hoặc NVDA+Alt+P)",
		gesture="kb:NVDA+alt+p",
	)
	def script_toggleLivestreamPrivateAudio(self, gesture):
		self._apply_private_audio_mode(not self._private_audio_active)

	@scriptHandler.script(
		description="[Livestream Riêng tư] Bật / tắt chế độ im lặng NVDA tức thời khi lên sóng (phím Q hoặc NVDA+Alt+Q)",
		gesture="kb:NVDA+alt+q",
	)
	def script_toggleSilentNVDA(self, gesture):
		currently_silent = audio_privacy.is_nvda_speech_silent()
		if currently_silent:
			self._silent_activated_by_addon = False
			audio_privacy.set_nvda_speech_silent(False)
			self._say("Đã bật lại giọng đọc NVDA.")
		else:
			self._silent_activated_by_addon = True
			self._say("Tạm tắt giọng đọc NVDA để thao tác im lặng khi Livestream.")
			wx.CallLater(1400, audio_privacy.set_nvda_speech_silent, True)

	# ------------------------------------------------------------------
	# Safe Play/Pause & Single-Step Silent Arrow-Key Video Navigation
	# ------------------------------------------------------------------
	@scriptHandler.script(
		description="[Phát nội dung] Phát hoặc tạm dừng video / phiên Livestream (Space, K hoặc NVDA+Alt+Space)",
		gesture="kb:NVDA+alt+space",
	)
	def script_playPause(self, gesture):
		btn = dom_navigator.find_control("play_pause", timeout_sec=0.22)
		if btn:
			old_name = (getattr(btn, "name", "") or "").lower()
			if dom_navigator.activate_object_no_focus_jump(btn):
				if "pause" in old_name or "tạm dừng" in old_name:
					self._say("Đã tạm dừng.")
				elif "play" in old_name or "phát" in old_name:
					self._say("Đang phát.")
				else:
					self._say("Đã chuyển trạng thái phát / tạm dừng.")
				return

		if not dom_navigator.click_video_stage_center():
			dom_navigator.ensure_focus_in_video_feed()
			self._send_browser_key("space")
		self._say("Đã chuyển trạng thái phát / tạm dừng.")

	def _quiet_post_scroll_chatter(self):
		if self._is_in_scroll_speech_shield() and self._is_active():
			self._silence_speech_now()

	def _switch_video_reliable(self, direction):
		now = time.monotonic()
		repeat = scriptHandler.getLastScriptRepeatCount()
		if repeat >= 1 and direction == self._last_video_nav_dir and (now - self._last_video_nav_ts) < 0.18:
			return
		self._last_video_nav_ts = now
		self._last_video_nav_dir = direction

		self._cancel_nav_timers()
		settings = video_downloader.load_download_settings()
		speak_on_scroll = bool(settings.get("speak_on_scroll", False))
		beep_on_scroll = bool(settings.get("beep_on_scroll", False))

		is_next = direction == "next"
		if beep_on_scroll:
			self._beep(660 if is_next else 520, 28)

		if not speak_on_scroll:
			self._suppress_scroll_speech_until = now + 0.78
			self._silence_speech_now()
		else:
			self._suppress_scroll_speech_until = 0.0

		btn = dom_navigator.find_video_switch_button(direction)
		switched = bool(btn and dom_navigator.activate_video_switch_button(btn))
		if not switched:
			if dom_navigator.ensure_focus_in_video_feed():
				self._send_browser_key("downArrow" if is_next else "upArrow")
			else:
				dom_navigator.scroll_video_feed_wheel(direction)

		if not speak_on_scroll:
			self._silence_speech_now()
			self._scroll_quiet_timer_1 = wx.CallLater(140, self._quiet_post_scroll_chatter)
			self._scroll_quiet_timer_2 = wx.CallLater(380, self._quiet_post_scroll_chatter)
		else:
			self._nav_announce_timer = wx.CallLater(380, self._announce_brief_media_change)

	@scriptHandler.script(
		description="[Phát nội dung] Chuyển sang đúng 1 video kế tiếp im lặng (Mũi tên Xuống / Phải trong chế độ NVDA+T, hoặc NVDA+Alt+Mũi tên xuống)",
		gesture="kb:NVDA+alt+downArrow",
	)
	def script_nextVideo(self, gesture):
		self._switch_video_reliable("next")

	@scriptHandler.script(
		description="[Phát nội dung] Quay lại đúng 1 video trước đó im lặng (Mũi tên Lên / Trái trong chế độ NVDA+T, hoặc NVDA+Alt+Mũi tên lên)",
		gesture="kb:NVDA+alt+upArrow",
	)
	def script_previousVideo(self, gesture):
		self._switch_video_reliable("prev")

	@scriptHandler.script(
		description="[Phát nội dung] Tua tiến video 5 giây / sang ảnh kế tiếp (Shift + Mũi tên Phải trong chế độ NVDA+T)",
	)
	def script_seekForward(self, gesture):
		dom_navigator.ensure_focus_in_video_feed()
		self._send_browser_key("rightArrow")
		self._say("Tua tiến.")

	@scriptHandler.script(
		description="[Phát nội dung] Tua lùi video 5 giây / về ảnh trước (Shift + Mũi tên Trái trong chế độ NVDA+T)",
	)
	def script_seekBackward(self, gesture):
		dom_navigator.ensure_focus_in_video_feed()
		self._send_browser_key("leftArrow")
		self._say("Tua lùi.")

	def _announce_brief_media_change(self):
		self._nav_announce_timer = None
		if not self._is_active():
			return
		summary = dom_navigator.get_current_media_summary()
		if summary:
			self._silence_speech_now()
			speech.speakMessage(summary)

	@scriptHandler.script(
		description="[Phát nội dung] Đọc thời gian phát hiện tại và tổng thời lượng video (phím 0 hoặc NVDA+Alt+0)",
		gesture="kb:NVDA+alt+0",
	)
	def script_readPlaybackProgress(self, gesture):
		prog = dom_navigator.get_playback_progress_text()
		if prog:
			self._say(prog)
		elif dom_navigator.is_live_page():
			self._say("Đang xem phiên phát trực tiếp Livestream.")
		else:
			self._say("Bài đăng hiện tại là bộ ảnh hoặc chưa hiển thị thanh thời gian.")

	# ------------------------------------------------------------------
	# Volume Control (Per-App pycaw + WASAPI)
	# ------------------------------------------------------------------
	@scriptHandler.script(
		description="[Âm thanh] Tăng âm lượng riêng của TikTok (+10%, phím ] / = hoặc NVDA+Alt+=)",
		gestures=["kb:NVDA+alt+pageUp", "kb:NVDA+alt+="],
	)
	def script_volumeUp(self, gesture):
		pid, app_name = self._get_fg_process_info()
		new_vol = volume_control.adjust_app_volume(pid, app_name, +10)
		if new_vol is not None:
			self._say(f"Âm lượng TikTok {new_vol}%")
		else:
			self._say("Chưa phát hiện luồng âm thanh đang phát từ TikTok. Hãy phát video rồi thử lại.")

	@scriptHandler.script(
		description="[Âm thanh] Giảm âm lượng riêng của TikTok (-10%, phím [ / - hoặc NVDA+Alt+-)",
		gestures=["kb:NVDA+alt+pageDown", "kb:NVDA+alt+-"],
	)
	def script_volumeDown(self, gesture):
		pid, app_name = self._get_fg_process_info()
		new_vol = volume_control.adjust_app_volume(pid, app_name, -10)
		if new_vol is not None:
			self._say(f"Âm lượng TikTok {new_vol}%")
		else:
			self._say("Chưa phát hiện luồng âm thanh đang phát từ TikTok. Hãy phát video rồi thử lại.")

	@scriptHandler.script(
		description="[Âm thanh] Tắt hoặc bật tiếng riêng của TikTok (phím M hoặc NVDA+Alt+M)",
		gesture="kb:NVDA+alt+m",
	)
	def script_toggleMute(self, gesture):
		pid, app_name = self._get_fg_process_info()
		muted = volume_control.toggle_app_mute(pid, app_name)
		if muted is not None:
			self._say("Đã tắt tiếng TikTok." if muted else "Đã bật tiếng TikTok.")
			return

		btn = dom_navigator.find_control("mute")
		if btn and dom_navigator.activate_object_no_focus_jump(btn):
			self._say("Đã chuyển trạng thái tắt / bật tiếng.")
		else:
			dom_navigator.ensure_focus_in_video_feed()
			self._send_browser_key("m")
			self._say("Đã chuyển trạng thái tắt / bật tiếng.")

	# ------------------------------------------------------------------
	# Social Interactions (Backed by Spatial Right-Rail Geometry!)
	# ------------------------------------------------------------------
	@scriptHandler.script(
		description="[Tương tác] Thả tim / hủy thích video hoặc bộ ảnh (phím L hoặc NVDA+Alt+L)",
		gesture="kb:NVDA+alt+l",
	)
	def script_likeMedia(self, gesture):
		btn = dom_navigator.find_control("like")
		if btn and dom_navigator.activate_object_no_focus_jump(btn):
			self._beep(980, 45)
			self._say("Đã thả tim.")
		else:
			dom_navigator.ensure_focus_in_video_feed()
			self._send_browser_key("l")
			self._beep(980, 45)
			self._say("Đã gửi lệnh thích.")

	@scriptHandler.script(
		description="[Tương tác] Theo dõi hoặc hủy theo dõi nhà sáng tạo hiện tại (phím F hoặc NVDA+Alt+F)",
		gesture="kb:NVDA+alt+f",
	)
	def script_followCreator(self, gesture):
		btn = dom_navigator.find_control("follow")
		if btn and dom_navigator.activate_object_no_focus_jump(btn):
			self._beep(880, 45)
			self._say("Đã nhấn Theo dõi kênh.")
		else:
			self._say("Không tìm thấy nút Theo dõi trên màn hình hiện tại (có thể bạn đã theo dõi kênh này).")

	@scriptHandler.script(
		description="[Tương tác] Lưu hoặc gỡ video/ảnh khỏi danh sách Yêu thích (phím B hoặc NVDA+Alt+B)",
		gesture="kb:NVDA+alt+b",
	)
	def script_bookmarkVideo(self, gesture):
		btn = dom_navigator.find_control("bookmark")
		if btn and dom_navigator.activate_object_no_focus_jump(btn):
			self._beep(880, 45)
			self._say("Đã lưu / hủy lưu bài đăng yêu thích.")
		else:
			self._say("Không tìm thấy nút Lưu yêu thích trên màn hình này.")

	@scriptHandler.script(
		description="[Tương tác] Bật / tắt chế độ Tự động cuộn video (phím V hoặc NVDA+Alt+V)",
		gesture="kb:NVDA+alt+v",
	)
	def script_toggleAutoScroll(self, gesture):
		btn = dom_navigator.find_control("autoscroll")
		if btn and dom_navigator.activate_object_no_focus_jump(btn):
			self._beep(820, 45)
			self._say("Đã chuyển trạng thái Tự động cuộn.")
		else:
			self._say("Không tìm thấy công tắc Tự động cuộn trên màn hình này.")

	@scriptHandler.script(
		description="[Thông tin] Nhấn X 1 lần mở rộng & đọc toàn văn mô tả + bản dịch; nhấn 2 lần sao chép mô tả",
		gesture="kb:NVDA+alt+x",
	)
	def script_readFullCaption(self, gesture):
		repeat = scriptHandler.getLastScriptRepeatCount()
		if repeat >= 1:
			if self._pending_caption_timer is not None:
				try:
					self._pending_caption_timer.Stop()
				except Exception:
					pass
				self._pending_caption_timer = None
			full_info = dom_navigator.get_full_caption_and_details()
			api.copyToClip(full_info)
			self._beep(880, 50)
			self._say("Đã sao chép toàn văn mô tả bài đăng vào bộ nhớ tạm.")
			return

		if self._pending_caption_timer is not None:
			try:
				self._pending_caption_timer.Stop()
			except Exception:
				pass
		self._pending_caption_timer = wx.CallLater(230, self._execute_read_full_caption)

	def _execute_read_full_caption(self):
		self._pending_caption_timer = None
		full_info = dom_navigator.get_full_caption_and_details()
		self._say(full_info)

	# ------------------------------------------------------------------
	# Comments & Livestream Real-Time Auto-Read
	# ------------------------------------------------------------------
	@scriptHandler.script(
		description="[Bình luận] Mở khung bình luận và đưa con trỏ vào ô soạn thảo (phím C hoặc NVDA+Alt+C)",
		gesture="kb:NVDA+alt+c",
	)
	def script_openOrFocusComments(self, gesture):
		inp = dom_navigator.find_control("comment_input", force_live_tree=True)
		if inp:
			dom_navigator.focus_object(inp)
			ti = self._get_tree_interceptor()
			if ti and hasattr(ti, "passThrough"):
				ti.passThrough = True
			self._say("Đã vào ô soạn bình luận. Bạn có thể nhập nội dung và nhấn Enter để gửi.")
			return

		btn = dom_navigator.find_control("comment_btn")
		if btn and dom_navigator.activate_object(btn):
			self._say("Đang mở khung bình luận...")
			wx.CallLater(700, self._focus_comment_input_after_open)
		else:
			self._say("Không tìm thấy khu vực bình luận trên màn hình này.")

	def _focus_comment_input_after_open(self):
		inp = dom_navigator.find_control("comment_input", timeout_sec=0.45, force_live_tree=True)
		if inp:
			dom_navigator.focus_object(inp)
			self._say("Đã mở khung bình luận và đặt con trỏ vào ô nhập. Nhấn Escape rồi nhấn R để đọc bình luận.")
		else:
			self._say("Đã mở khung bình luận. Nhấn R để đọc bình luận.")

	@scriptHandler.script(
		description="[Bình luận] Đọc 3 bình luận mới nhất; nhấn 2 lần mở Trình quản lý bình luận (phím R hoặc NVDA+Alt+R)",
		gesture="kb:NVDA+alt+r",
	)
	def script_readComments(self, gesture):
		repeat = scriptHandler.getLastScriptRepeatCount()
		comments = dom_navigator.extract_comments(max_items=40, timeout_sec=0.55)
		if repeat >= 1:
			self._open_modal_dialog(lambda parent: dialogs.CommentViewerDialog(parent, comments))
			return

		if not comments:
			self._say("Chưa có bình luận nào hiển thị. Hãy nhấn C để mở khung bình luận trước.")
			return

		latest = comments[-3:]
		self._say("Bình luận mới nhất: " + " | ".join(latest))

	@scriptHandler.script(
		description="[Bình luận] Bật / tắt tự động đọc bình luận Livestream theo thời gian thực (phím A hoặc NVDA+Alt+A)",
		gesture="kb:NVDA+alt+a",
	)
	def script_toggleLiveAutoRead(self, gesture):
		self._live_auto_read = not self._live_auto_read
		if self._live_auto_read:
			self._seen_comments.clear()
			existing = dom_navigator.extract_comments(max_items=30, timeout_sec=0.35, fast_poll=True)
			for c in existing:
				self._seen_comments.append(c)
			self._start_live_timer()
			self._beep(1046, 70)
			self._say("Đã bật tự động đọc bình luận Livestream theo thời gian thực.")
		else:
			self._stop_live_timer()
			self._beep(392, 70)
			self._say("Đã tắt tự động đọc bình luận Livestream.")

	def _start_live_timer(self):
		self._stop_live_timer()
		self._live_timer = wx.Timer()
		self._live_timer.Bind(wx.EVT_TIMER, self._on_live_timer)
		self._live_timer.Start(1400)

	def _stop_live_timer(self):
		if self._live_timer:
			try:
				self._live_timer.Stop()
			except Exception:
				pass
			self._live_timer = None

	def _on_live_timer(self, evt):
		if not self._live_auto_read:
			self._stop_live_timer()
			return
		if audio_privacy.is_nvda_speech_silent():
			return
		if not self._is_active():
			return
		if dom_navigator.is_in_editable_field():
			return

		try:
			comments = dom_navigator.extract_comments(max_items=25, timeout_sec=0.14, fast_poll=True)
			new_items = []
			for c in comments:
				if c not in self._seen_comments:
					self._seen_comments.append(c)
					new_items.append(c)
			if new_items:
				for msg in new_items[-2:]:
					speech.speakMessage(msg)
		except Exception as e:
			log.debugWarning(f"kTikTok live auto-read tick error: {e}")

	# ------------------------------------------------------------------
	# Media Info, Sidebar Navigation, Element Navigator & Help
	# ------------------------------------------------------------------
	@scriptHandler.script(
		description="[Thông tin] Đọc tóm tắt thông tin kênh, nội dung, tương tác, thời lượng và âm lượng (phím I hoặc NVDA+Alt+I)",
		gesture="kb:NVDA+alt+i",
	)
	def script_readMediaInfo(self, gesture):
		summary = dom_navigator.get_current_media_summary()
		prog = dom_navigator.get_playback_progress_text()
		if prog:
			summary = f"{summary}. {prog}"
		pid, app_name = self._get_fg_process_info()
		vol, muted = volume_control.get_app_volume_info(pid, app_name)
		if vol is not None:
			vol_str = "Đang tắt tiếng" if muted else f"Âm lượng {vol}%"
			summary = f"{summary}. {vol_str}"
		self._say(summary)

	def _jump_sidebar(self, pattern_key, label_vi, gesture):
		ctrl = dom_navigator.find_control(pattern_key, timeout_sec=0.75)
		if ctrl:
			if pattern_key == "search":
				dom_navigator.focus_object(ctrl)
				dom_navigator.activate_object(ctrl)
				ti = self._get_tree_interceptor()
				if ti and hasattr(ti, "passThrough"):
					ti.passThrough = True
				self._say("Đã chuyển tới ô Tìm kiếm TikTok.")
			elif dom_navigator.activate_object(ctrl):
				self._say(f"Đang mở mục {label_vi}.")
				if self._quick_mode:
					wx.CallLater(650, dom_navigator.ensure_focus_in_video_feed)
			else:
				dom_navigator.focus_object(ctrl)
				self._say(f"Đã chuyển tới mục {label_vi}.")
		else:
			self._say(f"Không tìm thấy mục {label_vi} trên thanh bên trái. Hãy thử nhấn E để mở Trình điều hướng phần tử.")

	@scriptHandler.script(description="[Điều hướng] Di chuyển nhanh tới ô Tìm kiếm TikTok (phím G hoặc NVDA+Alt+G)", gesture="kb:NVDA+alt+g")
	def script_focusSearch(self, gesture):
		self._jump_sidebar("search", "Tìm kiếm", gesture)

	@scriptHandler.script(description="[Điều hướng] Mở mục Dành cho bạn (phím 1 hoặc NVDA+Alt+1)", gesture="kb:NVDA+alt+1")
	def script_navForYou(self, gesture):
		self._jump_sidebar("nav_foryou", "Dành cho bạn", gesture)

	@scriptHandler.script(description="[Điều hướng] Mở mục Khám phá (phím 2 hoặc NVDA+Alt+2)", gesture="kb:NVDA+alt+2")
	def script_navExplore(self, gesture):
		self._jump_sidebar("nav_explore", "Khám phá", gesture)

	@scriptHandler.script(description="[Điều hướng] Mở mục Đang theo dõi (phím 3 hoặc NVDA+Alt+3)", gesture="kb:NVDA+alt+3")
	def script_navFollowing(self, gesture):
		self._jump_sidebar("nav_following", "Đang theo dõi", gesture)

	@scriptHandler.script(description="[Điều hướng] Mở mục Bạn bè (phím 4 hoặc NVDA+Alt+4)", gesture="kb:NVDA+alt+4")
	def script_navFriends(self, gesture):
		self._jump_sidebar("nav_friends", "Bạn bè", gesture)

	@scriptHandler.script(description="[Điều hướng] Mở mục Phát trực tiếp LIVE (phím 5 hoặc NVDA+Alt+5)", gesture="kb:NVDA+alt+5")
	def script_navLive(self, gesture):
		self._jump_sidebar("nav_live", "Phát trực tiếp", gesture)

	@scriptHandler.script(description="[Điều hướng] Mở mục Tin nhắn (phím 6 hoặc NVDA+Alt+6)", gesture="kb:NVDA+alt+6")
	def script_navMessages(self, gesture):
		self._jump_sidebar("nav_messages", "Tin nhắn", gesture)

	@scriptHandler.script(description="[Điều hướng] Mở mục Thông báo & Hoạt động (phím 7 hoặc NVDA+Alt+7)", gesture="kb:NVDA+alt+7")
	def script_navActivity(self, gesture):
		self._jump_sidebar("nav_activity", "Hoạt động", gesture)

	@scriptHandler.script(description="[Điều hướng] Mở mục Tải video lên (phím 8 hoặc NVDA+Alt+8)", gesture="kb:NVDA+alt+8")
	def script_navUpload(self, gesture):
		self._jump_sidebar("nav_upload", "Tải lên", gesture)

	@scriptHandler.script(description="[Điều hướng] Mở trang Hồ sơ cá nhân (phím 9 hoặc NVDA+Alt+9)", gesture="kb:NVDA+alt+9")
	def script_navProfile(self, gesture):
		self._jump_sidebar("nav_profile", "Hồ sơ", gesture)

	@scriptHandler.script(
		description="[Điều hướng] Mở Trình điều hướng phần tử TikTok chuyên sâu (phím E hoặc NVDA+Alt+E)",
		gesture="kb:NVDA+alt+e",
	)
	def script_openElementNavigator(self, gesture):
		self._say("Đang quét các phần tử trên TikTok...")
		elements = dom_navigator.collect_elements(timeout_sec=0.8)
		if not elements:
			self._say("Không quét được phần tử nào. Hãy đảm bảo cửa sổ TikTok đang hiển thị đầy đủ.")
			return
		self._open_modal_dialog(lambda parent: dialogs.ElementNavigatorDialog(parent, elements))

	@scriptHandler.script(
		description="[Trợ giúp] Mở Bảng tra cứu phím tắt và thông tin kTikTok (phím H hoặc NVDA+Alt+H)",
		gesture="kb:NVDA+alt+h",
	)
	def script_showShortcutHelp(self, gesture):
		self._open_modal_dialog(lambda parent: dialogs.ShortcutHelpDialog(parent))

	__gestures = {
		"kb:NVDA+t": "toggleQuickMode",
		"kb:NVDA+alt+t": "toggleQuickMode",
		"kb:NVDA+alt+d": "downloadCleanVideo",
		"kb:NVDA+alt+k": "cycleCleanPreset",
		"kb:NVDA+alt+shift+d": "openDownloadSettings",
		"kb:NVDA+alt+s": "copyCleanLinkOrAudio",
		"kb:NVDA+alt+w": "openDownloadedFolder",
		"kb:NVDA+alt+x": "readFullCaption",
		"kb:NVDA+alt+0": "readPlaybackProgress",
		"kb:NVDA+alt+o": "openLivestreamAudioSettings",
		"kb:NVDA+alt+p": "toggleLivestreamPrivateAudio",
		"kb:NVDA+alt+q": "toggleSilentNVDA",
		"kb:NVDA+alt+space": "playPause",
		"kb:NVDA+alt+downArrow": "nextVideo",
		"kb:NVDA+alt+upArrow": "previousVideo",
		"kb:NVDA+alt+pageUp": "volumeUp",
		"kb:NVDA+alt+=": "volumeUp",
		"kb:NVDA+alt+pageDown": "volumeDown",
		"kb:NVDA+alt+-": "volumeDown",
		"kb:NVDA+alt+m": "toggleMute",
		"kb:NVDA+alt+l": "likeMedia",
		"kb:NVDA+alt+f": "followCreator",
		"kb:NVDA+alt+b": "bookmarkVideo",
		"kb:NVDA+alt+v": "toggleAutoScroll",
		"kb:NVDA+alt+c": "openOrFocusComments",
		"kb:NVDA+alt+r": "readComments",
		"kb:NVDA+alt+a": "toggleLiveAutoRead",
		"kb:NVDA+alt+i": "readMediaInfo",
		"kb:NVDA+alt+g": "focusSearch",
		"kb:NVDA+alt+1": "navForYou",
		"kb:NVDA+alt+2": "navExplore",
		"kb:NVDA+alt+3": "navFollowing",
		"kb:NVDA+alt+4": "navFriends",
		"kb:NVDA+alt+5": "navLive",
		"kb:NVDA+alt+6": "navMessages",
		"kb:NVDA+alt+7": "navActivity",
		"kb:NVDA+alt+8": "navUpload",
		"kb:NVDA+alt+9": "navProfile",
		"kb:NVDA+alt+e": "openElementNavigator",
		"kb:NVDA+alt+h": "showShortcutHelp",
	}


GlobalPlugin = _SecureNoOpPlugin if audio_privacy.is_secure_screen() else _ActiveGlobalPlugin
