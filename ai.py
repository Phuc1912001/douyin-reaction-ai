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
    # Một số model (vd. flash-lite) không cho chỉnh thinking và chỉ trả lỗi 400 chung chung
    # → mọi lỗi 400 khi có thinking_config đều thử lại một lần không kèm thinking_config.
    return getattr(e, "code", None) == 400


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
    """Trả về iterator các chunk (chunk cuối có usage_metadata).

    Lỗi của API stream chỉ lộ ra khi đọc chunk đầu tiên, nên đọc thử chunk đầu ở đây
    để còn kịp thử lại không kèm thinking_config.
    """
    def start(c):
        it = iter(client().models.generate_content_stream(model=model, contents=contents, config=c))
        first = next(it, None)
        return ([first] if first is not None else []), it

    try:
        head, it = start(cfg)
    except errors.APIError as e:
        if not (_is_thinking_error(e) and cfg.thinking_config is not None):
            raise _translate(e) from e
        try:
            head, it = start(cfg.model_copy(update={"thinking_config": None}))
        except errors.APIError as e2:
            raise _translate(e2) from e2

    def gen():
        yield from head
        yield from it

    return gen()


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
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise AIError("AI trả về dữ liệu không đúng định dạng JSON, thử lại nhé.")
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            raise AIError("AI trả về dữ liệu không đúng định dạng JSON, thử lại nhé.") from None
    return _unwrap(data)


def _unwrap(data):
    """Model đôi khi bọc kết quả trong danh sách: [{...}] → {...}."""
    while isinstance(data, list):
        dicts = [d for d in data if isinstance(d, dict)]
        if not dicts:
            raise AIError("AI trả về dữ liệu không đúng định dạng JSON, thử lại nhé.")
        data = dicts[0] if len(dicts) == 1 else _merge(dicts)
    if not isinstance(data, dict):
        raise AIError("AI trả về dữ liệu không đúng định dạng JSON, thử lại nhé.")
    return data


def _merge(dicts: list[dict]) -> dict:
    """Nhiều khối: nối các danh sách (vd. dien_bien, su_kien), giữ giá trị đầu cho các khóa khác."""
    out: dict = {}
    for d in dicts:
        for k, v in d.items():
            if isinstance(v, list) and isinstance(out.get(k), list):
                out[k] = out[k] + v
            else:
                out.setdefault(k, v)
    return out
