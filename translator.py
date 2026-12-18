"""Dịch cho trang Tải video: tiêu đề Douyin → tiếng Việt, và phụ đề lời nói (.srt) bằng AI xem video."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import ai
import analyzer
import config
import downloader

CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")

TITLE_PROMPT = """Dịch tiêu đề video Douyin dưới đây sang tiếng Việt tự nhiên, kiểu người Việt hay viết trên mạng.
- Giữ nguyên emoji. @tên tài khoản giữ nguyên y như gốc, không dịch.
- Hashtag đổi thành hashtag tiếng Việt ngắn, phổ biến, đúng chính tả, viết liền có dấu, giữ dấu #
  (ví dụ #搞笑 → #hàihước, #打工人 → #dânvănphòng, #萌宠 → #thúcưng).
- Tên riêng tiếng Trung trong câu (người, địa danh) thì phiên âm Hán Việt, viết hoa (ví dụ 四川 → Tứ Xuyên).
- Chỉ trả về đúng câu đã dịch, không giải thích, không thêm ngoặc kép.

Tiêu đề: <<<{title}>>>"""


def _noop(*_a, **_k) -> None:
    pass


def translate_title(title: str, report=_noop) -> str:
    """Trả về tiêu đề tiếng Việt; tiêu đề rỗng thì trả rỗng."""
    title = (title or "").strip()
    if not title:
        return ""
    if not CJK.search(title):  # không có chữ Trung/Nhật/Hàn → khỏi dịch
        return title
    report(0.2, None, "AI đang dịch tiêu đề…", 4)
    resp = ai.generate(config.MODEL_ANALYZE, TITLE_PROMPT.format(title=title[:2000]),
                       ai.make_config(max_tokens=1024, temperature=0.3))
    text = (resp.text or "").strip().strip('"“”').strip()
    if not text:
        raise ai.AIError("AI không trả về bản dịch tiêu đề.")
    return re.sub(r"(?<=\S)#", " #", text)  # hashtag dính liền chữ trước → tách ra


def analyze_for_subtitles(path: str, video_id: str, report=_noop) -> dict:
    """AI xem video để dịch lời nói. Làm trên BẢN SAO nén nhẹ, giữ nguyên file gốc để người dùng tải."""
    src = Path(path)
    copy = src.with_name(src.stem + "_ai" + src.suffix)
    shutil.copyfile(src, copy)
    vf = None
    try:
        vf = downloader.prepare(str(copy), video_id,
                                report=lambda a, b=None, d="", e=None: report(a * 0.2, None, d, e))
        return analyzer.analyze(vf.path, video_id, duration=vf.duration,
                                report=lambda a, b=None, d="", e=None: report(0.2 + a * 0.8, None, d, e))
    finally:
        downloader.cleanup(str(copy), vf.path if vf else None)
