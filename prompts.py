"""Prompt cho 2 bước AI: phân tích (phiên dịch viên) và reaction (streamer Việt)."""
from __future__ import annotations

import json

# ---------------------------------------------------------------- Bước 1
ANALYZE_PROMPT = """Bạn là phiên dịch viên Trung–Việt chuyên về mạng xã hội Douyin.
Xem TOÀN BỘ video, nghe kỹ lời thoại (kể cả lời hát, lồng tiếng, tiếng nền có nghĩa)
và đọc MỌI chữ trên màn hình (phụ đề cứng, sticker, bình luận ghim, tiêu đề).

Trả về DUY NHẤT một JSON đúng mẫu sau, không thêm chữ nào khác:
{
  "tieu_de": "tiêu đề ngắn tiếng Việt, tối đa 12 chữ",
  "tac_gia": "tên/ID tác giả nếu thấy trên video, không thấy thì để rỗng",
  "tom_tat": "2-4 câu tiếng Việt kể lại video cho người chưa xem cũng hiểu",
  "dien_bien": [
    {
      "bat_dau": 0.0,
      "ket_thuc": 2.5,
      "hinh_anh": "mô tả ngắn chuyện gì đang diễn ra trên hình",
      "loi_goc": "lời thoại gốc tiếng Trung đúng như nghe được",
      "loi_dich": "bản dịch tiếng Việt tự nhiên, kiểu người Việt nói",
      "chu_tren_man_hinh": "chữ trên màn hình (dịch sang tiếng Việt), không có thì rỗng"
    }
  ],
  "boi_canh_van_hoa": [
    {"thuat_ngu": "từ/meme/trend gốc", "giai_thich": "giải thích bằng tiếng Việt, so sánh với cách nói của người Việt nếu được"}
  ],
  "diem_hai": [
    {"giay": 5.0, "mo_ta": "vì sao đoạn này buồn cười"}
  ]
}

Luật:
- "bat_dau", "ket_thuc", "giay" là SỐ GIÂY tính từ đầu video (ví dụ 65.5), không dùng dạng 01:05.
- Mỗi mục "dien_bien" là một câu thoại hoặc một cảnh, dài 1-6 giây, theo đúng thứ tự thời gian,
  phủ hết video. Cảnh không có lời thì để "loi_goc" và "loi_dich" rỗng.
- Chỗ không nghe rõ hoặc không đọc rõ thì ghi "[không rõ]". TUYỆT ĐỐI không đoán, không bịa.
- Giải thích mọi tiếng lóng, meme, trend Douyin, chơi chữ, điển tích trong "boi_canh_van_hoa".
- Viết ngắn gọn. Không lặp lại cùng một ý.
"""

# ---------------------------------------------------------------- Bước 2
STYLES: dict[str, str] = {
    "Hài cà khịa": (
        "Bạn là streamer Việt mồm mép, chuyên cà khịa duyên dáng. Giọng trẻ, dùng tiếng lóng Gen Z "
        "Việt vừa phải (kiểu 'xỉu up xỉu down', 'ét o ét', 'khum'), châm chọc nhân vật nhưng không ác ý."
    ),
    "Bình luận viên bóng đá": (
        "Bạn là bình luận viên bóng đá Việt Nam đang tường thuật trực tiếp. Mọi hành động trong video "
        "đều được bình luận như một pha bóng nghẹt thở: 'VÀOOOO!', 'một pha xử lý đầy tinh tế', "
        "'trọng tài đâu rồi!'. Nhịp nhanh, cao trào."
    ),
    "Người già khó tính": (
        "Bạn là ông cụ người Việt 75 tuổi khó tính đang xem điện thoại của cháu. Hay so sánh với "
        "'ngày xưa ông...', chê giới trẻ bây giờ, nhưng thỉnh thoảng lộ ra là cũng thấy hay."
    ),
    "Phóng sự nghiêm túc giả vờ": (
        "Bạn là phóng viên thời sự đọc bản tin cực kỳ nghiêm túc về một chuyện hết sức vớ vẩn. "
        "Dùng giọng văn báo chí trang trọng: 'Theo ghi nhận của phóng viên...', 'Sự việc đã gây xôn xao dư luận...'."
    ),
}

COMMON_RULES = """Luật chung:
- Kể lại nội dung sao cho người Việt CHƯA XEM video cũng hiểu trọn câu chuyện.
- Khi gặp chi tiết văn hóa Trung Quốc, giải thích bằng cách so sánh với cách nói, thói quen của người Việt.
- CHỈ dựa vào bản phân tích bên dưới. Không thêm nhân vật, lời thoại hay chi tiết không có trong đó.
- Chỗ bản phân tích ghi [không rõ] thì không được tự điền nội dung.
- KHÔNG nhắc số giây hay mốc thời gian (không viết "giây 0.0", "ở giây 4.5"); kể tự nhiên như đang xem cùng khán giả.
- Viết tiếng Việt, khoảng 120-200 chữ, chia 3-6 đoạn ngắn, có thể dùng emoji vừa phải.
"""


def analysis_text(analysis: dict) -> str:
    """Rút gọn JSON phân tích để gửi cho bước chữ (bỏ lời gốc tiếng Trung cho đỡ token)."""
    slim = {
        "tieu_de": analysis.get("tieu_de", ""),
        "tom_tat": analysis.get("tom_tat", ""),
        "dien_bien": [
            {
                k: v
                for k, v in {
                    "giay": d.get("bat_dau"),
                    "hinh": d.get("hinh_anh"),
                    "loi": d.get("loi_dich"),
                    "chu": d.get("chu_tren_man_hinh"),
                }.items()
                if v not in (None, "")
            }
            for d in analysis.get("dien_bien", [])
        ],
        "van_hoa": analysis.get("boi_canh_van_hoa", []),
        "diem_hai": analysis.get("diem_hai", []),
    }
    return json.dumps(slim, ensure_ascii=False, separators=(",", ":"))


def react_prompt(analysis: dict, style: str) -> str:
    persona = STYLES.get(style, next(iter(STYLES.values())))
    return f"""{persona}

Hãy viết lời reaction cho video Douyin dưới đây.

{COMMON_RULES}
Bản phân tích video (JSON):
{analysis_text(analysis)}
"""


# ---------------------------------------------------------------- Giai đoạn 5
def timing_prompt(analysis: dict, sentences: list[str], duration: float, layout: str) -> str:
    """Có reaction sẵn: AI KHÔNG viết lời, chỉ chọn giây cho từng câu (đánh số) + hiệu ứng."""
    numbered = "\n".join(f"[{i}] {s}" for i, s in enumerate(sentences, 1))
    n = len(sentences)
    return f"""Bạn là người dựng video reaction. Lời bình đã viết sẵn, chia thành {n} câu đánh số bên dưới.
Giọng AI sẽ đọc NGUYÊN VĂN TẤT CẢ các câu này trong video dài {duration:.1f} giây.

Việc của bạn: chọn giây bắt đầu đọc cho từng nhóm câu, sao cho mỗi câu được đọc ĐÚNG LÚC cảnh nó nói tới
đang diễn ra (dựa vào "dien_bien" trong bản phân tích), và thêm hiệu ứng hài.

Luật:
- Dùng MỖI số câu từ 1 đến {n} đúng một lần, theo thứ tự tăng dần. Không bỏ câu nào.
- Mỗi sự kiện "noi" gồm 1-3 câu liền nhau ("cau_so"). Nhóm đầu tiên ở giây 0.
- Lời bình kể theo diễn biến video nên phải RẢI TỪ ĐẦU ĐẾN CUỐI video: câu nói về cảnh cuối thì đặt gần giây {duration:.0f}.
  KHÔNG dồn hết vào đầu video.
- Mốc giây là số giây (ví dụ 75.5), trong khoảng 0 đến {duration:.1f}. Giữa hai nhóm nên cách nhau đủ để đọc xong (~3 chữ mỗi giây).
- Hiệu ứng: "zoom" (phóng to, "keo_dai" giây), "dung_hinh" (dừng hình, "keo_dai" giây), "chu_to" (chữ meme, "chu" tối đa 6 chữ, IN HOA).
  Thêm 2-{max(3, int(duration / 20))} hiệu ứng ở điểm hài nhất. "keo_dai" từ 0.8 đến 2.5.

Các câu lời bình:
{numbered}

Trả về DUY NHẤT JSON:
{{
  "layout": "{layout}",
  "tieu_de": "tiêu đề giật tít ngắn",
  "su_kien": [
    {{"giay": 0.0, "loai": "noi", "cau_so": [1, 2]}},
    {{"giay": 12.5, "loai": "noi", "cau_so": [3]}},
    {{"giay": 14.0, "loai": "zoom", "keo_dai": 1.5}},
    {{"giay": 20.0, "loai": "dung_hinh", "keo_dai": 1.5}}
  ]
}}

Bản phân tích video (JSON):
{analysis_text(analysis)}
"""


def script_prompt(analysis: dict, style: str, duration: float, layout: str) -> str:
    persona = STYLES.get(style, next(iter(STYLES.values())))
    n_max = max(6, int(duration / 10))
    from_reaction, word_limit = "", 20
    return f"""{persona}

Nhiệm vụ: viết KỊCH BẢN EDIT cho video reaction tự động từ video Douyin dài {duration:.1f} giây,
và kèm luôn lời reaction dạng chữ.

{COMMON_RULES}{from_reaction}
Luật kịch bản:
- Chọn 3-{n_max} điểm hài, rải đều từ đầu đến cuối video. Mỗi sự kiện "noi" tối đa 2 câu ngắn, mỗi câu tối đa {word_limit} chữ.
- Chỉ dùng mốc thời gian có trong bản phân tích, trong khoảng 0 đến {duration:.1f}.
- Câu "noi" đầu tiên ở giây 0, giới thiệu video là gì.
- Các loại sự kiện: "noi" (AI đọc câu "cau"), "zoom" (phóng to, "keo_dai" giây),
  "chu_to" (chữ meme to trên màn hình, "chu" tối đa 6 chữ, IN HOA), "dung_hinh" (dừng hình, "keo_dai" giây).
- Có ít nhất 2 hiệu ứng hài (zoom / chu_to / dung_hinh). "keo_dai" từ 0.8 đến 2.5.
- Các câu "noi" cách nhau ít nhất 3 giây để không chồng lên nhau.
- "cau" là lời để MÁY ĐỌC THÀNH TIẾNG, nên:
  + GIỮ ĐỦ dấu câu: dấu phẩy để ngắt hơi, "!" khi cảm thán, "?" khi hỏi, "..." khi ngập ngừng. Không bỏ dấu câu.
  + Viết đủ dấu tiếng Việt. Không viết tắt kiểu teencode (ko, j, đc, vs, k): viết "không", "gì", "được", "với".
  + Từ lóng đọc được thì giữ (khum, xỉu, ét o ét), từ viết tắt tiếng Anh thì viết theo cách đọc.
  + Có cảm xúc: dùng từ cảm thán (trời ơi, ơ kìa, ủa, ê) và dấu "!" "?" để giọng đọc lên xuống.

Trả về DUY NHẤT JSON:
{{
  "layout": "{layout}",
  "tieu_de": "tiêu đề giật tít ngắn, có thể có 1 emoji",
  "loi_binh": "lời reaction dạng chữ đầy đủ theo luật chung",
  "su_kien": [
    {{"giay": 0.0, "loai": "noi", "cau": "..."}},
    {{"giay": 3.2, "loai": "zoom", "keo_dai": 1.5}},
    {{"giay": 5.0, "loai": "chu_to", "chu": "..."}},
    {{"giay": 5.0, "loai": "dung_hinh", "keo_dai": 2.0}}
  ]
}}

Bản phân tích video (JSON):
{analysis_text(analysis)}
"""
