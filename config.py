"""Cấu hình chung: đọc từ Streamlit Secrets, nếu không có thì đọc biến môi trường.

Mọi thứ hay phải đổi (tên model, độ phân giải, hạn mức) đều nằm ở đây
để đổi trong Secrets mà không phải sửa code.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TMP_DIR = ROOT / "tmp"
OUTPUT_DIR = ROOT / "output"
FONTS_DIR = ROOT / "fonts"
DB_PATH = Path(os.environ.get("CACHE_DB", ROOT / "cache.db"))


def _secret(name: str, default=None):
    try:
        import streamlit as st

        if name in st.secrets:
            return st.secrets[name]
    except Exception:  # không có secrets.toml hoặc không chạy trong Streamlit
        pass
    return os.environ.get(name, default)


def get(name: str, default=None):
    return _secret(name, default)


GEMINI_API_KEY = _secret("GEMINI_API_KEY")
MODEL_ANALYZE = _secret("MODEL_ANALYZE", "gemini-3.5-flash")
MODEL_TEXT = _secret("MODEL_TEXT", "gemini-3.5-flash-lite")
MEDIA_RES = str(_secret("MEDIA_RES", "LOW")).upper()
FPS = float(_secret("FPS", 1))
THINKING_BUDGET = int(_secret("THINKING_BUDGET", 0))
MAX_SECONDS = int(_secret("MAX_SECONDS", 0))  # 0 = không cắt, video vào dài bao nhiêu ra bấy nhiêu


def limit_duration(sec: float) -> float:
    """Độ dài sẽ dùng: cắt theo MAX_SECONDS nếu có đặt, không thì giữ nguyên."""
    return min(sec, MAX_SECONDS) if MAX_SECONDS > 0 else sec
MAX_DOWNLOAD_MB = int(_secret("MAX_DOWNLOAD_MB", 0))  # 0 = không giới hạn dung lượng
DAILY_LIMIT = int(_secret("DAILY_LIMIT", 5))
DOUYIN_API_URL = (_secret("DOUYIN_API_URL", "") or "").rstrip("/")


def ffmpeg_bin(name: str = "ffmpeg") -> str:
    """Tìm ffmpeg/ffprobe: biến môi trường FFMPEG_DIR, PATH, rồi thư mục winget."""
    exe = name + (".exe" if os.name == "nt" else "")
    custom = os.environ.get("FFMPEG_DIR")
    if custom and (Path(custom) / exe).exists():
        return str(Path(custom) / exe)
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
        for p in base.glob(f"Gyan.FFmpeg*/**/bin/{exe}"):
            return str(p)
    raise FileNotFoundError(
        f"Không tìm thấy {name}. Cài ffmpeg (Windows: winget install ffmpeg) rồi mở lại terminal."
    )


def ensure_ffmpeg_on_path() -> None:
    """pydub gọi 'ffmpeg'/'ffprobe' theo PATH; thêm thư mục ffmpeg vào PATH nếu cần."""
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return
    folder = str(Path(ffmpeg_bin("ffmpeg")).parent)
    os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")


TMP_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)
