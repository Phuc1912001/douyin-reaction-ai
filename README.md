# Douyin Downloader + kho video

Dán link Douyin rồi nhấn **Enter** → web lấy video **gốc, không logo, không nén**, dịch tiêu đề sang tiếng Việt và **lưu vào kho** (không tải về máy bạn)
→ mỗi video có nút xem, **tải về máy** và xóa. Việc chạy nền trên server: **đóng web vẫn chạy tiếp**. Không dùng AI.

Kho lưu lâu dài là dataset **riêng tư** trên Hugging Face (free ~100GB), có mật khẩu.
Chưa cài kho thì video chỉ giữ tạm trên server và mất khi app khởi động lại.

## Chạy trên máy

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .streamlit\secrets.toml.example .streamlit\secrets.toml   # rồi điền HF_TOKEN, APP_PASSWORD
streamlit run app.py
```

Cần cài **ffmpeg** (`winget install ffmpeg` / `brew install ffmpeg`) để đọc độ dài / kích thước video.

## Cấu trúc

| File | Việc |
| --- | --- |
| `app.py` | Giao diện: mật khẩu → ô dán link (Enter là thêm vào hàng chờ) → hàng chờ tự cập nhật → kho: xem / tải về máy / xóa |
| `jobs.py` | Hàng chờ chạy nền trên server (đóng web vẫn chạy); server khởi động lại thì link chưa xong sẽ mất |
| `downloader.py` | Link Douyin → .mp4 gốc không logo; ffprobe đọc thông tin video |
| `translate.py` | Dịch tiêu đề sang tiếng Việt bằng Google Dịch / MyMemory miễn phí (không AI, không key) |
| `auth.py` | Mật khẩu vào web + nhớ đăng nhập 30 ngày (cookie có chữ ký, không chứa mật khẩu; đổi APP_PASSWORD là mọi máy phải đăng nhập lại) |
| `storage.py` | Kho video trên Hugging Face: lưu, liệt kê, tải về, xóa vĩnh viễn |
| `config.py` | Đọc Secrets, tìm ffmpeg |

## Kho video (Hugging Face)

Streamlit Cloud xóa file mỗi khi app khởi động lại, nên video lưu lâu dài nằm ở một dataset **riêng tư** trên Hugging Face.

1. Đăng ký huggingface.co (free, không cần thẻ) → **Settings → Access Tokens → Create new token**, loại **Write**.
2. Thêm vào Secrets: `HF_TOKEN = "hf_..."` và `APP_PASSWORD = "..."` (mật khẩu vào web).
3. App tự tạo dataset riêng tư `<tài khoản>/douyin-videos`: `videos/<id>.mp4` + `index.json`.

Xóa video trong app sẽ xóa vĩnh viễn file trên Hugging Face để trả lại dung lượng.

## Deploy lên Streamlit Community Cloud

1. `git push` code lên GitHub (kiểm tra `git status` không có `secrets.toml`, `.venv`, `*.mp4`).
2. share.streamlit.io → **Create app** → chọn repo, nhánh `main`, file `app.py`.
3. **Advanced settings**: Python 3.12, dán `HF_TOKEN` và `APP_PASSWORD` vào ô **Secrets**.
4. **Deploy**. `packages.txt` tự cài ffmpeg trên server.
