"""Câu bình luận → file giọng đọc tiếng Việt.

- edge-tts (miễn phí, không chính thức): Hoài My, Nam Minh, và "Trầm" = Nam Minh hạ tông + tăng bass.
- ElevenLabs (cần ELEVENLABS_API_KEY): giọng Adam trầm ấm nổi tiếng trên TikTok.

Giá trị giọng là chuỗi: "vi-VN-..." (edge), "deep" (edge trầm), "eleven:<voice_id>" (ElevenLabs).
"""
from __future__ import annotations

import asyncio
import re
import subprocess
import threading
import time
from pathlib import Path

import edge_tts
import requests

import config

ADAM_ID = "pNInz6obpgDQGcFmaJgB"
ELEVEN_KEY = config.get("ELEVENLABS_API_KEY")
ELEVEN_MODEL = config.get("ELEVENLABS_MODEL", "eleven_flash_v2_5")  # dòng v2.5 đọc được tiếng Việt
ELEVEN_VOICE = config.get("ELEVENLABS_VOICE_ID", ADAM_ID)

VOICES = {
    "Nữ – Hoài My": "vi-VN-HoaiMyNeural",
    "Nam – Nam Minh": "vi-VN-NamMinhNeural",
    "Nam trầm (kiểu Adam, miễn phí)": "deep",
}
if ELEVEN_KEY:
    VOICES = {"Adam – ElevenLabs (trầm, TikTok)": f"eleven:{ELEVEN_VOICE}", **VOICES}
DEFAULT_VOICE = "vi-VN-HoaiMyNeural"

DEEP_PITCH = int(str(config.get("DEEP_PITCH", "-12")).replace("Hz", ""))
# Thêm độ ấm: tăng bass, giảm chói, nén nhẹ cho giọng "dày" như lồng tiếng.
DEEP_FILTER = "equalizer=f=110:t=q:w=1.2:g=5,equalizer=f=4500:t=q:w=1.5:g=-3,acompressor=threshold=-18dB:ratio=3"


BASE_RATE = int(config.get("TTS_RATE", 8))  # nói nhanh hơn 8%: nghe tự nhiên kiểu TikTok, đỡ đều đều


async def _save(text: str, voice: str, out: str, rate: str, pitch: str, volume: str = "+0%") -> None:
    await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, volume=volume).save(out)


def _sign(n: int, unit: str) -> str:
    return f"{'+' if n >= 0 else ''}{int(n)}{unit}"


def _sentences(text: str) -> list[str]:
    """Tách câu, giữ dấu câu cuối: "Ơ kìa! Thật hả?" → ["Ơ kìa!", "Thật hả?"]."""
    parts = [p.strip() for p in re.findall(r"[^.!?…]+(?:[.!?…]+|$)", text)]
    return [p for p in parts if re.search(r"\w", p)] or [text]


def _mood(sentence: str) -> tuple[int, int, int]:
    """(tốc độ %, cao độ Hz, âm lượng %) theo dấu câu: cảm thán thì nhanh, cao, to; hỏi thì cao giọng."""
    s = sentence.rstrip()
    if s.endswith("!"):
        return 12, 10, 15
    if s.endswith("?"):
        return 4, 14, 5
    if s.endswith(("...", "…")):
        return -8, -4, 0
    return 0, 0, 0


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


def _say(text: str, voice: str, out: str, mood: tuple[int, int, int], base: tuple[int, int]) -> None:
    """Một câu edge-tts. mood = (tốc độ %, cao độ Hz, âm lượng %) có nhấn nhá; base = (tốc độ %, cao độ Hz) giọng thường.
    Dịch vụ miễn phí hay từ chối ngẫu nhiên khi gọi dồn dập → thử lại, chờ lâu dần; lần cuối dùng giọng thường."""
    tries = 6
    for k in range(tries):
        rate, pitch, vol = mood if k < tries - 1 else (*base, 0)
        try:
            _run(_save(text, voice, out, _sign(rate, "%"), _sign(pitch, "Hz"), _sign(vol, "%")))
            if Path(out).exists() and Path(out).stat().st_size > 0:
                return
        except Exception:
            if k == tries - 1:
                raise
        time.sleep(1.5 * (k + 1))
    raise RuntimeError("edge-tts không trả về âm thanh")


def _edge(text: str, out: str, voice: str, speed: int, pitch: int = 0) -> None:
    """Đọc từng câu với nhịp/cao độ riêng theo cảm xúc, rồi nối lại với khoảng nghỉ ngắn."""
    from pydub import AudioSegment

    config.ensure_ffmpeg_on_path()
    sents = _sentences(text)
    base = (BASE_RATE + speed, pitch)
    if len(sents) == 1:
        r, h, v = _mood(sents[0])
        _say(sents[0], voice, out, (base[0] + r, base[1] + h, v), base)
        return
    audio = AudioSegment.empty()
    for i, s in enumerate(sents):
        part = f"{out}.{i}.mp3"
        r, h, v = _mood(s)
        _say(s, voice, part, (base[0] + r, base[1] + h, v), base)
        seg = AudioSegment.from_file(part)
        Path(part).unlink(missing_ok=True)
        audio += seg + AudioSegment.silent(duration=90 if s.endswith(",") else 160)
    audio.export(out, format="mp3", bitrate="128k")


def _deep(text: str, out: str, speed: int) -> None:
    raw = out + ".raw.mp3"
    _edge(text, raw, "vi-VN-NamMinhNeural", speed - 8, DEEP_PITCH)
    subprocess.run(
        [config.ffmpeg_bin("ffmpeg"), "-y", "-loglevel", "error", "-i", raw, "-af", DEEP_FILTER, out],
        check=True, timeout=60,
    )
    Path(raw).unlink(missing_ok=True)


def _eleven(text: str, out: str, voice_id: str, speed: int) -> None:
    if not ELEVEN_KEY:
        raise RuntimeError("Chưa có ELEVENLABS_API_KEY trong Secrets.")
    r = requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
        params={"output_format": "mp3_44100_128"},
        headers={"xi-api-key": ELEVEN_KEY},
        json={
            "text": text,
            "model_id": ELEVEN_MODEL,
            "language_code": "vi",
            "voice_settings": {"stability": 0.45, "similarity_boost": 0.8,
                               "speed": max(0.7, min(1.2, 1 + speed / 100))},
        },
        timeout=60,
    )
    if r.status_code == 401:
        raise RuntimeError("ElevenLabs: API key sai hoặc thiếu quyền Text to Speech.")
    if r.status_code in (402, 429) or "quota" in r.text.lower():
        raise RuntimeError("ElevenLabs: hết lượt (credits) tháng này — chọn giọng khác hoặc nâng gói.")
    if r.status_code >= 400:
        raise RuntimeError(f"ElevenLabs lỗi {r.status_code}: {r.text[:200]}")
    Path(out).write_bytes(r.content)


def synth(text: str, out_path: str | Path, voice: str = DEFAULT_VOICE, speed: int = 0) -> str:
    """Tạo file mp3. speed là phần trăm tăng tốc, ví dụ 15 → nhanh hơn 15%."""
    out_path = str(out_path)
    last: Exception | None = None
    for _ in range(3):
        try:
            if voice.startswith("eleven:"):
                _eleven(text, out_path, voice.split(":", 1)[1], speed)
            elif voice == "deep":
                _deep(text, out_path, speed)
            else:
                _edge(text, out_path, voice, speed)
            if Path(out_path).exists() and Path(out_path).stat().st_size > 0:
                return out_path
        except RuntimeError as e:
            if str(e).startswith("ElevenLabs:") or "ELEVENLABS" in str(e):
                raise  # lỗi key/hết lượt: thử lại cũng vô ích
            last = e
        except Exception as e:  # mạng chập chờn: thử lại
            last = e
    raise RuntimeError(f"Không tạo được giọng đọc: {last}")
