"""JSON phân tích → phụ đề tiếng Việt (.vtt để phát trên web, .srt để tải về, .ass để gắn cứng vào video)."""
from __future__ import annotations

import re
import textwrap


def _cues(analysis: dict, time_map=None) -> list[tuple[float, float, str]]:
    cues = []
    for d in analysis.get("dien_bien", []):
        text = (d.get("loi_dich") or "").strip()
        if not text or text == "[không rõ]":
            continue
        a, b = float(d["bat_dau"]), float(d["ket_thuc"])
        if time_map:
            a, b = time_map(a), time_map(b)
        if b - a < 0.3:
            b = a + 0.3
        cues.append((a, b, text))
    # tránh chồng lấn
    for i in range(len(cues) - 1):
        a, b, t = cues[i]
        nxt = cues[i + 1][0]
        if b > nxt:
            cues[i] = (a, max(a + 0.3, nxt - 0.01), t)
    return cues


def _ts(sec: float, sep: str) -> str:
    ms = int(round(max(sec, 0) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def to_vtt(analysis: dict) -> str:
    out = ["WEBVTT", ""]
    for a, b, t in _cues(analysis):
        out += [f"{_ts(a, '.')} --> {_ts(b, '.')}", t, ""]
    return "\n".join(out)


def to_srt(analysis: dict) -> str:
    out = []
    for i, (a, b, t) in enumerate(_cues(analysis), 1):
        out += [str(i), f"{_ts(a, ',')} --> {_ts(b, ',')}", t, ""]
    return "\n".join(out)


# ------------------------------------------------------------------ ASS
def _ass_ts(sec: float) -> str:
    cs = int(round(max(sec, 0) * 100))
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


def _ass_text(text: str, width: int) -> str:
    text = _EMOJI.sub("", text).strip()  # font Việt không có emoji → tránh hiện ô vuông
    text = text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")
    return r"\N".join(textwrap.wrap(text, width=width)) or " "


def to_ass(
    width: int,
    height: int,
    total: float,
    subs: list[tuple[float, float, str]],
    voice_lines: list[tuple[float, float, str]] = (),
    memes: list[tuple[float, float, str]] = (),
    title: str = "",
    credit: str = "",
    font: str = "Be Vietnam Pro",
) -> str:
    """Tạo file .ass cho video đã edit. Mọi mốc thời gian là thời gian của video đầu ra."""
    portrait = height > width
    base = height / 1280 if portrait else height / 720
    fs_sub = int(46 * base) if portrait else int(38 * base)
    fs_voice = int(40 * base) if portrait else int(32 * base)
    fs_meme = int(96 * base) if portrait else int(80 * base)
    fs_title = int(56 * base) if portrait else int(36 * base)
    fs_credit = int(26 * base) if portrait else int(20 * base)
    wrap_sub = 24 if portrait else 48
    wrap_title = 20 if portrait else 50

    # Màu ASS: &HAABBGGRR
    styles = [
        # Name, size, primary, outline, back, bold, borderstyle, outline, shadow, align, marginV
        ("Sub", fs_sub, "&H00FFFFFF", "&H00000000", "&H80000000", 1, 1, 3, 1, 2, int(height * 0.12)),
        ("Voice", fs_voice, "&H0000E5FF", "&H00000000", "&H80000000", 1, 1, 3, 1, 2, int(height * 0.22)),
        ("Meme", fs_meme, "&H0000FFFF", "&H000000C0", "&H00000000", 1, 1, 6, 3, 5, 0),
        ("Title", fs_title, "&H00FFFFFF", "&H00000000", "&HA0000000", 1, 3, 2, 0, 8, int(height * 0.04)),
        ("Credit", fs_credit, "&H00FFFFFF", "&H00000000", "&H80000000", 0, 1, 2, 0, 9, int(height * 0.015)),
    ]
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
    ]
    margin_lr = int(width * 0.05)
    for name, size, prim, outl, back, bold, bstyle, outline, shadow, align, mv in styles:
        lines.append(
            f"Style: {name},{font},{size},{prim},&H000000FF,{outl},{back},{-1 if bold else 0},0,0,0,"
            f"100,100,0,0,{bstyle},{outline},{shadow},{align},{margin_lr},{margin_lr},{mv},1"
        )
    lines += ["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]

    def ev(layer, a, b, style, text):
        lines.append(f"Dialogue: {layer},{_ass_ts(a)},{_ass_ts(b)},{style},,0,0,0,,{text}")

    if title:
        ev(0, 0, total, "Title", _ass_text(title, wrap_title))
    if credit:
        ev(0, 0, total, "Credit", _ass_text(credit, 60))
    for a, b, t in subs:
        ev(1, a, b, "Sub", _ass_text(t, wrap_sub))
    for a, b, t in voice_lines:
        ev(2, a, b, "Voice", _ass_text(t, wrap_sub))
    for a, b, t in memes:
        # hiệu ứng "bật" lên: phóng to 60% → 110% → 100%
        pop = r"{\fscx60\fscy60\t(0,120,\fscx112\fscy112)\t(120,220,\fscx100\fscy100)}"
        ev(3, a, b, "Meme", pop + _ass_text(t.upper(), 14 if portrait else 24))
    return "\n".join(lines) + "\n"


def cues_for_video(analysis: dict, time_map=None) -> list[tuple[float, float, str]]:
    return _cues(analysis, time_map)
