"""Câu bình luận → file giọng đọc tiếng Việt bằng edge-tts (miễn phí, không chính thức).

Nếu edge-tts ngừng hoạt động, chỉ cần thay hàm synth() bằng dịch vụ TTS khác.
"""
from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import edge_tts

VOICES = {
    "Nữ – Hoài My": "vi-VN-HoaiMyNeural",
    "Nam – Nam Minh": "vi-VN-NamMinhNeural",
}
DEFAULT_VOICE = "vi-VN-HoaiMyNeural"


async def _save(text: str, voice: str, out: str, rate: str) -> None:
    await edge_tts.Communicate(text, voice, rate=rate).save(out)


def _run(coro) -> None:
    """asyncio.run, nhưng vẫn chạy được nếu đang ở trong một event loop khác."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(coro)
        return
    err: list[BaseException] = []

    def worker():
        try:
            asyncio.run(coro)
        except BaseException as e:  # noqa: BLE001
            err.append(e)

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    if err:
        raise err[0]


def synth(text: str, out_path: str | Path, voice: str = DEFAULT_VOICE, speed: int = 0) -> str:
    """Tạo file mp3. speed là phần trăm tăng tốc, ví dụ 15 → nhanh hơn 15%."""
    out_path = str(out_path)
    rate = f"{'+' if speed >= 0 else ''}{int(speed)}%"
    last: Exception | None = None
    for _ in range(3):
        try:
            _run(_save(text, voice, out_path, rate))
            if Path(out_path).exists() and Path(out_path).stat().st_size > 0:
                return out_path
        except Exception as e:  # mạng chập chờn: thử lại
            last = e
    raise RuntimeError(f"Không tạo được giọng đọc (edge-tts): {last}")
