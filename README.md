# Douyin Reaction AI

Dán link Douyin → AI xem hết video (hình, lời thoại tiếng Trung, chữ trên màn hình) → tóm tắt, giải thích văn hóa,
phụ đề tiếng Việt và lời reaction hài hước → (tùy chọn) tự edit thành video reaction có giọng AI.

Kế hoạch chi tiết: [Kế hoạch website AI reaction video Douyin (A→Z).md](<Kế hoạch website AI reaction video Douyin (A→Z).md>)

## Chạy trên máy

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .streamlit\secrets.toml.example .streamlit\secrets.toml   # rồi điền GEMINI_API_KEY
streamlit run app.py
```

Cần cài **ffmpeg** (`winget install ffmpeg` / `brew install ffmpeg`). Lấy API key ở aistudio.google.com → Get API key.

Thử không cần giao diện:

```bash
python test_local.py video.mp4                    # phân tích + phụ đề + reaction
python test_local.py https://v.douyin.com/xxxx    # tải từ Douyin
python test_local.py video.mp4 --video            # tạo luôn video reaction (output/)
python test_local.py video.mp4 --res HIGH --fps 2 # chữ nhỏ / cắt cảnh nhanh
```

## Cấu trúc

| File | Việc |
| --- | --- |
| `app.py` | Giao diện Streamlit, nối các phần |
| `downloader.py` | Link Douyin → .mp4 (nén 720p nếu nặng); file tải lên |
| `analyzer.py` | Bước 1: Gemini xem video → JSON phân tích |
| `reactor.py` | Bước 2: JSON → lời reaction (stream) |
| `subtitles.py` | Phụ đề .vtt / .srt / .ass |
| `prompts.py` | Prompt phân tích + 4 phong cách |
| `cache.py` | SQLite: phân tích, reaction, kịch bản, token, lượt dùng |
| `limits.py` | 5 video mới / người / ngày |
| `ai.py`, `config.py` | Gemini client, lỗi 429 thân thiện, đọc Secrets |
| `script_writer.py`, `tts.py`, `editor.py` | Giai đoạn 5: kịch bản edit → giọng đọc → video .mp4 |
| `pages/1_Tai_video.py` | Trang 📥 Tải video: 1 hoặc nhiều link → video gốc không logo, không nén + tiêu đề dịch tiếng Việt (+ phụ đề .srt nếu bật) → tải từng file hoặc .zip |
| `translator.py` | Dịch tiêu đề Douyin sang tiếng Việt; AI xem bản sao video để làm phụ đề .srt |

## Cấu hình (Secrets)

Xem `.streamlit/secrets.toml.example`. Đổi model/độ phân giải/hạn mức ở đó, không cần sửa code:
`MODEL_ANALYZE`, `MODEL_TEXT`, `MEDIA_RES` (mặc định LOW để tiết kiệm token), `FPS`, `THINKING_BUDGET`,
`MAX_SECONDS` (0 = không cắt), `MAX_DOWNLOAD_MB` (0 = không giới hạn), `DAILY_LIMIT`, `DOUYIN_API_URL` (máy chủ Douyin_TikTok_Download_API nếu tự chạy).

## Deploy lên Streamlit Community Cloud

1. `git push` code lên GitHub (kiểm tra `git status` không có `secrets.toml`, `.venv`, `*.mp4`).
2. share.streamlit.io → **Create app** → chọn repo, nhánh `main`, file `app.py`.
3. **Advanced settings**: Python 3.12, dán `GEMINI_API_KEY = "..."` vào ô **Secrets**.
4. **Deploy**. `packages.txt` tự cài ffmpeg trên server.

Lưu ý: Douyin có thể chặn server nước ngoài → dùng ô "Tải file .mp4 lên". Cache SQLite mất khi app ngủ.
Phần tạo video nên chạy trên máy của bạn (server miễn phí ~1GB RAM render chậm).

Font phụ đề: Be Vietnam Pro (SIL Open Font License, xem `fonts/OFL.txt`).
