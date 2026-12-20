"""Dịch tiêu đề Douyin sang tiếng Việt bằng dịch vụ dịch máy miễn phí (không dùng AI, không cần key).

Thử Google Dịch trước, bị chặn thì sang MyMemory. Cả hai lỗi thì trả rỗng (giữ tiêu đề gốc).
Mỗi tiêu đề chỉ dịch 1 lần: kết quả lưu vào kho cùng video.
"""
from __future__ import annotations

import re

import requests

CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
TIMEOUT = 12


def _google(text: str) -> str:
    r = requests.get("https://translate.googleapis.com/translate_a/single",
                     params={"client": "gtx", "sl": "auto", "tl": "vi", "dt": "t", "q": text}, timeout=TIMEOUT)
    r.raise_for_status()
    return "".join(seg[0] for seg in r.json()[0] if seg and seg[0])


def _mymemory(text: str) -> str:
    r = requests.get("https://api.mymemory.translated.net/get",
                     params={"q": text[:480], "langpair": "zh-CN|vi"}, timeout=TIMEOUT)
    r.raise_for_status()
    d = r.json()
    if str(d.get("responseStatus")) != "200" or d.get("quotaFinished"):
        raise RuntimeError(d.get("responseDetails") or "MyMemory hết lượt")
    out = d["responseData"]["translatedText"] or ""
    if CJK.search(out) or "MYMEMORY WARNING" in out.upper():
        raise RuntimeError("MyMemory không dịch được")
    return out


def _fix_hashtags(text: str) -> str:
    """'#Hài hước #Song Tử' → '#Hàihước #SongTử' (khoảng trắng trong hashtag làm nó gãy khi đăng)."""
    head, sep, tail = text.partition("#")
    if not sep:
        return text
    # hashtag dài quá 4 chữ thì chắc có lẫn câu thường phía sau → giữ nguyên, không ghép
    tags = [re.sub(r"\s+", "", t) if len(t.split()) <= 4 else t.strip() for t in tail.split("#") if t.strip()]
    return (head.rstrip() + " " + " ".join("#" + t for t in tags)).strip()


def to_vi(text: str) -> str:
    """Tiếng Việt của tiêu đề; không có chữ Trung/Nhật/Hàn hoặc dịch lỗi thì trả rỗng."""
    text = (text or "").strip()
    if not text or not CJK.search(text):
        return ""
    for engine in (_google, _mymemory):
        try:
            out = re.sub(r"\s+", " ", engine(text)).strip()
            if out:
                return _fix_hashtags(out)
        except Exception:  # noqa: BLE001  dịch vụ này lỗi → thử dịch vụ kia
            continue
    return ""
