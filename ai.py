"""Gemini client dùng chung, cấu hình tiết kiệm token, và lỗi dễ hiểu."""
from __future__ import annotations

import json
import re
from functools import lru_cache

from google import genai
from google.genai import errors, types

import config


class QuotaError(RuntimeError):
    """Gemini báo 429: hết lượt miễn phí."""


class AIError(RuntimeError):
    """Lỗi AI khác, đã có thông báo tiếng Việt."""


QUOTA_MESSAGE = "Hôm nay AI mệt rồi, quay lại sau nhé 😴 (đã hết lượt miễn phí của Gemini)"


@lru_cache(maxsize=1)
def client() -> genai.Client:
    if not config.GEMINI_API_KEY:
        raise AIError(
            "Chưa có GEMINI_API_KEY. Tạo file .streamlit/secrets.toml (xem secrets.toml.example) "
            "hoặc dán key vào ô Secrets trên Streamlit Cloud."
        )
    return genai.Client(api_key=config.GEMINI_API_KEY)


def media_resolution(level: str | None = None) -> types.MediaResolution:
    level = (level or config.MEDIA_RES).upper()
    return getattr(types.MediaResolution, f"MEDIA_RESOLUTION_{level}", types.MediaResolution.MEDIA_RESOLUTION_LOW)


def make_config(*, json_mode: bool = False, max_tokens: int | None = None, thinking: bool = True,
                media_res: str | None = None, temperature: float | None = None) -> types.GenerateContentConfig:
    kw: dict = {}
    if json_mode:
        kw["response_mime_type"] = "application/json"
    if max_tokens:
        kw["max_output_tokens"] = max_tokens
    if temperature is not None:
        kw["temperature"] = temperature
    if media_res:
        kw["media_resolution"] = media_resolution(media_res)
    if thinking and config.THINKING_BUDGET >= 0:
        kw["thinking_config"] = types.ThinkingConfig(thinking_budget=config.THINKING_BUDGET)
    return types.GenerateContentConfig(**kw)


def _translate(e: errors.APIError) -> Exception:
    if getattr(e, "code", None) == 429:
        return QuotaError(QUOTA_MESSAGE)
    if getattr(e, "code", None) == 402:
        return QuotaError(
            "Tài khoản Gemini đã hết tiền trả trước. Nạp thêm trong AI Studio (Billing), "
            "hoặc tạo API key ở một project chưa bật thanh toán để dùng gói miễn phí."
        )
    msg = getattr(e, "message", None) or str(e)
    if getattr(e, "code", None) in (401, 403) or "API key" in msg:
        return AIError("API key Gemini không hợp lệ hoặc đã bị khóa. Kiểm tra lại GEMINI_API_KEY.")
    if getattr(e, "code", None) == 404:
        return AIError(f"Không tìm thấy model. Kiểm tra MODEL_ANALYZE / MODEL_TEXT trong Secrets. ({msg})")
    if getattr(e, "code", None) in (500, 503):
        return AIError("Máy chủ Gemini đang quá tải, thử lại sau ít phút nhé.")
    return AIError(f"Lỗi Gemini: {msg}")


def _is_thinking_error(e: errors.APIError) -> bool:
    return getattr(e, "code", None) == 400 and "thinking" in str(e).lower()


def generate(model: str, contents, cfg: types.GenerateContentConfig):
    """generate_content có dịch lỗi; tự bỏ thinking_config nếu model không hỗ trợ tắt thinking."""
    try:
        return client().models.generate_content(model=model, contents=contents, config=cfg)
    except errors.APIError as e:
        if _is_thinking_error(e) and cfg.thinking_config is not None:
            cfg = cfg.model_copy(update={"thinking_config": None})
            try:
                return client().models.generate_content(model=model, contents=contents, config=cfg)
            except errors.APIError as e2:
                raise _translate(e2) from e2
        raise _translate(e) from e


def generate_stream(model: str, contents, cfg: types.GenerateContentConfig):
    """Trả về iterator các chunk. Chunk cuối có usage_metadata."""
    try:
        return iter(client().models.generate_content_stream(model=model, contents=contents, config=cfg))
    except errors.APIError as e:
        if _is_thinking_error(e) and cfg.thinking_config is not None:
            cfg = cfg.model_copy(update={"thinking_config": None})
            return iter(client().models.generate_content_stream(model=model, contents=contents, config=cfg))
        raise _translate(e) from e


def wrap_stream_errors(it):
    """Bọc iterator để lỗi giữa chừng cũng được dịch sang tiếng Việt."""
    try:
        yield from it
    except errors.APIError as e:
        raise _translate(e) from e


def parse_json(text: str) -> dict:
    """Đọc JSON từ câu trả lời; chịu được trường hợp model bọc trong ```json ... ```."""
    text = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise AIError("AI trả về dữ liệu không đúng định dạng JSON, thử lại nhé.")
