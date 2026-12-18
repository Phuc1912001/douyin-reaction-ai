"""Bản phân tích → kịch bản edit (JSON) cho giai đoạn 5.

Một lần gọi AI trả về cả kịch bản lẫn lời reaction dạng chữ (tiết kiệm 1 lần gọi mỗi video).
"""
from __future__ import annotations

import hashlib
import re

import ai
import cache
import config
from analyzer import _seconds
from prompts import script_prompt, timing_prompt

LOAI = {"noi", "zoom", "chu_to", "dung_hinh"}
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


def reaction_tag(reaction: str | None) -> str:
    """Dấu vân tay của đoạn reaction: đổi reaction → viết lại kịch bản."""
    return hashlib.sha1(("v2|" + reaction.strip()).encode("utf-8")).hexdigest()[:12] if reaction else ""


def is_fresh(script: dict | None, reaction: str | None) -> bool:
    return bool(script) and script.get("tu_reaction", "") == reaction_tag(reaction)


def max_counts(duration: float) -> tuple[int, int]:
    """Số câu nói / hiệu ứng tối đa: 6 và 8 cho video ngắn, tăng thêm theo độ dài (~1 câu mỗi 10 giây)."""
    return max(6, int(duration / 10)), max(8, int(duration / 7))


def split_reaction(reaction: str) -> list[str]:
    """Đoạn reaction → các câu nguyên văn (bỏ emoji). Câu quá ngắn (< 4 chữ) gộp với câu cạnh nó trong cùng đoạn."""
    out: list[str] = []
    for para in re.split(r"\n+", _EMOJI.sub("", reaction or "")):
        para = re.sub(r"\s+", " ", para).strip()
        sents = [s.strip() for s in re.findall(r"[^.!?…]+(?:[.!?…]+|$)", para) if re.search(r"\w", s)]
        merged: list[str] = []
        carry = ""
        for s in sents:
            s = f"{carry} {s}".strip()
            carry = ""
            if len(s.split()) < 4:
                if merged:
                    merged[-1] = f"{merged[-1]} {s}"
                else:
                    carry = s
                continue
            merged.append(s)
        if carry:
            merged.append(carry)
        out += merged
    return out


def _nums(v) -> list[int]:
    if isinstance(v, (int, float, str)):
        v = [v]
    out = []
    for x in v or []:
        try:
            out.append(int(float(x)))
        except (TypeError, ValueError):
            pass
    return out


def assemble(raw: dict, sentences: list[str], duration: float) -> dict:
    """Ghép câu nguyên văn vào mốc giây AI chọn. Câu AI quên → theo nhóm trước; giờ lùi → giữ thứ tự.
    AI dồn hết vào đầu video → giãn đều theo độ dài chữ."""
    n = len(sentences)
    anchor: dict[int, float] = {}
    others = []
    for e in raw.get("su_kien") or []:
        if not isinstance(e, dict):
            continue
        if e.get("loai") == "noi":
            t = _seconds(e.get("giay"))
            for k in _nums(e.get("cau_so")):
                if 1 <= k <= n and k not in anchor:
                    anchor[k] = t
        else:
            others.append(e)

    times: list[float] = []
    prev = 0.0
    for k in range(1, n + 1):
        t = anchor.get(k, prev)
        t = max(t, prev)
        times.append(t)
        prev = t
    if times:
        times[0] = 0.0
    last = max(times) if times else 0
    if n > 2 and duration > 30 and last < duration * 0.45:
        # dồn đầu video → rải theo độ dài chữ (câu dài chiếm nhiều thời gian hơn)
        lens = [len(s) for s in sentences]
        total = sum(lens)
        acc, times = 0, []
        for ln in lens:
            times.append(round(duration * 0.92 * acc / total, 2))
            acc += ln

    groups: list[tuple[float, list[str]]] = []
    for t, s in zip(times, sentences):
        if groups and abs(groups[-1][0] - t) < 0.01:
            groups[-1][1].append(s)
        else:
            groups.append((t, [s]))
    events = [{"giay": t, "loai": "noi", "cau": " ".join(ss)} for t, ss in groups] + others
    return {**raw, "su_kien": events}


def _clean(e: dict) -> dict:
    """Bỏ ô trống (None/NaN) mà bảng sửa kịch bản có thể trả về."""
    return {k: v for k, v in e.items() if v is not None and not (isinstance(v, float) and v != v) and v != ""}


def validate(script: dict, duration: float, layout: str = "9:16", full: bool = False) -> dict:
    """Ép kịch bản về dạng an toàn: đúng loại, mốc thời gian trong video, độ dài hợp lý."""
    out = {
        "layout": script.get("layout") if script.get("layout") in ("9:16", "16:9") else layout,
        "tieu_de": str(script.get("tieu_de") or "").strip()[:80],
        "loi_binh": str(script.get("loi_binh") or "").strip(),
        "su_kien": [],
        "tu_reaction": str(script.get("tu_reaction") or ""),
    }
    n_noi = n_fx = 0
    MAX_NOI, MAX_EFFECTS = max_counts(duration)
    if full or script.get("tu_reaction"):  # đọc đủ cả đoạn reaction: không giới hạn số câu
        MAX_NOI = 10_000
    for e in sorted(
        (_clean(e) for e in script.get("su_kien") or [] if isinstance(e, dict)),
        key=lambda e: _seconds(e.get("giay")),
    ):
        loai = e.get("loai")
        if loai not in LOAI:
            continue
        try:
            t = round(min(max(_seconds(e.get("giay")), 0.0), max(duration - 0.1, 0)), 2)
        except (TypeError, ValueError):
            continue
        item = {"giay": t, "loai": loai}
        if loai == "noi":
            cau = re.sub(r"\s+", " ", _EMOJI.sub("", str(e.get("cau") or ""))).strip()
            if not cau or n_noi >= MAX_NOI:
                continue
            item["cau"] = cau[:2000] if MAX_NOI > 1000 else cau[:220]
            n_noi += 1
        else:
            if n_fx >= MAX_EFFECTS:
                continue
            if loai == "chu_to":
                chu = str(e.get("chu") or "").strip()
                if not chu:
                    continue
                item["chu"] = chu[:40]
                item["keo_dai"] = 1.8
            else:
                try:
                    k = float(e.get("keo_dai") or 1.5)
                except (TypeError, ValueError):
                    k = 1.5
                item["keo_dai"] = round(min(max(k, 0.5), 3.0), 2)
            n_fx += 1
        out["su_kien"].append(item)
    return out


def write_script(analysis: dict, style: str, duration: float, layout: str = "9:16",
                 video_id: str = "", reaction: str | None = None) -> dict:
    """Viết kịch bản. Có reaction → lời đọc trong video lấy câu từ chính đoạn reaction đó."""
    duration = config.limit_duration(duration)
    sentences = split_reaction(reaction) if reaction else []
    if sentences:  # đọc NGUYÊN VĂN cả đoạn reaction: AI chỉ chọn giây
        prompt = timing_prompt(analysis, sentences, duration, layout)
        cfg = ai.make_config(json_mode=True, max_tokens=min(8192, 1500 + 40 * len(sentences)), temperature=0.3)
    else:
        prompt = script_prompt(analysis, style, duration, layout)
        cfg = ai.make_config(json_mode=True, max_tokens=2500, temperature=0.9)
    resp = ai.generate(config.MODEL_TEXT, prompt, cfg)
    cache.log_usage(video_id, "script", config.MODEL_TEXT, resp.usage_metadata)
    raw = ai.parse_json(resp.text)
    if sentences:
        raw = assemble(raw, sentences, duration)
    script = validate(raw, duration, layout, full=bool(sentences))
    if reaction:
        script["loi_binh"] = reaction.strip()
    script["tu_reaction"] = reaction_tag(reaction)
    if video_id:
        cache.save_script(video_id, style, script)
        if script["loi_binh"] and not cache.get_reaction(video_id, style):
            cache.save_reaction(video_id, style, script["loi_binh"])
    return script
