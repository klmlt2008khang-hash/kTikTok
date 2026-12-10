# kTikTok — Accessible TikTok Controller & Media Assistant for NVDA

- **Author & Publisher:** Nguyễn Văn Khang KIT (<K90421173@gmail.com>)
- **Add-on ID:** `kTikTok`
- **Version:** `3.3.0`
- **NVDA Compatibility:** `2022.1.0` – `2026.3.2`
- **License:** GNU General Public License v2.0 (`GPL v2`)

## Overview (English)

**kTikTok** is an accessibility add-on for NVDA that provides single-key navigation, playback control, clean H.264 MP4/MP3 media saving, independent per-app WASAPI volume control, and private headset speech routing across TikTok Web, Edge PWA, and the TikTok Windows App.

### Key Features
- **`NVDA + T` Single-Key Control Layer:** Navigate one video at a time using Arrow keys without redundant screen-reader chatter interrupting the video audio.
- **Instant O(1) Active Post Detection:** Identifies the active on-screen video without opening comment panels or moving keyboard focus.
- **Quick Engagement & Media Shortcuts:** `Space`/`K` (Play/Pause), `L` (Like), `C` (Comments), `I`/`X` (Creator & Caption Info), `D` (Save clean H.264 MP4 / slideshow video), `S` (Copy clean link / double-press for MP3), `1`–`9` (Switch TikTok sections).
- **Audio Privacy & Independent App Volume:** Route NVDA speech to a private headset while adjusting TikTok's application audio session independently via Windows Core Audio (WASAPI).

---

## Tổng quan (Tiếng Việt)

**kTikTok** là tiện ích trợ năng TikTok chuyên nghiệp cho NVDA do **Nguyễn Văn Khang KIT** sáng lập và phát triển. Nhấn `NVDA + T` khi mở TikTok để điều khiển bằng phím đơn, lướt từng video yên lặng bằng phím Mũi tên, nghe thông tin kênh/mô tả (`I`/`X`), tương tác nhanh (`Space`/`K`, `L`, `C`), tải video/ảnh trượt chuẩn MP4 H.264 (`D`/`S`), chỉnh âm lượng riêng và định tuyến giọng đọc NVDA ra tai nghe.

## Building from Source

```bash
python build_addon.py
```

## License

Copyright (C) 2026 Nguyễn Văn Khang KIT (<K90421173@gmail.com>). Released under the [GNU General Public License v2.0](https://www.gnu.org/licenses/gpl-2.0.html).
