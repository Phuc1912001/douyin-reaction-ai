"""Bản phân tích → kịch bản edit (JSON) cho giai đoạn 5.

Một lần gọi AI trả về cả kịch bản lẫn lời reaction dạng chữ (tiết kiệm 1 lần gọi mỗi video).
"""
from __future__ import annotations

import hashlib
import re

import ai
import cache
import config
from prompts import script_prompt

LOAI = {"noi", "zoom", "chu_to", "dung_hinh"}
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


def reaction_tag(reaction: str | None) -> str:
    """Dấu vân tay của đoạn reaction: đổi reaction → viết lại kịch bản."""
    return hashlib.sha1(reaction.strip().encode("utf-8")).hexdigest()[:12] if reaction else ""


def is_fresh(script: dict | None, reaction: str | None) -> bool:
    return bool(script) and script.get("tu_reaction", "") == reaction_tag(reaction)


def max_counts(duration: float) -> tuple[int, int]:
    """Số câu nói / hiệu ứng tối đa: 6 và 8 cho video ngắn, tăng thêm theo độ dài (~1 câu mỗi 10 giây)."""
    return max(6, int(duration / 10)), max(8, int(duration / 7))


def _clean(e: dict) -> dict:
    """Bỏ ô trống (None/NaN) mà bảng sửa kịch bản có thể trả về."""
    return {k: v for k, v in e.items() if v is not None and not (isinstance(v, float) and v != v) and v != ""}


def validate(script: dict, duration: float, layout: str = "9:16") -> dict:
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
    for e in sorted(
        (_clean(e) for e in script.get("su_kien") or [] if isinstance(e, dict)),
        key=lambda e: float(e.get("giay") or 0),
    ):
        loai = e.get("loai")
        if loai not in LOAI:
            continue
        try:
            t = round(min(max(float(e.get("giay") or 0), 0.0), max(duration - 0.1, 0)), 2)
        except (TypeError, ValueError):
            continue
        item = {"giay": t, "loai": loai}
        if loai == "noi":
            cau = re.sub(r"\s+", " ", _EMOJI.sub("", str(e.get("cau") or ""))).strip()
            if not cau or n_noi >= MAX_NOI:
                continue
            item["cau"] = cau[:220]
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
    resp = ai.generate(
        config.MODEL_TEXT,
        script_prompt(analysis, style, duration, layout, reaction),
        ai.make_config(json_mode=True, max_tokens=min(8192, 2500 + int(duration * 12)),
                       temperature=0.5 if reaction else 0.9),
    )
    cache.log_usage(video_id, "script", config.MODEL_TEXT, resp.usage_metadata)
    script = validate(ai.parse_json(resp.text), duration, layout)
    if reaction:
        script["loi_binh"] = reaction.strip()
    script["tu_reaction"] = reaction_tag(reaction)
    if video_id:
        cache.save_script(video_id, style, script)
        if script["loi_binh"] and not cache.get_reaction(video_id, style):
            cache.save_reaction(video_id, style, script["loi_binh"])
    return script
