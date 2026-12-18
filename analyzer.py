"""Bước 1: Gemini xem video → JSON phân tích (lời thoại, bản dịch, chữ trên màn hình, văn hóa, điểm hài)."""
from __future__ import annotations

import re
import time
from pathlib import Path

from google.genai import errors, types

import ai
import cache
import config
from prompts import ANALYZE_PROMPT


def _seconds(v) -> float:
    """Chấp nhận 65.5, "65.5", "01:05", "1:05.5", "00:01:05"."""
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v or "0").strip().replace(",", ".")
    if ":" in s:
        total = 0.0
        for part in s.split(":"):
            total = total * 60 + float(re.sub(r"[^\d.]", "", part) or 0)
        return total
    try:
        return float(re.sub(r"[^\d.]", "", s) or 0)
    except ValueError:
        return 0.0


def normalize(data: dict, duration: float | None = None) -> dict:
    """Ép mốc thời gian về số giây, sắp xếp, cắt trong độ dài video, điền khóa thiếu."""
    data = dict(data) if isinstance(data, dict) else {}
    data.setdefault("tieu_de", "")
    data.setdefault("tac_gia", "")
    data.setdefault("tom_tat", "")
    rows = []
    for d in data.get("dien_bien") or []:
        if not isinstance(d, dict):
            continue
        a, b = _seconds(d.get("bat_dau")), _seconds(d.get("ket_thuc"))
        if duration:
            a, b = min(a, duration), min(b, duration)
        if b <= a:
            b = a + 2.0 if not duration else min(a + 2.0, duration)
        rows.append({
            "bat_dau": round(a, 2),
            "ket_thuc": round(b, 2),
            "hinh_anh": str(d.get("hinh_anh") or ""),
            "loi_goc": str(d.get("loi_goc") or ""),
            "loi_dich": str(d.get("loi_dich") or ""),
            "chu_tren_man_hinh": str(d.get("chu_tren_man_hinh") or ""),
        })
    rows.sort(key=lambda r: r["bat_dau"])
    data["dien_bien"] = rows
    data["boi_canh_van_hoa"] = [
        x for x in (data.get("boi_canh_van_hoa") or []) if isinstance(x, dict) and x.get("thuat_ngu")
    ]
    data["diem_hai"] = sorted(
        (
            {"giay": round(_seconds(x.get("giay")), 2), "mo_ta": str(x.get("mo_ta") or "")}
            for x in (data.get("diem_hai") or [])
            if isinstance(x, dict)
        ),
        key=lambda x: x["giay"],
    )
    if duration:
        data["thoi_luong"] = round(duration, 2)
    return data


def _noop(*_a, **_k) -> None:
    pass


def _upload(path: str, report=_noop):
    c = ai.client()
    size_mb = Path(path).stat().st_size / 1048576
    try:
        report(0.0, 0.2, f"Đang gửi video ({size_mb:.1f} MB) lên Gemini…", 3 + size_mb / 2)
        f = c.files.upload(file=path)
        report(0.2, 0.35, "Gemini đang xử lý video…", 10)
        waited = 0
        while f.state and f.state.name == "PROCESSING":
            if waited > 300:
                raise ai.AIError("Gemini xử lý video quá lâu, thử lại với video ngắn hơn nhé.")
            time.sleep(2)
            waited += 2
            f = c.files.get(name=f.name)
    except errors.APIError as e:
        raise ai._translate(e) from e
    if f.state and f.state.name == "FAILED":
        raise ai.AIError("Gemini không đọc được file video này. Thử file .mp4 khác nhé.")
    return f


def analyze(path: str, video_id: str = "", fps: float | None = None, media_res: str | None = None,
            duration: float | None = None, report=_noop) -> dict:
    """Upload video lên Gemini Files API, chờ ACTIVE, rồi yêu cầu JSON phân tích.

    Mặc định media_resolution LOW và 1 khung hình/giây để tiết kiệm token.
    Video cắt cảnh rất nhanh: tăng fps lên 2–5. Chữ nhỏ đọc sai: media_res="HIGH".
    """
    fps = fps or config.FPS
    f = _upload(path, report)
    report(0.35, 1.0, "AI đang xem video và dịch lời thoại…", 10 + (duration or 30) * 0.5)
    try:
        resp = ai.generate(
            config.MODEL_ANALYZE,
            [
                types.Part(
                    file_data=types.FileData(file_uri=f.uri, mime_type=f.mime_type),
                    video_metadata=types.VideoMetadata(fps=fps),
                ),
                ANALYZE_PROMPT,
            ],
            ai.make_config(json_mode=True, max_tokens=min(65536, 8192 + int((duration or 60) * 60)), media_res=media_res or config.MEDIA_RES,
                           temperature=0.3),
        )
    finally:
        try:
            ai.client().files.delete(name=f.name)
        except Exception:
            pass
    report(0.98, None, "Đang đọc kết quả…")
    cache.log_usage(video_id, "analyze", config.MODEL_ANALYZE, resp.usage_metadata)
    return normalize(ai.parse_json(resp.text), duration)
