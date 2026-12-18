# Kế hoạch website AI reaction video Douyin (A→Z)

Dec 18, 2026 · @phuc

## Tổng quan

Mục tiêu: một website miễn phí 100%. Người dùng dán link video Douyin, AI xem hết video (hình, lời nói tiếng Trung, chữ trên màn hình) rồi viết reaction hài hước bằng tiếng Việt, kèm phụ đề Việt, để người Việt hiểu trọn nội dung, rồi tự động edit thành video reaction có giọng AI. Thời gian làm khoảng 4–5 tuần, mỗi ngày 1–2 tiếng.

| Phần | Công cụ | Chi phí |
| --- | --- | --- |
| Ngôn ngữ | Python 3.11+ | 0đ |
| Giao diện web | Streamlit | 0đ |
| AI xem video | Gemini Flash qua thư viện `google-genai` (gói miễn phí) | 0đ |
| Tải video Douyin | Douyin\_TikTok\_Download\_API (mã nguồn mở) | 0đ |
| Dự phòng | Người dùng tải file .mp4 lên trực tiếp | 0đ |
| Lưu kết quả (cache) | SQLite | 0đ |
| Quản lý code | GitHub | 0đ |
| Hosting | Streamlit Community Cloud | 0đ |

*Diagram: Link cũ trả kết quả ngay, link mới đi qua 2 bước AI (luồng xử lý · 6 bước, 1 lối tắt cache)*

Link mới đi qua tải video, phân tích, rồi reaction. Link đã có trong cache thì bỏ qua AI và hiện kết quả ngay.

Giới hạn của gói miễn phí: app ngủ sau 12 giờ không có ai truy cập, RAM khoảng 1GB, và Gemini miễn phí chỉ cho vài chục đến vài trăm lượt mỗi ngày (xem con số thật trong Google AI Studio). Không cần thẻ thanh toán cho tới giai đoạn 5.

## Bước A: Chuẩn bị môi trường (1 ngày)

Cài đủ công cụ và lấy API key trong 1 ngày, chưa cần viết code.

- [ ] Cài **Python 3.11+** từ python.org. Trên Windows nhớ tích ô “Add Python to PATH”.
- [ ] Cài **VS Code** và extension Python.
- [ ] Cài **Git** và tạo tài khoản **GitHub**.
- [ ] Cài **ffmpeg** (dùng để cắt và nén video). Windows: `winget install ffmpeg`. macOS: `brew install ffmpeg`.
- [ ] Vào **aistudio.google.com**, đăng nhập Google, bấm “Get API key” rồi tạo key. Không chia sẻ key cho ai.
- [ ] Trong AI Studio, xem trang Rate limit để biết hạn mức miễn phí của bạn (số lượt mỗi phút và mỗi ngày).
- [ ] Tạo thư mục dự án và môi trường ảo:

```bash
mkdir douyin-reaction && cd douyin-reaction
python -m venv .venv
# Windows: .venv\Scripts\activate   |  macOS/Linux: source .venv/bin/activate
pip install streamlit google-genai requests
```

Kiểm tra: chạy `streamlit hello`, thấy trang demo mở ra trong trình duyệt là xong.

## Cấu trúc dự án

Mỗi file làm đúng một việc, nên khi lỗi ở đâu chỉ cần sửa file đó.

```
douyin-reaction/
├── app.py              # giao diện Streamlit, nối các phần lại
├── downloader.py       # link Douyin → file .mp4
├── analyzer.py         # Bước 1: Gemini xem video → JSON phân tích
├── reactor.py          # Bước 2: JSON phân tích → lời reaction tiếng Việt
├── subtitles.py        # JSON phân tích → file phụ đề .srt/.vtt
├── prompts.py          # prompt phân tích + các phong cách bình luận
├── cache.py            # SQLite: link đã xử lý thì trả ngay
├── limits.py           # giới hạn số lượt mỗi người mỗi ngày
├── requirements.txt    # danh sách thư viện để server tự cài
├── packages.txt        # ffmpeg (Streamlit Cloud đọc file này)
├── .gitignore          # chặn .venv, secrets, video tạm
└── .streamlit/
    └── secrets.toml    # GEMINI_API_KEY — KHÔNG đẩy lên GitHub
```

File `.gitignore` tối thiểu:

```
.venv/
.streamlit/secrets.toml
*.mp4
cache.db
```

## Bước B — Giai đoạn 1: AI hiểu video và bình luận (4–5 ngày)

Làm phần này trước vì nó quyết định web có hay hay không. Thử với file .mp4 có sẵn trên máy, chưa cần tải từ Douyin. AI làm 2 bước: **phân tích** (phiên dịch viên) rồi mới **reaction** (streamer Việt), để ít bịa và người Việt hiểu đủ nội dung.

### 1. analyzer.py — Bước phân tích

- [ ] Upload video lên Gemini Files API, chờ trạng thái ACTIVE.
- [ ] Yêu cầu trả về JSON (`response_mime_type="application/json"`) gồm: tóm tắt, diễn biến theo mốc thời gian (hình ảnh, lời gốc tiếng Trung, bản dịch Việt, chữ trên màn hình), bối cảnh văn hóa và tiếng lóng, các điểm hài.
- [ ] Video nhịp nhanh: tăng lên 2–5 khung hình/giây (`VideoMetadata(fps=...)`). Chữ nhỏ: bật `media_resolution` cao.
- [ ] Dặn rõ: chỗ không nghe rõ thì ghi `[không rõ]`, không đoán.

```python
import time, json
from google import genai
from google.genai import types

client = genai.Client(api_key=API_KEY)

def analyze(path: str, fps: int = 2) -> dict:
    f = client.files.upload(file=path)
    while f.state.name == "PROCESSING":
        time.sleep(2)
        f = client.files.get(name=f.name)
    resp = client.models.generate_content(
        model="gemini-2.5-flash",  # kiểm tra model miễn phí hiện tại trong AI Studio
        contents=[
            types.Part(
                file_data=types.FileData(file_uri=f.uri, mime_type=f.mime_type),
                video_metadata=types.VideoMetadata(fps=fps),
            ),
            ANALYZE_PROMPT,
        ],
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    client.files.delete(name=f.name)
    return json.loads(resp.text)
```

### 2. prompts.py — Prompt

- [ ] `ANALYZE_PROMPT`: “Bạn là phiên dịch viên Trung–Việt. Xem toàn bộ video, nghe kỹ lời thoại và đọc mọi chữ trên màn hình. Trả về JSON theo mẫu… Giải thích mọi tiếng lóng, meme, trend Douyin.”
- [ ] 4 phong cách reaction: Hài cà khịa, Bình luận viên bóng đá, Người già khó tính, Phóng sự nghiêm túc giả vờ.
- [ ] Luật chung cho mọi phong cách: kể lại nội dung cho người chưa xem cũng hiểu, giải thích văn hóa Trung bằng cách so sánh với cách nói của người Việt, chỉ dựa vào bản phân tích, không thêm chi tiết không có trong video.

### 3. reactor.py — Bước reaction

- [ ] Nhận JSON phân tích và phong cách, gọi `generate_content_stream` để chữ hiện từng dòng.
- [ ] Bước này chỉ gửi chữ, không gửi lại video, nên rất nhẹ và nhanh.

### 4. subtitles.py — Phụ đề tiếng Việt

- [ ] Chuyển `dien_bien` (mốc thời gian + bản dịch) thành file .vtt để phát cùng video.

**Xong giai đoạn 1 khi:** chạy `python test_local.py video.mp4` ra bản phân tích đúng nội dung, có phụ đề Việt và lời reaction đọc thấy buồn cười. Thử với ít nhất 10 video khác nhau.

## Bước C — Giai đoạn 2: Tải video từ link Douyin (2–3 ngày)

Mục tiêu: dán link vào là có file .mp4, và luôn có đường lùi là tải file lên khi Douyin chặn.

- [ ] Chạy thử **Douyin\_TikTok\_Download\_API** (github.com/Evil0ctal/Douyin\_TikTok\_Download\_API) trên máy, xem nó trả về link video không watermark ra sao.
- [ ] Viết `downloader.py`: tách link từ đoạn text chia sẻ (regex tìm `https://v.douyin.com/...` hoặc `douyin.com/video/...`), gọi công cụ để lấy link video, rồi tải về thư mục tạm.
- [ ] Giới hạn video dưới 3 phút và dưới 50MB. Video dài hơn thì báo lỗi hoặc dùng ffmpeg cắt 3 phút đầu.
- [ ] Nếu file nặng, nén bằng ffmpeg trước khi gửi Gemini: `ffmpeg -i in.mp4 -vf scale=-2:720 -preset veryfast out.mp4`.
- [ ] Báo lỗi dễ hiểu cho 3 trường hợp: link sai, video riêng tư hoặc đã xóa, Douyin chặn.
- [ ] **Đường lùi:** khi tải thất bại thì hiện ô “Tải file .mp4 lên” (`st.file_uploader`). Luồng phía sau giữ nguyên.
- [ ] Xóa file video tạm ngay sau khi phân tích xong, vì server miễn phí rất ít dung lượng.

Nếu bản mã nguồn mở hay lỗi, có thể chuyển sang dịch vụ Apify (khoảng $3–5 cho 1.000 video). Cách này không còn miễn phí nên để sau.

**Xong giai đoạn 2 khi:** dán 10 link khác kiểu nhau (link rút gọn, link đầy đủ, text chia sẻ) đều tải được, hoặc báo lỗi rõ ràng.

## Bước D — Giai đoạn 3: Giao diện Streamlit và các mẹo “mượt” (3–4 ngày)

AI mất 10–30 giây cho mỗi video, nên để web có cảm giác mượt thì phải luôn cho người dùng thấy tiến trình và không bắt AI làm lại việc đã làm.

**Giao diện**

- [ ] Ô dán link, menu chọn phong cách, nút “Reaction!”. Có thêm ô tải file lên làm đường lùi.
- [ ] Bố cục 2 cột (`st.columns`): video kèm phụ đề Việt bên trái; tóm tắt, mục “Giải thích văn hóa” và lời reaction bên phải.
- [ ] Trạng thái từng bước bằng `st.status`: Đang tải video… → AI đang xem… → AI đang bình luận…
- [ ] Lời reaction chạy từng dòng bằng `st.write_stream`.
- [ ] Nút copy và nút tải lời bình, tải file phụ đề .vtt.
- [ ] Nút “Đổi phong cách”: chỉ chạy lại bước 2 trên bản phân tích đã lưu, nên ra kết quả ngay.

**Mẹo mượt và tiết kiệm quota**

- [ ] `cache.py`: lưu bản phân tích theo ID video và lời reaction theo (ID video, phong cách) vào SQLite. Link đã có thì trả kết quả ngay, không gọi AI.
- [ ] Dùng `@st.cache_resource` cho Gemini client để không phải khởi tạo lại mỗi lần bấm.
- [ ] `limits.py`: mỗi phiên tối đa 5 video/ngày (lưu trong `st.session_state` và SQLite), để vài người không dùng hết quota chung.
- [ ] Khi Gemini báo lỗi 429 (hết quota), hiện thông báo thân thiện: “Hôm nay AI mệt rồi, quay lại sau nhé”, thay vì để web bị lỗi.
- [ ] Trang chủ có sẵn 3–5 video mẫu đã cache, để người mới vào xem được ngay không phải chờ.

**Xong giai đoạn 3 khi:** chạy `streamlit run app.py` trên máy, cả quy trình chạy trọn vẹn, và mở lại link cũ thì kết quả hiện ngay dưới 1 giây.

## Bước E — Giai đoạn 4: Deploy miễn phí lên Streamlit Community Cloud (1 ngày)

Streamlit Community Cloud lấy code trực tiếp từ GitHub và tự deploy lại mỗi lần bạn `git push`. Web có địa chỉ dạng `ten-ban.streamlit.app`.

### E1. Chuẩn bị file cho server

`requirements.txt` (thư viện Python):

```
streamlit
google-genai
requests
```

`packages.txt` (phần mềm hệ thống, server tự cài bằng apt):

```
ffmpeg
```

Trong code, đọc key từ Secrets chứ không viết thẳng vào code:

```python
import streamlit as st
API_KEY = st.secrets["GEMINI_API_KEY"]
```

Khi chạy trên máy, tạo file `.streamlit/secrets.toml` chứa dòng `GEMINI_API_KEY = "key-của-bạn"`. File này đã nằm trong `.gitignore`.

### E2. Đẩy code lên GitHub

1. Tạo repo mới trên github.com, ví dụ `douyin-reaction` (để Private cũng được).
2. Trong thư mục dự án, chạy:

```bash
git init
git add .
git status          # KIỂM TRA: không được thấy secrets.toml, .venv hay file .mp4
git commit -m "Ban dau tien"
git branch -M main
git remote add origin https://github.com/<ten-ban>/douyin-reaction.git
git push -u origin main
```

### E3. Tạo app trên Streamlit Cloud

1. Vào **share.streamlit.io**, đăng nhập bằng tài khoản GitHub và cho phép truy cập repo.
2. Bấm **Create app** → chọn deploy từ GitHub.
3. Chọn repo `douyin-reaction`, nhánh `main`, file chính `app.py`.
4. Đặt tên miền con (App URL), ví dụ `douyin-reaction-vn`.
5. Mở **Advanced settings**: chọn Python 3.11 (hoặc 3.12), dán vào ô **Secrets** dòng `GEMINI_API_KEY = "key-của-bạn"`.
6. Bấm **Deploy**. Lần đầu mất vài phút để cài thư viện.

### E4. Kiểm tra sau khi deploy

- [ ] Mở web và thử ngay một link Douyin. Server ở nước ngoài nên Douyin có thể chặn. Nếu bị chặn thì tạm thời dùng chế độ tải file lên.
- [ ] Có lỗi thì bấm **Manage app** (góc dưới bên phải) để xem log.
- [ ] Thử trên điện thoại, xem bố cục 2 cột có bị vỡ không.
- [ ] Gửi link cho 5–10 bạn bè dùng thử và ghi lại góp ý.

### E5. Cập nhật và vận hành

- Sửa code → `git add . && git commit -m "..." && git push` → web tự cập nhật sau khoảng 1 phút.
- App ngủ sau 12 giờ không ai vào. Người truy cập sau đó bấm nút đánh thức và chờ khoảng 30 giây đến 1 phút.
- File SQLite trên Streamlit Cloud sẽ mất khi app ngủ hoặc khởi động lại. Lúc đầu chấp nhận điều này. Muốn giữ cache lâu dài thì chuyển sang một cơ sở dữ liệu online có gói miễn phí (như Supabase) ở giai đoạn 5.

**Xong giai đoạn 4 khi:** có link `*.streamlit.app` mà người khác mở trên điện thoại dùng được trọn vẹn.

## Bước F — Giai đoạn 5: Tự động edit video reaction (5–7 ngày)

Người dùng dán link, bấm “Tạo video”, vài phút sau tải về được file .mp4 đã edit xong: giọng AI đọc lời bình đúng mốc thời gian, phụ đề Việt, chữ meme, zoom vào điểm hài. Không cần chỉnh tay bước nào. Lúc đầu cho phần render chạy trên máy tính của bạn, vì server Streamlit miễn phí (khoảng 1GB RAM) render rất chậm.

### Luồng tự động

1. Dùng lại bản phân tích của Giai đoạn 1 (lời thoại, bản dịch, điểm hài theo mốc thời gian).
2. AI viết **kịch bản edit** dạng JSON.
3. Chuyển từng câu bình luận thành giọng đọc tiếng Việt.
4. Ghép giọng vào đúng giây, video gốc tự nhỏ tiếng khi AI nói.
5. Gắn phụ đề Việt, chữ meme, hiệu ứng zoom hoặc dừng hình.
6. Xuất .mp4 (dọc 9:16 hoặc ngang 16:9) và hiện nút tải về.

### File cần thêm

- `script_writer.py`: bản phân tích → kịch bản edit (JSON)
- `tts.py`: câu bình luận → file giọng đọc
- `editor.py`: ghép video, giọng, phụ đề, hiệu ứng → .mp4
- Thêm `edge-tts` và `pydub` vào `requirements.txt`

### Mẫu kịch bản edit

```json
{
  "layout": "9:16",
  "tieu_de": "Thử lòng bạn trai và cái kết 😂",
  "su_kien": [
    {"giay": 0.0, "loai": "noi", "cau": "Ê mọi người, chị này định thử lòng bạn trai nè"},
    {"giay": 3.2, "loai": "zoom", "keo_dai": 1.5},
    {"giay": 5.0, "loai": "chu_to", "chu": "ĐƯA LUÔN ĐIỆN THOẠI??"},
    {"giay": 5.0, "loai": "dung_hinh", "keo_dai": 2.0},
    {"giay": 5.0, "loai": "noi", "cau": "Trời ơi, chưa kịp diễn mà anh đã chuyển khoản rồi"}
  ]
}
```

### Việc cần làm

- [ ] **Kịch bản:** prompt yêu cầu AI chọn 3–6 điểm hài, mỗi câu nói không quá 2 câu ngắn. Chỉ dùng mốc thời gian có trong bản phân tích.
- [ ] **Giọng đọc:** `edge-tts` miễn phí, giọng `vi-VN-HoaiMyNeural` (nữ) hoặc `vi-VN-NamMinhNeural` (nam). Đây là công cụ không chính thức nên có thể ngừng hoạt động; khi đó thay bằng một dịch vụ TTS khác.
- [ ] **Ghép giọng đúng giây:** dùng `pydub` đặt từng câu vào vị trí, `AudioSegment.overlay(cau, position=ms)`, ra một file giọng duy nhất dài bằng video.
- [ ] **Câu nói dài hơn khoảng trống:** tự dừng hình video cho tới khi AI nói xong, hoặc tăng tốc giọng thêm 10–15%.
- [ ] **Nhỏ tiếng video gốc khi AI nói** (ducking) bằng bộ lọc `sidechaincompress` của ffmpeg.
- [ ] **Phụ đề Việt và chữ meme:** tạo file .ass (cho chọn font, màu, viền, vị trí), gắn cứng bằng bộ lọc `subtitles`. Font có dấu tiếng Việt, ví dụ Be Vietnam Pro.
- [ ] **Zoom và dừng hình:** bộ lọc `zoompan`/`crop` và `tpad` của ffmpeg, hoặc MoviePy nếu thấy dễ hơn.
- [ ] **Bố cục 9:16:** scale video về ngang 1080, nền mờ phía sau, tiêu đề trên cùng, phụ đề phía dưới. Tùy chọn: avatar nhân vật AI ở góc.
- [ ] **Giới hạn:** video tối đa 60 giây, xuất 720p, `-preset veryfast` để render nhanh.
- [ ] **Tùy chọn “Xem trước kịch bản”:** hiện lời bình để sửa vài câu trước khi render. Tắt đi thì chạy tự động 100%.
- [ ] **Chạy lô:** dán nhiều link, máy tự edit lần lượt, xong video nào hiện video đó.
- [ ] Luôn chèn dòng “Nguồn: @tác-giả-gốc trên Douyin” vào video.

### Lệnh ffmpeg mẫu (ducking + phụ đề)

```bash
ffmpeg -i goc.mp4 -i giong_ai.wav -filter_complex \
 "[1:a]asplit=2[sc][vo];[0:a][sc]sidechaincompress=threshold=0.05:ratio=8[duck];\
  [duck][vo]amix=inputs=2:duration=first[a];[0:v]subtitles=phude.ass[v]" \
 -map "[v]" -map "[a]" -c:v libx264 -preset veryfast -crf 23 ket_qua.mp4
```

### Chạy ở đâu

| Nơi render | Tốc độ (video 1 phút) | Ghi chú |
| --- | --- | --- |
| Máy tính của bạn | khoảng 1–3 phút | Miễn phí, ổn định. Nên làm trước |
| Streamlit Cloud | chậm, dễ quá tải | Chỉ dùng cho video ngắn, ít người dùng |
| Oracle Always Free | khá nhanh | Miễn phí, chạy 24/7, phải tự cài server |

**Xong giai đoạn 5 khi:** dán một link Douyin, không chỉnh tay gì, ra được file .mp4 có giọng AI đúng lúc, phụ đề Việt đọc rõ và ít nhất 2 hiệu ứng hài. Thử với 10 video.

## Bước G — Giai đoạn 6: Nâng cấp (sau khi web đã chạy ổn)

Chỉ làm khi đã có người dùng thật. Làm từ trên xuống theo độ đáng làm.

| Nâng cấp | Lợi ích | Chi phí |
| --- | --- | --- |
| Cache lâu dài bằng cơ sở dữ liệu online (Supabase) | Không mất kết quả khi app ngủ | 0đ (gói miễn phí) |
| Chuyển sang **Oracle Cloud Always Free** | Chạy 24/7, không ngủ, đủ mạnh để render video cho người khác dùng | 0đ, nhưng cần thẻ Visa để xác minh và phải tự quản lý server |
| Nạp tiền Gemini (bật thanh toán) | Hết giới hạn lượt miễn phí | Khoảng 100–700đ mỗi video 1 phút |
| Tự đăng video lên TikTok/YouTube qua API chính thức | Không phải tải về rồi đăng tay | 0đ, nhưng cần duyệt ứng dụng và tuân thủ quy định bản quyền |
| Đổi giao diện sang FastAPI + React | Đẹp, nhanh, nhiều người dùng cùng lúc | 0đ, nhưng phải học thêm |

Khi chuyển sang Oracle: tạo máy ảo Ubuntu → cài Python và ffmpeg → `git clone` repo → chạy Streamlit bằng `systemd` để tự khởi động → trỏ tên miền miễn phí qua Cloudflare Tunnel. Điều kiện gói miễn phí của Oracle hay thay đổi, nên đọc lại trang của họ trước khi đăng ký.

## Tiết kiệm token AI

Gần như toàn bộ token tốn ở bước AI xem video. Áp dụng các mục dưới đây, video 60 giây giảm từ khoảng 18.000 xuống còn khoảng 6.000–7.000 token, tức gói miễn phí xử lý được nhiều video hơn khoảng 3 lần. Các con số này là ước tính, hãy đo lại bằng `usage_metadata`.

| Cách | Áp dụng ở | Tiết kiệm |
| --- | --- | --- |
| Để `media_resolution` = LOW. Nếu đọc sai chữ trên màn hình thì mới chạy lại ở mức cao, riêng cho video đó | Bước 1 | khoảng 60–70% token video |
| Giữ 1 khung hình/giây, chỉ tăng với video cắt cảnh rất nhanh | Bước 1 | tránh nhân đôi token |
| Video tối đa 60 giây; ffmpeg cắt intro và đoạn im lặng | Tải video | 10–20% |
| Cache bản phân tích theo ID video; link trùng thì không gọi AI | Cache | 100% với link trùng |
| Đổi phong cách chỉ chạy lại bước chữ, không gửi lại video | Bước 2 | toàn bộ token video |
| Gộp lời reaction và kịch bản edit vào một lần gọi | Bước 2 + Giai đoạn 5 | bớt 1 lần gọi mỗi video |
| Tắt hoặc giới hạn thinking (`thinking_budget`) | Mọi lần gọi | phần token đầu ra ẩn, thường lớn |
| Đặt `max_output_tokens`, khóa JSON ngắn, câu bình luận tối đa 20 chữ | Mọi lần gọi | giảm token đầu ra |
| Bước 1 dùng Gemini Flash, bước 2 dùng Flash-Lite | Bước 2 | rẻ hơn cho việc viết chữ |
| Chạy lô không gấp qua Batch API | Chạy lô | giảm 50% chi phí khi trả phí |
| Giới hạn lượt mỗi người; chặn video quá dài và link trùng trước khi gọi AI | Giao diện | tránh lãng phí |

- [ ] Đặt `MODEL_ANALYZE`, `MODEL_TEXT`, `MEDIA_RES` trong Secrets để đổi nhanh mà không phải sửa code
- [ ] Ghi `usage_metadata` (token vào/ra) của mỗi lần gọi vào SQLite, xem video nào ngốn nhiều token
- [ ] So sánh LOW và mức mặc định trên 10 video, chỉ giữ mức cao nếu chất lượng khác biệt rõ

## Rủi ro và phương án dự phòng

Rủi ro lớn nhất là Douyin chặn server nước ngoài. Vì vậy chế độ tải file lên phải có ngay từ đầu.

| Rủi ro | Cách xử lý |
| --- | --- |
| Douyin chặn server ở Mỹ hoặc châu Âu | Cho người dùng tải file .mp4 lên trực tiếp |
| Công cụ tải video bị hỏng khi Douyin đổi cách hoạt động | Cập nhật bản mới; tạm thời dùng tải file lên |
| Hết quota Gemini miễn phí | Cache kết quả, giới hạn 5 lượt mỗi người, báo lỗi thân thiện; nếu cần thì nạp vài đô |
| Google giảm hạn mức gói miễn phí | Viết code để đổi tên model dễ dàng (đặt trong Secrets) |
| App ngủ sau 12 giờ | Chấp nhận lúc đầu; chuyển sang Oracle khi đông người dùng |
| AI dịch sai hoặc bịa chi tiết | Quy trình 2 bước, ghi `[không rõ]` thay vì đoán, hiện bản phân tích cho người xem tự kiểm tra |
| Lộ API key | Chỉ để key trong Secrets; lỡ lộ thì xóa key cũ trong AI Studio và tạo key mới |
| Bản quyền video | Luôn ghi nguồn và tên tác giả gốc, không tự động đăng lại video lên mạng xã hội |

## Checklist trước khi chia sẻ web

- [ ] API key không xuất hiện trong bất kỳ file nào trên GitHub
- [ ] Dán link Douyin chạy được trên server, hoặc tải file lên chạy được
- [ ] Phụ đề Việt khớp thời gian với video
- [ ] Link cũ mở lại ra kết quả ngay
- [ ] Hết quota thì hiện thông báo thân thiện, web không bị sập
- [ ] Dùng tốt trên điện thoại
- [ ] Mỗi kết quả đều ghi nguồn video gốc
