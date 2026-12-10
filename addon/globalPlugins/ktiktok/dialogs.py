# -*- coding: utf-8 -*-
# kTikTok v3.3.0 - Hệ thống Hộp thoại Trợ năng, Cài đặt Tích hợp NVDA & Tùy chỉnh Nâng cao
# Người sáng lập (Founder): Nguyễn Văn Khang (KIT Technology)

import os
import wx
import api
import ui
from . import audio_privacy
from . import dom_navigator
from . import video_downloader

try:
	import gui
	from gui import guiHelper
	from gui.settingsDialogs import SettingsPanel as _NVDASettingsPanelBase
	HAS_NVDA_SETTINGS_PANEL = True
except Exception:
	gui = None
	guiHelper = None
	_NVDASettingsPanelBase = object
	HAS_NVDA_SETTINGS_PANEL = False


ADDON_VERSION = video_downloader.ADDON_VERSION

CATEGORY_CHOICES = [
	("all", "Tất cả phần tử"),
	("media", "Điều khiển Phát video & Livestream"),
	("interaction", "Tương tác (Thả tim, Bình luận, Chia sẻ, Theo dõi)"),
	("navigation", "Thanh điều hướng (Dành cho bạn, LIVE, Tin nhắn, Hồ sơ...)"),
	("input", "Ô nhập liệu (Tìm kiếm, Soạn bình luận)"),
	("other", "Phần tử khác"),
]

TRIM_SECOND_VALUES = ["1.5", "2.0", "2.3", "2.5", "3.0", "3.5", "4.0", "5.0"]


class ElementNavigatorDialog(wx.Dialog):
	def __init__(self, parent, elements):
		super().__init__(
			parent,
			title=f"Trình điều hướng phần tử TikTok — kTikTok v{ADDON_VERSION}",
			size=(660, 490),
			style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
		)
		self._all_elements = elements or []
		self._filtered = list(self._all_elements)

		main_sizer = wx.BoxSizer(wx.VERTICAL)

		cat_sizer = wx.BoxSizer(wx.HORIZONTAL)
		cat_label = wx.StaticText(self, label="&Nhóm phần tử:")
		self.cat_choice = wx.Choice(self, choices=[label for _, label in CATEGORY_CHOICES])
		self.cat_choice.SetSelection(0)
		cat_sizer.Add(cat_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
		cat_sizer.Add(self.cat_choice, 1, wx.EXPAND)
		main_sizer.Add(cat_sizer, 0, wx.EXPAND | wx.ALL, 8)

		search_sizer = wx.BoxSizer(wx.HORIZONTAL)
		search_label = wx.StaticText(self, label="&Lọc theo từ khóa (Mũi tên xuống để vào danh sách):")
		self.search_ctrl = wx.TextCtrl(self)
		search_sizer.Add(search_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
		search_sizer.Add(self.search_ctrl, 1, wx.EXPAND)
		main_sizer.Add(search_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

		list_label = wx.StaticText(self, label="&Danh sách phần tử (Nhấn Enter để kích hoạt):")
		main_sizer.Add(list_label, 0, wx.LEFT | wx.RIGHT, 8)
		self.list_box = wx.ListBox(self, style=wx.LB_SINGLE)
		main_sizer.Add(self.list_box, 1, wx.EXPAND | wx.ALL, 8)

		btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
		self.activate_btn = wx.Button(self, wx.ID_OK, label="&Kích hoạt (Enter)")
		self.activate_btn.SetDefault()
		self.focus_btn = wx.Button(self, label="&Di chuyển tới")
		self.refresh_btn = wx.Button(self, label="&Quét lại")
		self.close_btn = wx.Button(self, wx.ID_CANCEL, label="Đón&g (Esc)")

		btn_sizer.Add(self.activate_btn, 0, wx.RIGHT, 6)
		btn_sizer.Add(self.focus_btn, 0, wx.RIGHT, 6)
		btn_sizer.Add(self.refresh_btn, 0, wx.RIGHT, 6)
		btn_sizer.AddStretchSpacer()
		btn_sizer.Add(self.close_btn, 0)
		main_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.ALL, 8)

		self.SetSizer(main_sizer)
		self.CentreOnScreen()

		self.cat_choice.Bind(wx.EVT_CHOICE, self._on_filter_change)
		self.search_ctrl.Bind(wx.EVT_TEXT, self._on_filter_change)
		self.list_box.Bind(wx.EVT_LISTBOX_DCLICK, self._on_activate)
		self.activate_btn.Bind(wx.EVT_BUTTON, self._on_activate)
		self.focus_btn.Bind(wx.EVT_BUTTON, self._on_move_to)
		self.refresh_btn.Bind(wx.EVT_BUTTON, self._on_refresh)
		self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)

		self._populate_list()
		if self.list_box.GetCount() > 0:
			self.list_box.SetFocus()
		else:
			self.search_ctrl.SetFocus()

	def _on_char_hook(self, evt):
		key = evt.GetKeyCode()
		if self.FindFocus() == self.search_ctrl and key == wx.WXK_DOWN:
			if self.list_box.GetCount() > 0:
				self.list_box.SetFocus()
				return
		evt.Skip()

	def _populate_list(self):
		cat_idx = self.cat_choice.GetSelection()
		cat_key = CATEGORY_CHOICES[cat_idx][0] if cat_idx >= 0 else "all"
		query = self.search_ctrl.GetValue().strip().lower()

		self._filtered = []
		for item in self._all_elements:
			if cat_key != "all" and item["category"] != cat_key:
				continue
			if query and query not in item["label"].lower():
				continue
			self._filtered.append(item)

		self.list_box.Clear()
		for item in self._filtered:
			self.list_box.Append(item["label"])
		if self._filtered:
			self.list_box.SetSelection(0)

	def _on_filter_change(self, evt):
		self._populate_list()

	def _get_selected_item(self):
		idx = self.list_box.GetSelection()
		if 0 <= idx < len(self._filtered):
			return self._filtered[idx]
		return None

	def _on_activate(self, evt):
		item = self._get_selected_item()
		if not item:
			ui.message("Chưa chọn phần tử nào.")
			return
		target_obj = item["obj"]
		name = item["raw_name"]
		self.EndModal(wx.ID_OK)
		wx.CallLater(120, self._do_activate, target_obj, name)

	def _do_activate(self, obj, name):
		ok = dom_navigator.activate_object(obj)
		if ok:
			ui.message(f"Đã kích hoạt: {name}")
		else:
			ui.message(f"Không thể kích hoạt trực tiếp {name}. Đang di chuyển tiêu điểm tới phần tử.")
			dom_navigator.focus_object(obj)

	def _on_move_to(self, evt):
		item = self._get_selected_item()
		if not item:
			ui.message("Chưa chọn phần tử nào.")
			return
		target_obj = item["obj"]
		name = item["raw_name"]
		self.EndModal(wx.ID_OK)
		wx.CallLater(120, self._do_focus, target_obj, name)

	def _do_focus(self, obj, name):
		dom_navigator.focus_object(obj)
		ui.message(f"Đã chuyển tới: {name}")

	def _on_refresh(self, evt):
		self.Hide()
		wx.CallLater(150, self._rescan)

	def _rescan(self):
		self._all_elements = dom_navigator.collect_elements(timeout_sec=0.8)
		self._populate_list()
		self.Show()
		self.Raise()
		self.list_box.SetFocus()
		ui.message(f"Đã quét lại, tìm thấy {len(self._all_elements)} phần tử.")


class CommentViewerDialog(wx.Dialog):
	def __init__(self, parent, comments):
		super().__init__(
			parent,
			title=f"Trình quản lý bình luận TikTok — kTikTok v{ADDON_VERSION}",
			size=(660, 450),
			style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
		)
		self._comments = comments or []

		main_sizer = wx.BoxSizer(wx.VERTICAL)
		lbl = wx.StaticText(self, label="&Danh sách bình luận (Mũi tên lên/xuống để duyệt, C hoặc Ctrl+C để sao chép):")
		main_sizer.Add(lbl, 0, wx.ALL, 8)

		self.list_box = wx.ListBox(self, style=wx.LB_SINGLE)
		main_sizer.Add(self.list_box, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

		btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
		self.copy_btn = wx.Button(self, label="&Sao chép bình luận")
		self.copy_all_btn = wx.Button(self, label="Sao chép &tất cả")
		self.refresh_btn = wx.Button(self, label="&Làm mới")
		self.close_btn = wx.Button(self, wx.ID_CANCEL, label="Đón&g (Esc)")
		btn_sizer.Add(self.copy_btn, 0, wx.RIGHT, 6)
		btn_sizer.Add(self.copy_all_btn, 0, wx.RIGHT, 6)
		btn_sizer.Add(self.refresh_btn, 0, wx.RIGHT, 6)
		btn_sizer.AddStretchSpacer()
		btn_sizer.Add(self.close_btn, 0)
		main_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.ALL, 8)

		self.SetSizer(main_sizer)
		self.CentreOnScreen()

		self.copy_btn.Bind(wx.EVT_BUTTON, self._on_copy)
		self.copy_all_btn.Bind(wx.EVT_BUTTON, self._on_copy_all)
		self.refresh_btn.Bind(wx.EVT_BUTTON, self._on_refresh)
		self.list_box.Bind(wx.EVT_KEY_DOWN, self._on_key_down)

		self._populate()
		self.list_box.SetFocus()

	def _populate(self):
		self.list_box.Clear()
		if not self._comments:
			self.list_box.Append("Chưa phát hiện bình luận nào đang hiển thị. Hãy nhấn NVDA+Alt+C để mở khung bình luận trước.")
		else:
			for c in self._comments:
				self.list_box.Append(c)
		if self.list_box.GetCount() > 0:
			self.list_box.SetSelection(self.list_box.GetCount() - 1)

	def _on_key_down(self, evt):
		key = evt.GetKeyCode()
		if key in (ord("C"), ord("c")) and not evt.AltDown():
			self._on_copy(None)
			return
		evt.Skip()

	def _on_copy(self, evt):
		idx = self.list_box.GetSelection()
		if 0 <= idx < len(self._comments):
			api.copyToClip(self._comments[idx])
			ui.message("Đã sao chép bình luận vào bộ nhớ tạm.")

	def _on_copy_all(self, evt):
		if not self._comments:
			ui.message("Chưa có bình luận nào để sao chép.")
			return
		api.copyToClip("\n".join(self._comments))
		ui.message(f"Đã sao chép toàn bộ {len(self._comments)} bình luận vào bộ nhớ tạm.")

	def _on_refresh(self, evt):
		self.Hide()
		wx.CallLater(150, self._rescan)

	def _rescan(self):
		self._comments = dom_navigator.extract_comments(max_items=40, timeout_sec=0.7)
		self._populate()
		self.Show()
		self.Raise()
		self.list_box.SetFocus()
		ui.message(f"Đã cập nhật {len(self._comments)} bình luận.")


class CleanVideoDownloadDialog(wx.Dialog):
	"""Hộp thoại tùy chỉnh nâng cao & tải hàng loạt (mở bằng Shift+D hoặc NVDA+Alt+Shift+D)."""

	def __init__(self, parent, initial_url="", on_start_download=None):
		super().__init__(
			parent,
			title=f"Tùy chỉnh Nâng cao & Tải Hàng Loạt Video Sạch — kTikTok v{ADDON_VERSION}",
			size=(750, 680),
			style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
		)
		self._on_start_download = on_start_download
		self._settings = video_downloader.load_download_settings()

		main_sizer = wx.BoxSizer(wx.VERTICAL)

		dir_sizer = wx.BoxSizer(wx.HORIZONTAL)
		dir_lbl = wx.StaticText(self, label="Thư &mục lưu tệp sạch:")
		self.dir_ctrl = wx.TextCtrl(self, value=self._settings.get("download_dir", ""))
		self.browse_btn = wx.Button(self, label="&Chọn thư mục...")
		dir_sizer.Add(dir_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
		dir_sizer.Add(self.dir_ctrl, 1, wx.EXPAND | wx.RIGHT, 6)
		dir_sizer.Add(self.browse_btn, 0)
		main_sizer.Add(dir_sizer, 0, wx.EXPAND | wx.ALL, 8)

		outro_sizer = wx.BoxSizer(wx.HORIZONTAL)
		outro_lbl = wx.StaticText(self, label="Xử lý &đoạn cuối hiện logo TikTok (Outro):")
		self.outro_choice = wx.Choice(self, choices=[lbl for _, lbl in video_downloader.OUTRO_MODES])
		outro_sizer.Add(outro_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
		outro_sizer.Add(self.outro_choice, 1, wx.EXPAND)
		main_sizer.Add(outro_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

		trim_sizer = wx.BoxSizer(wx.HORIZONTAL)
		trim_lbl = wx.StaticText(self, label="&Số giây cuối cắt bỏ (khi chọn chế độ cắt cố định / kết hợp):")
		self._trim_values = list(TRIM_SECOND_VALUES)
		self.trim_choice = wx.Choice(self, choices=[f"{v} giây cuối" for v in self._trim_values])
		trim_sizer.Add(trim_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
		trim_sizer.Add(self.trim_choice, 0)
		main_sizer.Add(trim_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

		ov_sizer = wx.BoxSizer(wx.HORIZONTAL)
		ov_lbl = wx.StaticText(self, label="Xóa &logo & dấu hiệu người dùng trên khung hình:")
		self.overlay_choice = wx.Choice(self, choices=[lbl for _, lbl in video_downloader.OVERLAY_MODES])
		ov_sizer.Add(ov_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
		ov_sizer.Add(self.overlay_choice, 1, wx.EXPAND)
		main_sizer.Add(ov_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

		fn_sizer = wx.BoxSizer(wx.HORIZONTAL)
		fn_lbl = wx.StaticText(self, label="Quy tắc đặt &tên tệp sạch:")
		self.fn_choice = wx.Choice(self, choices=[lbl for _, lbl in video_downloader.FILENAME_MODES])
		fn_sizer.Add(fn_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
		fn_sizer.Add(self.fn_choice, 1, wx.EXPAND)
		main_sizer.Add(fn_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

		self.hd_cb = wx.CheckBox(self, label="Ưu tiên chất lượng &Full HD (1080p) gốc cao nhất")
		self.hd_cb.SetValue(bool(self._settings.get("prefer_hd", True)))
		main_sizer.Add(self.hd_cb, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

		self.h264_cb = wx.CheckBox(
			self,
			label="Tự động chuẩn hóa chuẩn hình &H.264 tương thích mọi máy Windows & Zalo (chống lỗi màn hình đen HEVC)",
		)
		self.h264_cb.SetValue(bool(self._settings.get("ensure_h264", True)))
		main_sizer.Add(self.h264_cb, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

		self.meta_cb = wx.CheckBox(
			self,
			label="&Xóa sạch thông tin cá nhân thật & dấu vết ẩn (SEI bitstream, EXIF/GPS/XMP, udta/Xtra, mvhd, NTFS Zone.Identifier)",
		)
		self.meta_cb.SetValue(bool(self._settings.get("strip_metadata", True)))
		main_sizer.Add(self.meta_cb, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

		self.auto_ff_cb = wx.CheckBox(
			self,
			label="Tự động tải bộ xử lý FFmpeg & yt-dlp khi cần mà không cần hỏi",
		)
		self.auto_ff_cb.SetValue(bool(self._settings.get("auto_install_ffmpeg", True)))
		main_sizer.Add(self.auto_ff_cb, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

		self.open_after_cb = wx.CheckBox(self, label="Tự động mở thư mục và chọn tệp ngay sau khi tải xong")
		self.open_after_cb.SetValue(bool(self._settings.get("auto_open_folder_after_download", False)))
		main_sizer.Add(self.open_after_cb, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

		self.speak_scroll_cb = wx.CheckBox(
			self,
			label="Đọc thông tin kênh & mô tả khi bấm mũi tên lướt video (mặc định tắt để nghe rõ âm thanh video)",
		)
		self.speak_scroll_cb.SetValue(bool(self._settings.get("speak_on_scroll", False)))
		main_sizer.Add(self.speak_scroll_cb, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

		url_lbl = wx.StaticText(
			self,
			label="Tải hàng &loạt theo danh sách liên kết (tùy chọn — bình thường chỉ cần đứng ở video và nhấn D hoặc NVDA+Alt+D):",
		)
		main_sizer.Add(url_lbl, 0, wx.LEFT | wx.RIGHT, 8)
		self.url_ctrl = wx.TextCtrl(self, value=initial_url or "", style=wx.TE_MULTILINE, size=(-1, 60))
		main_sizer.Add(self.url_ctrl, 0, wx.EXPAND | wx.ALL, 8)

		hist_lbl = wx.StaticText(self, label="Lịch sử tệp sạch vừa tải (Nhấn Enter để mở trong Explorer, Delete để xóa lịch sử):")
		main_sizer.Add(hist_lbl, 0, wx.LEFT | wx.RIGHT, 8)
		self.hist_list = wx.ListBox(self, style=wx.LB_SINGLE, size=(-1, 80))
		main_sizer.Add(self.hist_list, 1, wx.EXPAND | wx.ALL, 8)

		btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
		self.save_cfg_btn = wx.Button(self, wx.ID_OK, label="&Lưu cấu hình (Enter)")
		self.save_cfg_btn.SetDefault()
		self.dl_video_btn = wx.Button(self, label="Tải &Danh sách Link")
		self.open_dir_btn = wx.Button(self, label="Mở &Kho Video")
		self.tools_btn = wx.Button(self, label="&Kiểm tra bộ công cụ")
		self.close_btn = wx.Button(self, wx.ID_CANCEL, label="Đón&g (Esc)")

		btn_sizer.Add(self.save_cfg_btn, 0, wx.RIGHT, 6)
		btn_sizer.Add(self.dl_video_btn, 0, wx.RIGHT, 6)
		btn_sizer.Add(self.open_dir_btn, 0, wx.RIGHT, 6)
		btn_sizer.Add(self.tools_btn, 0, wx.RIGHT, 6)
		btn_sizer.AddStretchSpacer()
		btn_sizer.Add(self.close_btn, 0)
		main_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.ALL, 8)

		self.SetSizer(main_sizer)
		self.CentreOnScreen()

		self._init_selections()
		self._populate_history()

		self.browse_btn.Bind(wx.EVT_BUTTON, self._on_browse_dir)
		self.save_cfg_btn.Bind(wx.EVT_BUTTON, self._on_save_only)
		self.dl_video_btn.Bind(wx.EVT_BUTTON, lambda e: self._trigger_download(audio_only=False))
		self.open_dir_btn.Bind(wx.EVT_BUTTON, self._on_open_folder)
		self.tools_btn.Bind(wx.EVT_BUTTON, self._on_check_or_install_tools)
		self.hist_list.Bind(wx.EVT_LISTBOX_DCLICK, self._on_open_selected_history)
		self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)

		self.outro_choice.SetFocus()

	def _on_char_hook(self, evt):
		key = evt.GetKeyCode()
		if self.FindFocus() == self.hist_list:
			if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
				self._on_open_selected_history(None)
				return
			if key == wx.WXK_DELETE:
				video_downloader.clear_download_history()
				self._populate_history()
				ui.message("Đã xóa lịch sử tệp tải trong phiên hiện tại.")
				return
		evt.Skip()

	def _init_selections(self):
		cur_outro = self._settings.get("outro_mode", "smart")
		self.outro_choice.SetSelection(0)
		for idx, (k, _) in enumerate(video_downloader.OUTRO_MODES):
			if k == cur_outro:
				self.outro_choice.SetSelection(idx)
				break

		cur_trim = str(round(float(self._settings.get("outro_trim_seconds", 2.3)), 1))
		self.trim_choice.SetSelection(2)
		for idx, val in enumerate(self._trim_values):
			if val == cur_trim:
				self.trim_choice.SetSelection(idx)
				break

		cur_ov = self._settings.get("overlay_mode", "source_clean")
		self.overlay_choice.SetSelection(0)
		for idx, (k, _) in enumerate(video_downloader.OVERLAY_MODES):
			if k == cur_ov:
				self.overlay_choice.SetSelection(idx)
				break

		cur_fn = self._settings.get("filename_mode", "clean_timestamp")
		self.fn_choice.SetSelection(0)
		for idx, (k, _) in enumerate(video_downloader.FILENAME_MODES):
			if k == cur_fn:
				self.fn_choice.SetSelection(idx)
				break

	def _populate_history(self):
		self.hist_list.Clear()
		self._history_items = video_downloader.get_download_history()
		if not self._history_items:
			self.hist_list.Append("Chưa có tệp nào được tải trong phiên làm việc này.")
		else:
			for h in self._history_items:
				self.hist_list.Append(f"[{h['time']}] {h['type']}: {os.path.basename(h['path'])}")
			self.hist_list.SetSelection(0)

	def _collect_settings(self):
		o_idx = max(0, self.outro_choice.GetSelection())
		t_idx = max(0, self.trim_choice.GetSelection())
		v_idx = max(0, self.overlay_choice.GetSelection())
		f_idx = max(0, self.fn_choice.GetSelection())

		dl_dir = self.dir_ctrl.GetValue().strip() or video_downloader.get_default_download_dir()
		new_settings = dict(self._settings)
		new_settings.update({
			"download_dir": dl_dir,
			"prefer_hd": self.hd_cb.GetValue(),
			"ensure_h264": self.h264_cb.GetValue(),
			"outro_mode": video_downloader.OUTRO_MODES[o_idx][0],
			"outro_trim_seconds": float(self._trim_values[t_idx]),
			"min_video_duration_for_trim": 5.5,
			"overlay_mode": video_downloader.OVERLAY_MODES[v_idx][0],
			"strip_metadata": self.meta_cb.GetValue(),
			"filename_mode": video_downloader.FILENAME_MODES[f_idx][0],
			"auto_open_folder_after_download": self.open_after_cb.GetValue(),
			"auto_install_ffmpeg": self.auto_ff_cb.GetValue(),
			"speak_on_scroll": self.speak_scroll_cb.GetValue(),
		})
		video_downloader.save_download_settings(new_settings)
		return new_settings

	def _on_browse_dir(self, evt):
		dlg = wx.DirDialog(
			self,
			message="Chọn thư mục lưu video TikTok sạch không logo:",
			defaultPath=self.dir_ctrl.GetValue().strip() or video_downloader.get_default_download_dir(),
		)
		if dlg.ShowModal() == wx.ID_OK:
			self.dir_ctrl.SetValue(dlg.GetPath())
		dlg.Destroy()

	def _on_open_folder(self, evt):
		self._collect_settings()
		video_downloader.open_downloaded_location()

	def _on_open_selected_history(self, evt):
		idx = self.hist_list.GetSelection()
		if hasattr(self, "_history_items") and 0 <= idx < len(self._history_items):
			video_downloader.open_downloaded_location(self._history_items[idx]["path"])
		else:
			ui.message("Chưa có tệp nào trong lịch sử để mở.")

	def _on_check_or_install_tools(self, evt):
		st = video_downloader.get_tools_status()
		if st["has_ffmpeg"] and st["has_ytdlp"]:
			ui.message("Bộ công cụ FFmpeg và yt-dlp đã sẵn sàng 100%.")
			return
		ui.message("Đang kiểm tra và cài đặt tự động bộ công cụ miễn phí (FFmpeg & yt-dlp) chạy ngầm...")

		def _status(msg):
			wx.CallAfter(ui.message, msg)

		def _done(ok, installed, err):
			def _announce():
				if ok:
					names = ", ".join(installed) if installed else "FFmpeg"
					ui.message(f"Đã kích hoạt thành công {names}.")
				else:
					ui.message(f"Chưa thể tải bộ công cụ lúc này: {err or 'Vui lòng kiểm tra kết nối mạng.'}")
			wx.CallAfter(_announce)

		video_downloader.install_free_media_tools_async(on_status=_status, on_done=_done)

	def _on_save_only(self, evt):
		self._collect_settings()
		ui.message("Đã lưu cấu hình tự động tải và xóa logo video TikTok.")
		self.EndModal(wx.ID_OK)

	def _trigger_download(self, audio_only=False):
		self._collect_settings()
		raw_text = self.url_ctrl.GetValue().strip()
		urls = []
		for line in raw_text.splitlines():
			u = video_downloader.extract_tiktok_url_from_text(line)
			if u and u not in urls:
				urls.append(u)

		if not urls:
			ui.message("Chưa có liên kết hợp lệ nào trong ô danh sách.")
			self.url_ctrl.SetFocus()
			return

		self.EndModal(wx.ID_OK)
		if callable(self._on_start_download):
			wx.CallLater(100, self._on_start_download, urls, audio_only)


class LivestreamAudioDialog(wx.Dialog):
	def __init__(self, parent, on_apply_callback=None):
		super().__init__(
			parent,
			title=f"Cấu hình Âm thanh NVDA Riêng tư khi Livestream — kTikTok v{ADDON_VERSION}",
			size=(660, 470),
			style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
		)
		self._on_apply_callback = on_apply_callback
		self._devices = audio_privacy.list_output_devices()
		self._settings = audio_privacy.load_privacy_settings()
		cur_id, cur_name = audio_privacy.get_current_output_device()

		main_sizer = wx.BoxSizer(wx.VERTICAL)

		guide = (
			"Hướng dẫn tách luồng âm thanh NVDA riêng tư khi phát Livestream:\n"
			"1. Chọn thiết bị tai nghe riêng (Bluetooth / USB / tai nghe phụ) làm 'Tai nghe riêng cho NVDA khi Livestream'.\n"
			"2. Trong TikTok LIVE Studio hoặc OBS, chọn nguồn thu là Loa chính / Virtual Cable "
			"(hoặc thu riêng ứng dụng phát nhạc/TikTok, không thu thiết bị tai nghe riêng của NVDA).\n"
			"3. Sau khi lưu, nhấn NVDA + Alt + P để bật/tắt nhanh Chế độ Livestream Riêng tư.\n"
			f"Thiết bị NVDA đang sử dụng hiện tại: {cur_name}"
		)
		guide_ctrl = wx.TextCtrl(
			self,
			value=guide,
			style=wx.TE_MULTILINE | wx.TE_READONLY | wx.BORDER_NONE,
			size=(-1, 125),
		)
		main_sizer.Add(guide_ctrl, 0, wx.EXPAND | wx.ALL, 8)

		names = [name for _, name in self._devices] if self._devices else ["Không tìm thấy thiết bị"]

		priv_sizer = wx.BoxSizer(wx.HORIZONTAL)
		priv_lbl = wx.StaticText(self, label="&Tai nghe riêng cho NVDA khi Livestream:")
		self.priv_choice = wx.Choice(self, choices=names)
		priv_sizer.Add(priv_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
		priv_sizer.Add(self.priv_choice, 1, wx.EXPAND)
		main_sizer.Add(priv_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

		norm_sizer = wx.BoxSizer(wx.HORIZONTAL)
		norm_lbl = wx.StaticText(self, label="Thiết bị &mặc định (khi kết thúc Livestream):")
		self.norm_choice = wx.Choice(self, choices=names)
		norm_sizer.Add(norm_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
		norm_sizer.Add(self.norm_choice, 1, wx.EXPAND)
		main_sizer.Add(norm_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

		self._select_choice(self.priv_choice, self._settings.get("private_device_id"), self._settings.get("private_device_name"))
		self._select_choice(self.norm_choice, self._settings.get("normal_device_id") or cur_id, self._settings.get("normal_device_name") or cur_name)

		self.mute_beeps_cb = wx.CheckBox(
			self,
			label="Tắt tiếng &bíp phản hồi của add-on khi đang bật Chế độ Livestream Riêng tư",
		)
		self.mute_beeps_cb.SetValue(bool(self._settings.get("mute_beeps_in_private", True)))
		main_sizer.Add(self.mute_beeps_cb, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

		btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
		self.save_enable_btn = wx.Button(self, wx.ID_OK, label="&Lưu và Kích hoạt ngay")
		self.save_enable_btn.SetDefault()
		self.save_only_btn = wx.Button(self, label="Chỉ &lưu cấu hình")
		self.close_btn = wx.Button(self, wx.ID_CANCEL, label="Đón&g (Esc)")

		btn_sizer.Add(self.save_enable_btn, 0, wx.RIGHT, 8)
		btn_sizer.Add(self.save_only_btn, 0, wx.RIGHT, 8)
		btn_sizer.AddStretchSpacer()
		btn_sizer.Add(self.close_btn, 0)
		main_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.ALL, 8)

		self.SetSizer(main_sizer)
		self.CentreOnScreen()

		self.save_enable_btn.Bind(wx.EVT_BUTTON, self._on_save_and_enable)
		self.save_only_btn.Bind(wx.EVT_BUTTON, self._on_save_only)
		self.priv_choice.SetFocus()

	def _select_choice(self, choice_ctrl, target_id, target_name):
		if not self._devices:
			choice_ctrl.SetSelection(0)
			return
		for idx, (dev_id, dev_name) in enumerate(self._devices):
			if (target_id and dev_id == target_id) or (target_name and dev_name.lower() == target_name.lower()):
				choice_ctrl.SetSelection(idx)
				return
		choice_ctrl.SetSelection(0)

	def _collect_and_save(self):
		if not self._devices:
			ui.message("Không tìm thấy thiết bị đầu ra âm thanh nào.")
			return None
		p_idx = self.priv_choice.GetSelection()
		n_idx = self.norm_choice.GetSelection()
		p_id, p_name = self._devices[p_idx] if 0 <= p_idx < len(self._devices) else ("", "")
		n_id, n_name = self._devices[n_idx] if 0 <= n_idx < len(self._devices) else ("", "")

		settings = {
			"private_device_id": p_id,
			"private_device_name": p_name,
			"normal_device_id": n_id,
			"normal_device_name": n_name,
			"mute_beeps_in_private": self.mute_beeps_cb.GetValue(),
		}
		audio_privacy.save_privacy_settings(settings)
		return settings

	def _on_save_only(self, evt):
		settings = self._collect_and_save()
		if settings:
			ui.message(f"Đã lưu cấu hình tai nghe riêng: {settings['private_device_name']}.")
			self.EndModal(wx.ID_OK)

	def _on_save_and_enable(self, evt):
		settings = self._collect_and_save()
		if settings:
			self.EndModal(wx.ID_OK)
			if callable(self._on_apply_callback):
				wx.CallLater(120, self._on_apply_callback, True)


SHORTCUT_HELP_TEXT = f"""======================================================================
TÀI LIỆU HƯỚNG DẪN & BẢNG PHÍM TẮT CHÍNH THỨC — kTikTok v{ADDON_VERSION}
NGƯỜI SÁNG LẬP & CHỦ NHIỆM DỰ ÁN: NGUYỄN VĂN KHANG (KIT Technology)
Email trợ giúp kỹ thuật chính thức: k90421173@gmail.com
======================================================================

GIỚI THIỆU TẦM NHÌN SÁNG LẬP:
kTikTok được khởi xướng, thiết kế kiến trúc và định hướng phát triển độc quyền bởi Người sáng lập Nguyễn Văn Khang (KIT Technology), mang đến chuẩn điều khiển TikTok một chạm trên NVDA: lướt từng video yên tĩnh tuyệt đối, nhận diện tức thì video đang phát không giật tiêu điểm, tải 8 tầng cả video khóa nút tải về sang chuẩn H.264 tương thích mọi máy tính và xóa trắng hoàn toàn thông tin cá nhân thật.

=== 1. CHẾ ĐỘ ADD-ON KTIKTOK (NHẤN NVDA + T) ===
- NVDA + T (khi đang mở TikTok): Kích hoạt ngay Chế độ Add-on kTikTok! (Ngoài cửa sổ TikTok, NVDA + T vẫn đọc tiêu đề cửa sổ của NVDA bình thường).
- Nhấn lại NVDA + T hoặc phím Escape để thoát (hoặc tự động thoát tức thì khi chuyển sang cửa sổ/thẻ khác).

=== 2. DÙNG MŨI TÊN CHUYỂN ĐÚNG 1 VIDEO IM LẶNG (TRONG CHẾ ĐỘ NVDA + T) ===
- Mũi tên Xuống / Mũi tên Phải (hoặc J, PageDown): Chuyển chính xác sang 1 video kế tiếp (tắt hoàn toàn tiếng nói tự động để nghe rõ âm thanh video; bấm I hoặc X khi cần nghe thông tin).
- Mũi tên Lên / Mũi tên Trái (hoặc U, PageUp): Quay lại chính xác 1 video trước đó (im lặng 100%).
- Shift + Mũi tên Phải / Trái: Tua tiến / Tua lùi video 5 giây hoặc lật trang ảnh trượt.
- Space hoặc K: Phát / Tạm dừng an toàn tại tâm khung hình.
- Phím 0: Đọc thời gian phát hiện tại trên tổng thời lượng video.

=== 3. CÁC PHÍM ĐƠN CHỨC NĂNG & TẢI SẠCH 8 TẦNG (TRONG CHẾ ĐỘ NVDA + T) ===
- D: Nhận diện tức thì video đang mở (không bật khung bình luận, không lệch tiêu điểm), tải tự động qua 8 tầng giải mã (TikWM, Mobile Aweme API, SSR, Embed v2, LoveTik, yt-dlp tự cập nhật, khớp thời lượng + mô tả, luồng trực tiếp), chuẩn hóa sang MP4 H.264 chống màn hình đen HEVC, ghép Bộ ảnh trượt + Nhạc thành MP4 Full HD và xóa trắng thông tin cá nhân thật (SEI bitstream, EXIF/GPS/XMP, udta/Xtra, mvhd, Zone.Identifier)!
- Shift + D: Mở hộp thoại Tùy chỉnh nâng cao, lịch sử tải và tải danh sách nhiều liên kết.
- Z: Đổi nhanh chế độ làm sạch (Mặc định thông minh / Xóa sâu góc Delogo / Cắt viền 4%).
- S: Nhấn 1 lần sao chép liên kết ẩn danh sạch (tự bóc gỡ mã tài khoản người chia sẻ u_code / user_id); nhấn 2 lần tải riêng Nhạc nền MP3 sạch.
- W: Mở ngay thư mục chứa tệp sạch vừa tải và chọn sẵn tệp trong Windows Explorer.
- ] hoặc = / [ hoặc - / M: Tăng (+10%) / Giảm (-10%) / Tắt-bật âm lượng riêng của TikTok (giữ nguyên tiếng NVDA).
- L / F / B / V: Thả tim (L) / Theo dõi kênh (F) / Lưu Yêu thích (B) / Tự động cuộn video (V).
- X: Nhấn 1 lần mở rộng & đọc toàn văn mô tả + bản dịch; nhấn 2 lần sao chép mô tả.
- I / T: Đọc kênh, mô tả, tương tác & âm lượng (I) / Đọc tiêu đề cửa sổ TikTok (T).
- C / R / A: Vào ô soạn bình luận (C) / Đọc 3 bình luận mới, nhấn đúp mở quản lý (R) / Tự đọc bình luận Live (A).
- O / P / Q: Cấu hình tai nghe riêng (O) / Bật-tắt âm thanh NVDA riêng tư khi Live (P) / Im lặng NVDA (Q).
- 1..9 & G: Dành cho bạn (1), Khám phá (2), Đang theo dõi (3), Bạn bè (4), LIVE (5), Tin nhắn (6), Hoạt động (7), Tải lên (8), Hồ sơ (9), Tìm kiếm (G).
- E / H: Trình điều hướng phần tử TikTok (E) / Tài liệu trợ giúp sáng lập này (H).

----------------------------------------------------------------------
BẢN QUYỀN SÁNG LẬP CHÍNH THỨC:
Người sáng lập & Chủ nhiệm dự án: NGUYỄN VĂN KHANG — KIT Technology
Email liên hệ & trợ giúp kỹ thuật: k90421173@gmail.com
"""


class ShortcutHelpDialog(wx.Dialog):
	def __init__(self, parent):
		super().__init__(
			parent,
			title=f"Bảng tra cứu phím tắt — kTikTok v{ADDON_VERSION} (Người sáng lập: Nguyễn Văn Khang)",
			size=(720, 580),
			style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
		)
		sizer = wx.BoxSizer(wx.VERTICAL)
		self.text_ctrl = wx.TextCtrl(
			self,
			value=SHORTCUT_HELP_TEXT,
			style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2,
		)
		sizer.Add(self.text_ctrl, 1, wx.EXPAND | wx.ALL, 8)

		close_btn = wx.Button(self, wx.ID_CANCEL, label="Đón&g (Esc)")
		sizer.Add(close_btn, 0, wx.ALIGN_RIGHT | wx.RIGHT | wx.BOTTOM, 8)

		self.SetSizer(sizer)
		self.CentreOnScreen()
		self.text_ctrl.SetInsertionPoint(0)
		self.text_ctrl.SetFocus()


if HAS_NVDA_SETTINGS_PANEL:
	class KTikTokSettingsPanel(_NVDASettingsPanelBase):
		"""Bảng cài đặt tích hợp trực tiếp trong NVDA Settings (NVDA+Ctrl+G -> kTikTok)."""

		title = "kTikTok"

		def makeSettings(self, settingsSizer):
			sHelper = guiHelper.BoxSizerHelper(self, sizer=settingsSizer)
			self._dl_settings = video_downloader.load_download_settings()
			self._priv_settings = audio_privacy.load_privacy_settings()
			self._devices = audio_privacy.list_output_devices()

			dir_group = guiHelper.BoxSizerHelper(self, orientation=wx.HORIZONTAL)
			self.dir_edit = dir_group.addLabeledControl(
				"Thư &mục lưu video và ảnh sạch:",
				wx.TextCtrl,
				value=self._dl_settings.get("download_dir", ""),
			)
			browse_btn = dir_group.addItem(wx.Button(self, label="&Chọn..."))
			browse_btn.Bind(wx.EVT_BUTTON, self._on_browse)
			sHelper.addItem(dir_group)

			self.outro_choice = sHelper.addLabeledControl(
				"Xử lý &đoạn cuối hiện logo TikTok (Outro):",
				wx.Choice,
				choices=[lbl for _, lbl in video_downloader.OUTRO_MODES],
			)
			self._trim_values = list(TRIM_SECOND_VALUES)
			self.trim_choice = sHelper.addLabeledControl(
				"&Số giây cuối cắt bỏ (chế độ cố định / kết hợp):",
				wx.Choice,
				choices=[f"{v} giây cuối" for v in self._trim_values],
			)
			self.overlay_choice = sHelper.addLabeledControl(
				"Xóa &logo & dấu hiệu người dùng trên khung hình:",
				wx.Choice,
				choices=[lbl for _, lbl in video_downloader.OVERLAY_MODES],
			)
			self.fn_choice = sHelper.addLabeledControl(
				"Quy tắc đặt &tên tệp sạch:",
				wx.Choice,
				choices=[lbl for _, lbl in video_downloader.FILENAME_MODES],
			)

			self.hd_cb = sHelper.addItem(
				wx.CheckBox(self, label="Ưu tiên chất lượng &Full HD (1080p) gốc cao nhất")
			)
			self.hd_cb.SetValue(bool(self._dl_settings.get("prefer_hd", True)))

			self.h264_cb = sHelper.addItem(
				wx.CheckBox(self, label="Tự động chuẩn hóa chuẩn hình &H.264 tương thích mọi máy Windows & Zalo (chống màn hình đen HEVC)")
			)
			self.h264_cb.SetValue(bool(self._dl_settings.get("ensure_h264", True)))

			self.meta_cb = sHelper.addItem(
				wx.CheckBox(self, label="&Xóa sạch thông tin cá nhân thật & dấu vết ẩn (SEI/EXIF/GPS/Zone.Identifier)")
			)
			self.meta_cb.SetValue(bool(self._dl_settings.get("strip_metadata", True)))

			self.auto_ff_cb = sHelper.addItem(
				wx.CheckBox(self, label="Tự động tải ngầm bộ xử lý FFmpeg & yt-dlp khi cần")
			)
			self.auto_ff_cb.SetValue(bool(self._dl_settings.get("auto_install_ffmpeg", True)))

			self.open_after_cb = sHelper.addItem(
				wx.CheckBox(self, label="Tự động mở thư mục và chọn tệp sau khi tải xong")
			)
			self.open_after_cb.SetValue(bool(self._dl_settings.get("auto_open_folder_after_download", False)))

			self.speak_scroll_cb = sHelper.addItem(
				wx.CheckBox(self, label="Đọc thông tin kênh & mô tả khi bấm mũi tên lướt video (mặc định tắt)")
			)
			self.speak_scroll_cb.SetValue(bool(self._dl_settings.get("speak_on_scroll", False)))

			dev_names = [nm for _, nm in self._devices] if self._devices else ["Không tìm thấy thiết bị"]
			self.priv_dev_choice = sHelper.addLabeledControl(
				"&Tai nghe riêng cho NVDA khi phát Livestream:",
				wx.Choice,
				choices=dev_names,
			)

			sHelper.addItem(
				wx.StaticText(
					self,
					label="Người sáng lập & Chủ nhiệm dự án: NGUYỄN VĂN KHANG (KIT Technology | Trợ giúp: k90421173@gmail.com)",
				)
			)
			self._init_values()

		def _init_values(self):
			cur_outro = self._dl_settings.get("outro_mode", "smart")
			self.outro_choice.SetSelection(0)
			for i, (k, _) in enumerate(video_downloader.OUTRO_MODES):
				if k == cur_outro:
					self.outro_choice.SetSelection(i)
					break

			cur_trim = str(round(float(self._dl_settings.get("outro_trim_seconds", 2.3)), 1))
			self.trim_choice.SetSelection(2)
			for i, v in enumerate(self._trim_values):
				if v == cur_trim:
					self.trim_choice.SetSelection(i)
					break

			cur_ov = self._dl_settings.get("overlay_mode", "source_clean")
			self.overlay_choice.SetSelection(0)
			for i, (k, _) in enumerate(video_downloader.OVERLAY_MODES):
				if k == cur_ov:
					self.overlay_choice.SetSelection(i)
					break

			cur_fn = self._dl_settings.get("filename_mode", "clean_timestamp")
			self.fn_choice.SetSelection(0)
			for i, (k, _) in enumerate(video_downloader.FILENAME_MODES):
				if k == cur_fn:
					self.fn_choice.SetSelection(i)
					break

			p_id = self._priv_settings.get("private_device_id", "")
			p_name = self._priv_settings.get("private_device_name", "")
			self.priv_dev_choice.SetSelection(0)
			for i, (d_id, d_name) in enumerate(self._devices):
				if (p_id and d_id == p_id) or (p_name and d_name.lower() == p_name.lower()):
					self.priv_dev_choice.SetSelection(i)
					break

		def _on_browse(self, evt):
			dlg = wx.DirDialog(
				self,
				message="Chọn thư mục lưu video TikTok sạch:",
				defaultPath=self.dir_edit.GetValue().strip() or video_downloader.get_default_download_dir(),
			)
			if dlg.ShowModal() == wx.ID_OK:
				self.dir_edit.SetValue(dlg.GetPath())
			dlg.Destroy()

		def onSave(self):
			o_idx = max(0, self.outro_choice.GetSelection())
			t_idx = max(0, self.trim_choice.GetSelection())
			v_idx = max(0, self.overlay_choice.GetSelection())
			f_idx = max(0, self.fn_choice.GetSelection())

			dl_dir = self.dir_edit.GetValue().strip() or video_downloader.get_default_download_dir()
			new_dl = dict(self._dl_settings)
			new_dl.update({
				"download_dir": dl_dir,
				"prefer_hd": self.hd_cb.GetValue(),
				"ensure_h264": self.h264_cb.GetValue(),
				"outro_mode": video_downloader.OUTRO_MODES[o_idx][0],
				"outro_trim_seconds": float(self._trim_values[t_idx]),
				"overlay_mode": video_downloader.OVERLAY_MODES[v_idx][0],
				"strip_metadata": self.meta_cb.GetValue(),
				"filename_mode": video_downloader.FILENAME_MODES[f_idx][0],
				"auto_open_folder_after_download": self.open_after_cb.GetValue(),
				"auto_install_ffmpeg": self.auto_ff_cb.GetValue(),
				"speak_on_scroll": self.speak_scroll_cb.GetValue(),
			})
			video_downloader.save_download_settings(new_dl)

			if self._devices:
				p_idx = self.priv_dev_choice.GetSelection()
				if 0 <= p_idx < len(self._devices):
					p_id, p_name = self._devices[p_idx]
					new_priv = dict(self._priv_settings)
					new_priv["private_device_id"] = p_id
					new_priv["private_device_name"] = p_name
					audio_privacy.save_privacy_settings(new_priv)
else:
	KTikTokSettingsPanel = None
