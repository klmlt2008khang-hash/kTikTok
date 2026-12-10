# -*- coding: utf-8 -*-
# kTikTok v3.3.0 - Livestream Audio Privacy & NVDA Speech Output Router
# Người sáng lập (Founder): Nguyễn Văn Khang (KIT Technology)
# Routes NVDA speech & tones exclusively to a private headset/earphone
# so Livestream viewers hear only TikTok/desktop audio and NEVER hear NVDA.

import json
import os
import threading
import config
import globalVars
import nvwave
import speech
import synthDriverHandler
import tones
from logHandler import log


CONFIG_FILENAME = "ktiktok_audio_privacy.json"
_settings_lock = threading.Lock()


def is_secure_screen():
	"""Return True if NVDA is running on a Windows secure desktop (UAC / LogonUI)."""
	try:
		return bool(getattr(globalVars.appArgs, "secure", False))
	except Exception:
		return False


def _config_path():
	try:
		base = globalVars.appArgs.configPath
	except Exception:
		base = ""
	if not base or not os.path.isdir(base):
		appdata = os.environ.get("APPDATA", "")
		if appdata:
			cand = os.path.join(appdata, "nvda")
			base = cand if os.path.isdir(cand) else appdata
		else:
			base = os.path.expanduser("~")
	return os.path.join(base, CONFIG_FILENAME)


def load_privacy_settings():
	default = {
		"private_device_id": "",
		"private_device_name": "",
		"normal_device_id": "",
		"normal_device_name": "",
		"mute_beeps_in_private": True,
	}
	if is_secure_screen():
		return default
	path = _config_path()
	with _settings_lock:
		if not os.path.isfile(path):
			return default
		try:
			with open(path, "r", encoding="utf-8") as f:
				data = json.load(f)
			if isinstance(data, dict):
				default.update(data)
		except Exception as e:
			log.debugWarning(f"kTikTok audio_privacy: load settings failed: {e}")
	return default


def save_privacy_settings(settings):
	if is_secure_screen():
		return False
	path = _config_path()
	tmp_path = f"{path}.{threading.get_ident()}.tmp"
	with _settings_lock:
		try:
			os.makedirs(os.path.dirname(path), exist_ok=True)
			with open(tmp_path, "w", encoding="utf-8") as f:
				json.dump(settings, f, ensure_ascii=False, indent=2)
			os.replace(tmp_path, path)
			return True
		except Exception as e:
			log.debugWarning(f"kTikTok audio_privacy: save settings failed: {e}")
			try:
				if os.path.exists(tmp_path):
					os.remove(tmp_path)
			except Exception:
				pass
			return False


def _uses_audio_section():
	"""NVDA 2024.2+ moved outputDevice from config['speech'] to config['audio']."""
	try:
		return "audio" in config.conf and "outputDevice" in config.conf["audio"]
	except Exception:
		return False


def list_output_devices():
	"""
	Return list of (device_id, friendly_name) compatible across NVDA 2022.1 - 2026.3.2+.
	"""
	devices = []
	seen = set()

	def _add(dev_id, dev_name):
		if not dev_name:
			return
		s_id = str(dev_id if dev_id is not None else dev_name).strip()
		s_name = str(dev_name).strip()
		if not s_name:
			return
		key = (s_id, s_name)
		if key not in seen:
			seen.add(key)
			devices.append(key)

	# 1. NVDA 2024.2+ / 2026.x WASAPI mmdevice API
	try:
		from utils import mmdevice
		get_devs = getattr(mmdevice, "getOutputDevices", None)
		if callable(get_devs):
			for dev in get_devs(includeDefault=True):
				dev_id = getattr(dev, "id", None)
				dev_name = getattr(dev, "name", None) or getattr(dev, "friendlyName", None)
				if dev_id is None and isinstance(dev, (tuple, list)) and len(dev) >= 2:
					dev_id, dev_name = dev[0], dev[1]
				_add(dev_id, dev_name)
			if devices:
				return devices
	except Exception:
		pass

	# 2. Alternative NVDA 2024.2+ nvwave.getOutputDevices
	try:
		get_devs = getattr(nvwave, "getOutputDevices", None)
		if callable(get_devs):
			try:
				iterable = get_devs(includeDefault=True)
			except TypeError:
				iterable = get_devs()
			for dev in iterable:
				dev_id = getattr(dev, "id", None)
				dev_name = getattr(dev, "name", None) or getattr(dev, "friendlyName", None)
				if dev_id is None and isinstance(dev, (tuple, list)) and len(dev) >= 2:
					dev_id, dev_name = dev[0], dev[1]
				_add(dev_id, dev_name)
			if devices:
				return devices
	except Exception:
		pass

	# 3. Classic NVDA 2022 - 2024.1 nvwave.getOutputDeviceNames
	try:
		names = nvwave.getOutputDeviceNames()
		for name in names:
			if name:
				_add(name, name)
	except Exception as e:
		log.debugWarning(f"kTikTok audio_privacy: list_output_devices failed: {e}")

	return devices


def get_current_output_device():
	"""Return (device_id, friendly_name) currently configured for NVDA."""
	try:
		if _uses_audio_section():
			cur_id = str(config.conf["audio"]["outputDevice"] or "")
		else:
			cur_id = str(config.conf["speech"]["outputDevice"] or "")
	except Exception:
		cur_id = ""

	for dev_id, dev_name in list_output_devices():
		if dev_id == cur_id or dev_name == cur_id:
			return dev_id, dev_name
	return cur_id, cur_id or "Thiết bị mặc định"


def set_nvda_output_device(device_id, device_name=""):
	"""
	Switch NVDA's speech and tone output device immediately.
	Returns (success_bool, display_name).
	"""
	if not device_id and not device_name:
		return False, ""

	resolved_id = device_id
	resolved_name = device_name
	matched_present_device = False
	available = list_output_devices()
	for d_id, d_name in available:
		if device_id and d_id == device_id:
			resolved_id, resolved_name = d_id, d_name
			matched_present_device = True
			break
		if device_name and d_name.lower() == device_name.lower():
			resolved_id, resolved_name = d_id, d_name
			matched_present_device = True
			break

	if available and not matched_present_device and resolved_id not in ("default", "Microsoft Sound Mapper"):
		log.warning(f"kTikTok audio_privacy: target device not connected ({device_name or device_id})")
		return False, ""

	try:
		if _uses_audio_section():
			config.conf["audio"]["outputDevice"] = resolved_id or resolved_name
		else:
			config.conf["speech"]["outputDevice"] = resolved_name or resolved_id

		cur_synth = synthDriverHandler.getSynth()
		if cur_synth:
			synthDriverHandler.setSynth(cur_synth.name)

		try:
			tones.terminate()
			tones.initialize()
		except Exception:
			pass

		return True, (resolved_name or resolved_id)
	except Exception as e:
		log.warning(f"kTikTok audio_privacy: set_nvda_output_device failed: {e}")
		return False, ""


def set_nvda_speech_silent(silent):
	try:
		SpeechMode = getattr(speech, "SpeechMode", None)
		set_mode = getattr(speech, "setSpeechMode", None)
		if SpeechMode is not None and callable(set_mode):
			target = SpeechMode.off if silent else SpeechMode.talk
			set_mode(target)
			return bool(silent)
	except Exception:
		pass

	try:
		speech.speechMode = 0 if silent else 2
		return bool(silent)
	except Exception as e:
		log.debugWarning(f"kTikTok audio_privacy: set_nvda_speech_silent failed: {e}")
		return False


def is_nvda_speech_silent():
	try:
		get_state = getattr(speech, "getState", None)
		SpeechMode = getattr(speech, "SpeechMode", None)
		if callable(get_state) and SpeechMode is not None:
			return get_state().speechMode == SpeechMode.off
	except Exception:
		pass
	try:
		return getattr(speech, "speechMode", 2) == 0
	except Exception:
		return False
