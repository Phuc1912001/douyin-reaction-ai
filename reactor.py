"""Bước 2: JSON phân tích → lời reaction tiếng Việt (chỉ gửi chữ, không gửi lại video)."""
from __future__ import annotations

from typing import Callable, Iterator

import ai
import cache
import config
from prompts import react_prompt


def react_stream(analysis: dict, style: str, video_id: str = "",
                 on_done: Callable[[str], None] | None = None) -> Iterator[str]:
    """Sinh lời reaction từng đoạn (dùng với st.write_stream). Xong thì lưu cache."""
    cfg = ai.make_config(max_tokens=1200, temperature=1.0)
    it = ai.generate_stream(config.MODEL_TEXT, react_prompt(analysis, style), cfg)
    parts: list[str] = []
    usage = None
    for chunk in ai.wrap_stream_errors(it):
        if getattr(chunk, "usage_metadata", None):
            usage = chunk.usage_metadata
        text = chunk.text or ""
        if text:
            parts.append(text)
            yield text
    full = "".join(parts).strip()
    cache.log_usage(video_id, "react", config.MODEL_TEXT, usage)
    if full and video_id:
        cache.save_reaction(video_id, style, full)
    if on_done:
        on_done(full)


def react(analysis: dict, style: str, video_id: str = "") -> str:
    """Bản không stream, dùng cho script dòng lệnh."""
    return "".join(react_stream(analysis, style, video_id))
