"""Mật khẩu vào web + "nhớ đăng nhập 30 ngày" bằng cookie.

Cookie không chứa mật khẩu, chỉ chứa: hạn dùng + chữ ký HMAC (khóa ký = APP_PASSWORD).
Đổi APP_PASSWORD trong Secrets → mọi cookie cũ hết hiệu lực ngay.
"""
from __future__ import annotations

import hashlib
import hmac
import time

import streamlit as st

import config

COOKIE = "dy_auth"
DAYS = 30


def password() -> str:
    return str(config.get("APP_PASSWORD") or "")


def check_password(pw: str) -> bool:
    return bool(password()) and hmac.compare_digest(pw.encode(), password().encode())


def _sign(exp: int) -> str:
    return hmac.new(password().encode(), f"dy-auth|{exp}".encode(), hashlib.sha256).hexdigest()


def make_token(now: float | None = None) -> str:
    exp = int((now or time.time()) + DAYS * 86400)
    return f"{exp}.{_sign(exp)}"


def valid(token: str | None, now: float | None = None) -> bool:
    try:
        exp_s, sig = (token or "").split(".", 1)
        exp = int(exp_s)
    except ValueError:
        return False
    return bool(password()) and exp > (now or time.time()) and hmac.compare_digest(sig, _sign(exp))


def remembered() -> bool:
    """Trình duyệt này có cookie nhớ đăng nhập còn hạn không."""
    try:
        return valid(st.context.cookies.get(COOKIE))
    except Exception:  # noqa: BLE001  môi trường không có cookie (test, chạy ngoài trình duyệt)
        return False


def _js_cookie(value: str, max_age: int) -> None:
    st.html(
        "<script>document.cookie = '" + COOKIE + "=" + value + "; Max-Age=" + str(max_age)
        + "; Path=/; SameSite=Lax' + (location.protocol === 'https:' ? '; Secure' : '');</script>",
        unsafe_allow_javascript=True,
    )


def write_cookie() -> None:
    _js_cookie(make_token(), DAYS * 86400)


def clear_cookie() -> None:
    _js_cookie("", 0)
