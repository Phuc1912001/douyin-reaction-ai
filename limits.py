"""Giới hạn số video MỚI mỗi người mỗi ngày, để vài người không dùng hết quota chung.

Chỉ tính khi phải gọi AI xem video. Link đã có trong cache không tính lượt.
Người dùng được nhận diện bằng IP (nếu Streamlit cung cấp), không thì bằng ID phiên.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import uuid

import streamlit as st

import cache
import config


def _today() -> str:
    return dt.date.today().isoformat()


def user_key() -> str:
    if "user_key" not in st.session_state:
        ip = None
        try:
            ip = st.context.ip_address
        except Exception:
            pass
        raw = f"ip:{ip}" if ip else f"sess:{uuid.uuid4()}"
        # chỉ lưu bản băm, không lưu IP thật
        st.session_state.user_key = hashlib.sha256(raw.encode()).hexdigest()[:24]
    return st.session_state.user_key


def used() -> int:
    return max(cache.get_count(user_key(), _today()), st.session_state.get("used_today", 0))


def remaining() -> int:
    return max(0, config.DAILY_LIMIT - used())


def can_use() -> bool:
    return remaining() > 0


def consume() -> None:
    n = cache.incr_count(user_key(), _today())
    st.session_state.used_today = max(n, st.session_state.get("used_today", 0) + 1)


LIMIT_MESSAGE = (
    "Bạn đã dùng hết {n} video mới hôm nay rồi. Mai quay lại nhé! "
    "(Các video đã có sẵn trong mục Video mẫu vẫn xem được.)"
)
