# -*- coding: utf-8 -*-
# kTikTok v3.3.0 - Windows Core Audio (pycaw + WASAPI 32/64-bit Safe) Per-App Volume Controller
# Người sáng lập (Founder): Nguyễn Văn Khang (KIT Technology)
# Adjusts TikTok / Browser / PWA / LIVE Studio audio session volume independently
# without changing NVDA's own speech or tone volume.

import ctypes
from ctypes import POINTER, byref, c_float, c_int, c_void_p, create_unicode_buffer
from logHandler import log

try:
	from pycaw.pycaw import AudioUtilities as _PycawAudioUtilities
	HAS_PYCAW = True
except Exception:
	_PycawAudioUtilities = None
	HAS_PYCAW = False

try:
	import comtypes
	from comtypes import COMMETHOD, GUID, IUnknown
	from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR, LPWSTR
	HAS_COMTYPES = True
except Exception as e:
	log.warning(f"kTikTok volume_control: comtypes unavailable: {e}")
	HAS_COMTYPES = False
	DWORD = ctypes.c_ulong
	BOOL = ctypes.c_int
	HANDLE = ctypes.c_void_p
	LPWSTR = ctypes.c_wchar_p
	LPCWSTR = ctypes.c_wchar_p


PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
S_OK = 0

try:
	_kernel32 = ctypes.windll.kernel32
	_OpenProcess = _kernel32.OpenProcess
	_OpenProcess.argtypes = [DWORD, BOOL, DWORD]
	_OpenProcess.restype = HANDLE

	_QueryFullProcessImageNameW = _kernel32.QueryFullProcessImageNameW
	_QueryFullProcessImageNameW.argtypes = [HANDLE, DWORD, LPWSTR, POINTER(DWORD)]
	_QueryFullProcessImageNameW.restype = BOOL

	_CloseHandle = _kernel32.CloseHandle
	_CloseHandle.argtypes = [HANDLE]
	_CloseHandle.restype = BOOL
except Exception:
	_kernel32 = None


if HAS_COMTYPES:
	CLSID_MMDeviceEnumerator = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
	IID_IMMDeviceEnumerator = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
	IID_IMMDevice = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
	IID_IAudioSessionManager = GUID("{BFA971F1-4D5E-40BB-935E-967039BFBEE4}")
	IID_IAudioSessionManager2 = GUID("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
	IID_IAudioSessionEnumerator = GUID("{E2F5BB11-0570-40CA-ACDD-3AA01277DDE8}")
	IID_IAudioSessionControl = GUID("{F4B1A599-7266-4319-A8CA-E70ACB11E8CD}")
	IID_IAudioSessionControl2 = GUID("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
	IID_ISimpleAudioVolume = GUID("{87CE5498-68D6-44E5-9215-6DA47EF883D8}")

	EDataFlow_eRender = 0
	ERole_eMultimedia = 1
	CLSCTX_ALL = 23
	AudioSessionStateActive = 1

	class ISimpleAudioVolume(IUnknown):
		_iid_ = IID_ISimpleAudioVolume
		_methods_ = [
			COMMETHOD([], ctypes.HRESULT, "SetMasterVolume",
				(["in"], c_float, "fLevel"),
				(["in"], POINTER(GUID), "EventContext")),
			COMMETHOD([], ctypes.HRESULT, "GetMasterVolume",
				(["out"], POINTER(c_float), "pfLevel")),
			COMMETHOD([], ctypes.HRESULT, "SetMute",
				(["in"], BOOL, "bMute"),
				(["in"], POINTER(GUID), "EventContext")),
			COMMETHOD([], ctypes.HRESULT, "GetMute",
				(["out"], POINTER(BOOL), "pbMute")),
		]

	class IAudioSessionControl(IUnknown):
		_iid_ = IID_IAudioSessionControl
		_methods_ = [
			COMMETHOD([], ctypes.HRESULT, "GetState", (["out"], POINTER(c_int), "pRetVal")),
			COMMETHOD([], ctypes.HRESULT, "GetDisplayName", (["out"], POINTER(LPWSTR), "pRetVal")),
			COMMETHOD([], ctypes.HRESULT, "SetDisplayName", (["in"], LPCWSTR, "Value"), (["in"], POINTER(GUID), "EventContext")),
			COMMETHOD([], ctypes.HRESULT, "GetIconPath", (["out"], POINTER(LPWSTR), "pRetVal")),
			COMMETHOD([], ctypes.HRESULT, "SetIconPath", (["in"], LPCWSTR, "Value"), (["in"], POINTER(GUID), "EventContext")),
			COMMETHOD([], ctypes.HRESULT, "GetGroupingParam", (["out"], POINTER(GUID), "pRetVal")),
			COMMETHOD([], ctypes.HRESULT, "SetGroupingParam", (["in"], POINTER(GUID), "Override"), (["in"], POINTER(GUID), "EventContext")),
			COMMETHOD([], ctypes.HRESULT, "RegisterAudioSessionNotification", (["in"], c_void_p, "NewNotifications")),
			COMMETHOD([], ctypes.HRESULT, "UnregisterAudioSessionNotification", (["in"], c_void_p, "NewNotifications")),
		]

	class IAudioSessionControl2(IAudioSessionControl):
		_iid_ = IID_IAudioSessionControl2
		_methods_ = [
			COMMETHOD([], ctypes.HRESULT, "GetSessionIdentifier", (["out"], POINTER(LPWSTR), "pRetVal")),
			COMMETHOD([], ctypes.HRESULT, "GetSessionInstanceIdentifier", (["out"], POINTER(LPWSTR), "pRetVal")),
			COMMETHOD([], ctypes.HRESULT, "GetProcessId", (["out"], POINTER(DWORD), "pRetVal")),
			COMMETHOD([], ctypes.HRESULT, "IsSystemSoundsSession"),
			COMMETHOD([], ctypes.HRESULT, "SetDuckingPreference", (["in"], BOOL, "optOut")),
		]

	class IAudioSessionEnumerator(IUnknown):
		_iid_ = IID_IAudioSessionEnumerator
		_methods_ = [
			COMMETHOD([], ctypes.HRESULT, "GetCount", (["out"], POINTER(c_int), "SessionCount")),
			COMMETHOD([], ctypes.HRESULT, "GetSession", (["in"], c_int, "SessionCount"), (["out"], POINTER(POINTER(IAudioSessionControl)), "Session")),
		]

	class IAudioSessionManager(IUnknown):
		_iid_ = IID_IAudioSessionManager
		_methods_ = [
			COMMETHOD([], ctypes.HRESULT, "GetAudioSessionControl",
				(["in"], POINTER(GUID), "AudioSessionGuid"),
				(["in"], DWORD, "StreamFlags"),
				(["out"], POINTER(POINTER(IAudioSessionControl)), "SessionControl")),
			COMMETHOD([], ctypes.HRESULT, "GetSimpleAudioVolume",
				(["in"], POINTER(GUID), "AudioSessionGuid"),
				(["in"], DWORD, "StreamFlags"),
				(["out"], POINTER(POINTER(ISimpleAudioVolume)), "AudioVolume")),
		]

	class IAudioSessionManager2(IAudioSessionManager):
		_iid_ = IID_IAudioSessionManager2
		_methods_ = [
			COMMETHOD([], ctypes.HRESULT, "GetSessionEnumerator", (["out"], POINTER(POINTER(IAudioSessionEnumerator)), "SessionEnum")),
			COMMETHOD([], ctypes.HRESULT, "RegisterSessionNotification", (["in"], c_void_p, "SessionNotification")),
			COMMETHOD([], ctypes.HRESULT, "UnregisterSessionNotification", (["in"], c_void_p, "SessionNotification")),
			COMMETHOD([], ctypes.HRESULT, "RegisterDuckNotification", (["in"], LPCWSTR, "sessionID"), (["in"], c_void_p, "duckNotification")),
			COMMETHOD([], ctypes.HRESULT, "UnregisterDuckNotification", (["in"], c_void_p, "duckNotification")),
		]

	class IMMDevice(IUnknown):
		_iid_ = IID_IMMDevice
		_methods_ = [
			COMMETHOD([], ctypes.HRESULT, "Activate",
				(["in"], POINTER(GUID), "iid"),
				(["in"], DWORD, "dwClsCtx"),
				(["in"], c_void_p, "pActivationParams"),
				(["out"], POINTER(POINTER(IUnknown)), "ppInterface")),
			COMMETHOD([], ctypes.HRESULT, "OpenPropertyStore", (["in"], DWORD, "stgmAccess"), (["out"], POINTER(c_void_p), "ppProperties")),
			COMMETHOD([], ctypes.HRESULT, "GetId", (["out"], POINTER(LPWSTR), "ppstrId")),
			COMMETHOD([], ctypes.HRESULT, "GetState", (["out"], POINTER(DWORD), "pdwState")),
		]

	class IMMDeviceEnumerator(IUnknown):
		_iid_ = IID_IMMDeviceEnumerator
		_methods_ = [
			COMMETHOD([], ctypes.HRESULT, "EnumAudioEndpoints", (["in"], c_int, "dataFlow"), (["in"], DWORD, "dwStateMask"), (["out"], POINTER(c_void_p), "ppDevices")),
			COMMETHOD([], ctypes.HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int, "dataFlow"), (["in"], c_int, "role"), (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint")),
			COMMETHOD([], ctypes.HRESULT, "GetDevice", (["in"], LPCWSTR, "pwstrId"), (["out"], POINTER(POINTER(IMMDevice)), "ppDevice")),
			COMMETHOD([], ctypes.HRESULT, "RegisterEndpointNotificationCallback", (["in"], c_void_p, "pClient")),
			COMMETHOD([], ctypes.HRESULT, "UnregisterEndpointNotificationCallback", (["in"], c_void_p, "pClient")),
		]


def _get_process_name(pid):
	if not pid or _kernel32 is None:
		return ""
	try:
		handle = _OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
	except Exception:
		handle = None
	if not handle:
		return ""
	try:
		buf_len = DWORD(512)
		buf = create_unicode_buffer(512)
		if _QueryFullProcessImageNameW(handle, 0, buf, byref(buf_len)):
			path = buf.value or ""
			return path.rsplit("\\", 1)[-1].lower()
	except Exception:
		pass
	finally:
		try:
			_CloseHandle(handle)
		except Exception:
			pass
	return ""


def _build_acceptable_exes(target_exe):
	acceptable = set()
	if not target_exe:
		return acceptable
	t = target_exe.lower().strip()
	if not t.endswith(".exe"):
		t = f"{t}.exe"
	acceptable.add(t)

	if "msedge" in t:
		acceptable.update({"msedge.exe", "msedgewebview2.exe", "msedge_proxy.exe"})
	elif "chrome" in t:
		acceptable.update({"chrome.exe", "chrome_proxy.exe"})
	elif t in ("coccoc.exe", "browser.exe"):
		acceptable.update({"browser.exe", "coccoc.exe"})
	elif "firefox" in t:
		acceptable.update({"firefox.exe", "plugin-container.exe"})
	elif "brave" in t:
		acceptable.update({"brave.exe"})
	elif "opera" in t:
		acceptable.update({"opera.exe"})
	elif "vivaldi" in t:
		acceptable.update({"vivaldi.exe"})
	elif "arc" in t:
		acceptable.update({"arc.exe"})
	elif "zen" in t:
		acceptable.update({"zen.exe"})
	elif "tiktok" in t or "livestudio" in t:
		acceptable.update({
			"tiktok.exe",
			"tiktok live studio.exe",
			"livestudio.exe",
			"msedgewebview2.exe",
			"electron.exe",
		})
	return acceptable


class _VolumeSessionAdapter:
	def __init__(self, raw_vol, is_pycaw=False):
		self._vol = raw_vol
		self._is_pycaw = is_pycaw

	def get_volume(self):
		return float(self._vol.GetMasterVolume())

	def set_volume(self, level):
		if self._is_pycaw:
			self._vol.SetMasterVolume(float(level), None)
		else:
			self._vol.SetMasterVolume(c_float(level), None)

	def get_mute(self):
		return bool(self._vol.GetMute())

	def set_mute(self, mute):
		self._vol.SetMute(bool(mute), None)


def _rank_candidates(exact_active, active_name_matches, exact_inactive, any_name_matches):
	if exact_active:
		return exact_active
	if active_name_matches:
		return active_name_matches
	if exact_inactive:
		return exact_inactive
	return any_name_matches


def _enumerate_via_pycaw(target_pid, acceptable_exes):
	if not HAS_PYCAW or _PycawAudioUtilities is None:
		return []
	exact_active = []
	exact_inactive = []
	active_name_matches = []
	any_name_matches = []

	try:
		sessions = _PycawAudioUtilities.GetAllSessions()
		for sess in sessions or ():
			try:
				proc = getattr(sess, "Process", None)
				pid = int(getattr(sess, "ProcessId", 0) or (proc.pid if proc else 0) or 0)
				if not pid:
					continue
				exe_name = ""
				if proc is not None:
					try:
						exe_name = (proc.name() or "").lower()
					except Exception:
						exe_name = ""
				if not exe_name:
					exe_name = _get_process_name(pid)
				if not exe_name or "nvda" in exe_name:
					continue

				vol = getattr(sess, "SimpleAudioVolume", None)
				if vol is None:
					continue
				state = int(getattr(sess, "State", 0) or 0)
				adapter = _VolumeSessionAdapter(vol, is_pycaw=True)

				if target_pid and pid == target_pid:
					if state == 1:
						exact_active.append(adapter)
					else:
						exact_inactive.append(adapter)
				elif exe_name in acceptable_exes:
					if state == 1:
						active_name_matches.append(adapter)
					else:
						any_name_matches.append(adapter)
			except Exception:
				continue
	except Exception as e:
		log.debugWarning(f"kTikTok volume_control: pycaw enumeration fallback: {e}")
		return []

	return _rank_candidates(exact_active, active_name_matches, exact_inactive, any_name_matches)


def _get_target_audio_volumes(target_pid, target_app_name=""):
	target_exe = _get_process_name(target_pid)
	if not target_exe and target_app_name:
		name = target_app_name.lower().strip()
		target_exe = name if name.endswith(".exe") else f"{name}.exe"

	acceptable_exes = _build_acceptable_exes(target_exe)

	pycaw_hits = _enumerate_via_pycaw(target_pid, acceptable_exes)
	if pycaw_hits:
		return pycaw_hits

	if not HAS_COMTYPES:
		return []

	exact_active = []
	exact_inactive = []
	active_name_matches = []
	any_name_matches = []

	coinit_done = False
	try:
		try:
			comtypes.CoInitialize()
			coinit_done = True
		except Exception:
			coinit_done = False

		enumerator = comtypes.CoCreateInstance(
			CLSID_MMDeviceEnumerator,
			interface=IMMDeviceEnumerator,
			clsctx=CLSCTX_ALL,
		)
		device = enumerator.GetDefaultAudioEndpoint(EDataFlow_eRender, ERole_eMultimedia)
		unk_ptr = device.Activate(byref(IID_IAudioSessionManager2), CLSCTX_ALL, None)
		session_mgr = unk_ptr.QueryInterface(IAudioSessionManager2)
		session_enum = session_mgr.GetSessionEnumerator()
		count = session_enum.GetCount()

		for i in range(count):
			try:
				ctrl = session_enum.GetSession(i)
				ctrl2 = ctrl.QueryInterface(IAudioSessionControl2)
				try:
					if ctrl2.IsSystemSoundsSession() == S_OK:
						continue
				except Exception:
					pass
				pid = ctrl2.GetProcessId()
				if not pid:
					continue
				exe_name = _get_process_name(pid)
				if not exe_name or "nvda" in exe_name:
					continue

				vol = _VolumeSessionAdapter(ctrl.QueryInterface(ISimpleAudioVolume), is_pycaw=False)
				state = ctrl.GetState()

				if target_pid and pid == target_pid:
					if state == AudioSessionStateActive:
						exact_active.append(vol)
					else:
						exact_inactive.append(vol)
				elif exe_name in acceptable_exes:
					if state == AudioSessionStateActive:
						active_name_matches.append(vol)
					else:
						any_name_matches.append(vol)
			except Exception:
				continue
	except Exception as e:
		log.debugWarning(f"kTikTok volume_control: Failed enumerating sessions: {e}")
		return []
	finally:
		if coinit_done:
			try:
				comtypes.CoUninitialize()
			except Exception:
				pass

	return _rank_candidates(exact_active, active_name_matches, exact_inactive, any_name_matches)


def adjust_app_volume(target_pid, target_app_name, delta_percent):
	vols = _get_target_audio_volumes(target_pid, target_app_name)
	if not vols:
		return None

	try:
		current = vols[0].get_volume()
		new_level = max(0.0, min(1.0, round(current + (delta_percent / 100.0), 2)))
		for vol in vols:
			try:
				vol.set_volume(new_level)
				if new_level > 0.0 and vol.get_mute():
					vol.set_mute(False)
			except Exception:
				pass
		return int(round(new_level * 100))
	except Exception as e:
		log.debugWarning(f"kTikTok volume_control: adjust failed: {e}")
		return None


def toggle_app_mute(target_pid, target_app_name):
	vols = _get_target_audio_volumes(target_pid, target_app_name)
	if not vols:
		return None

	try:
		currently_muted = vols[0].get_mute()
		new_mute = not currently_muted
		for vol in vols:
			try:
				vol.set_mute(new_mute)
			except Exception:
				pass
		return new_mute
	except Exception as e:
		log.debugWarning(f"kTikTok volume_control: toggle_mute failed: {e}")
		return None


def get_app_volume_info(target_pid, target_app_name):
	vols = _get_target_audio_volumes(target_pid, target_app_name)
	if not vols:
		return None, None
	try:
		level = int(round(vols[0].get_volume() * 100))
		muted = vols[0].get_mute()
		return level, muted
	except Exception:
		return None, None
