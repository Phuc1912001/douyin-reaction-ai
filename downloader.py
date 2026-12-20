"""Link Douyin (hoặc file tải lên) → file .mp4 sẵn sàng gửi cho AI.

Thứ tự thử:
1. Máy chủ Douyin_TikTok_Download_API nếu có DOUYIN_API_URL trong Secrets
   (github.com/Evil0ctal/Douyin_TikTok_Download_API).
2. Tải trực tiếp từ trang chia sẻ iesdouyin.com (bản không watermark).
Cả hai đều hỏng → giao diện hiện ô tải file .mp4 lên.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

import requests

import config

MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
HEADERS = {"User-Agent": MOBILE_UA, "Referer": "https://www.douyin.com/"}


# ------------------------------------------------------------------ lỗi
class DownloadError(RuntimeError):
    """Lỗi tải video, có thông báo tiếng Việt."""


class InvalidLink(DownloadError):
    pass


class VideoUnavailable(DownloadError):
    pass


class Blocked(DownloadError):
    pass


MSG_INVALID = "Link không đúng. Hãy dán link Douyin dạng https://v.douyin.com/... hoặc douyin.com/video/..."
MSG_UNAVAILABLE = "Video này đang để riêng tư, đã bị xóa, hoặc không phải video (bài ảnh)."
MSG_BLOCKED = "Douyin đang chặn máy chủ tải video. Thử lại sau vài phút nhé."


@dataclass
class VideoFile:
    path: str
    video_id: str
    source_url: str = ""
    author: str = ""
    title: str = ""
    duration: float = 0.0
    has_audio: bool = True
    width: int = 0
    height: int = 0


# ------------------------------------------------------------------ link
URL_RE = re.compile(r"https?://[^\s\u3000-\u303f\uff00-\uffef\u4e00-\u9fff\"'<>]+", re.I)
ID_PATTERNS = [
    re.compile(r"/video/(\d{15,21})"),
    re.compile(r"modal_id=(\d{15,21})"),
    re.compile(r"/share/video/(\d{15,21})"),
    re.compile(r"aweme_id=(\d{15,21})"),
    re.compile(r"item_ids=(\d{15,21})"),
]
NOTE_RE = re.compile(r"/(?:share/)?(?:note|slides)/(\d{15,21})")


def extract_url(text: str) -> str:
    """Tách link Douyin từ đoạn text chia sẻ (thường có chữ Trung, hashtag, mã kèm theo)."""
    text = (text or "").strip()
    if re.fullmatch(r"\d{15,21}", text):
        return f"https://www.douyin.com/video/{text}"
    for url in URL_RE.findall(text):
        url = url.rstrip(".,;!?)】」")
        if "douyin.com" in url or "iesdouyin.com" in url:
            return url
    raise InvalidLink(MSG_INVALID)


def _id_from_url(url: str) -> str | None:
    if NOTE_RE.search(url):
        raise VideoUnavailable(MSG_UNAVAILABLE)
    for p in ID_PATTERNS:
        m = p.search(url)
        if m:
            return m.group(1)
    return None


def resolve_id(text: str) -> tuple[str, str]:
    """Trả về (video_id Douyin, link gốc). Link rút gọn v.douyin.com sẽ được mở để lấy ID."""
    url = extract_url(text)
    vid = _id_from_url(url)
    if vid:
        return vid, url
    try:
        r = requests.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
    except requests.RequestException as e:
        raise Blocked(MSG_BLOCKED) from e
    for candidate in [r.url] + [h.headers.get("Location", "") for h in r.history]:
        vid = _id_from_url(candidate or "")
        if vid:
            return vid, url
    if r.status_code in (403, 429):
        raise Blocked(MSG_BLOCKED)
    raise InvalidLink(MSG_INVALID)


# ------------------------------------------------------------------ lấy link video
def _info_via_api(url: str) -> dict:
    """Gọi Douyin_TikTok_Download_API: /api/hybrid/video_data?url=...&minimal=true"""
    r = requests.get(
        f"{config.DOUYIN_API_URL}/api/hybrid/video_data",
        params={"url": url, "minimal": "true"},
        timeout=30,
    )
    r.raise_for_status()
    data = r.json().get("data") or {}
    vd = data.get("video_data") or {}
    play = vd.get("nwm_video_url_HQ") or vd.get("nwm_video_url")
    if not play:
        raise VideoUnavailable(MSG_UNAVAILABLE)
    author = data.get("author") or {}
    return {
        "play_url": play,
        "author": author.get("nickname") or author.get("unique_id") or "",
        "title": data.get("desc") or "",
        "duration": 0.0,
    }


def _info_direct(video_id: str) -> dict:
    try:
        r = requests.get(f"https://www.iesdouyin.com/share/video/{video_id}/", headers=HEADERS, timeout=15)
    except requests.RequestException as e:
        raise Blocked(MSG_BLOCKED) from e
    if r.status_code in (403, 429) or "captcha" in r.url:
        raise Blocked(MSG_BLOCKED)
    m = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>", r.text, re.S)
    if not m:
        raise Blocked(MSG_BLOCKED)
    try:
        loader = json.loads(m.group(1)).get("loaderData", {})
    except json.JSONDecodeError as e:
        raise Blocked(MSG_BLOCKED) from e
    page = next((v for v in loader.values() if isinstance(v, dict) and "videoInfoRes" in v), None)
    if page is None:
        raise Blocked(MSG_BLOCKED)
    items = (page["videoInfoRes"] or {}).get("item_list") or []
    if not items:
        raise VideoUnavailable(MSG_UNAVAILABLE)
    it = items[0]
    video = it.get("video") or {}
    urls = (video.get("play_addr") or {}).get("url_list") or []
    if not urls or it.get("images"):
        raise VideoUnavailable(MSG_UNAVAILABLE)
    author = it.get("author") or {}
    return {
        "play_url": urls[0].replace("playwm", "play"),
        "author": author.get("nickname") or author.get("unique_id") or "",
        "title": it.get("desc") or "",
        "duration": (video.get("duration") or 0) / 1000,
    }


def _noop(*_a, **_k) -> None:
    pass


def _download_file(play_url: str, dest: Path, report=_noop) -> None:
    limit = config.MAX_DOWNLOAD_MB * 1024 * 1024 or float("inf")  # 0 = không giới hạn
    try:
        with requests.get(play_url, headers=HEADERS, stream=True, timeout=60) as r:
            if r.status_code in (403, 429):
                raise Blocked(MSG_BLOCKED)
            if r.status_code == 404:
                raise VideoUnavailable(MSG_UNAVAILABLE)
            r.raise_for_status()
            if r.headers.get("content-type", "").startswith("text/"):
                raise Blocked(MSG_BLOCKED)  # trả về trang HTML/captcha thay vì video
            if int(r.headers.get("content-length") or 0) > limit:
                raise DownloadError(f"Video nặng hơn {config.MAX_DOWNLOAD_MB}MB, chọn video ngắn hơn nhé.")
            size = 0
            total = int(r.headers.get("content-length") or 0)
            with open(dest, "wb") as f:
                for chunk in r.iter_content(256 * 1024):
                    size += len(chunk)
                    mb = f"{size / 1048576:.1f}"
                    if total:
                        report(size / total, None, f"Đang tải video {mb}/{total / 1048576:.1f} MB")
                    else:
                        report(0.0, 0.9, f"Đang tải video {mb} MB", 15)
                    if size > limit:
                        raise DownloadError(f"Video nặng hơn {config.MAX_DOWNLOAD_MB}MB, chọn video ngắn hơn nhé.")
                    f.write(chunk)
    except requests.RequestException as e:
        dest.unlink(missing_ok=True)
        raise Blocked(MSG_BLOCKED) from e
    except DownloadError:
        dest.unlink(missing_ok=True)
        raise


def video_key(text: str) -> tuple[str, str]:
    """(khóa cache, link gốc) — chỉ cần ID nên tra cache được mà không tải video."""
    vid, url = resolve_id(text)
    return f"dy_{vid}", url


def _fetch_info(text: str) -> tuple[str, str, dict]:
    vid, url = resolve_id(text)
    info = None
    if config.DOUYIN_API_URL:
        try:
            info = _info_via_api(url)
        except Exception:
            info = None  # thử cách trực tiếp
    if info is None:
        info = _info_direct(vid)
    return vid, url, info


def download_original(text: str, dest_dir: Path | None = None, report=_noop) -> VideoFile:
    """Tải video GỐC (không nén, không cắt) để đăng lại. report: 0–5% đọc link, 5–100% tải."""
    report(0.0, 0.05, "Đang đọc link…", 3)
    vid, url, info = _fetch_info(text)
    raw = Path(dest_dir or config.TMP_DIR) / f"dy_{vid}_orig_{uuid.uuid4().hex[:6]}.mp4"
    _download_file(info["play_url"], raw, lambda a, b=None, d="", est=None: report(
        0.05 + 0.95 * a, None if b is None else 0.05 + 0.95 * b, d, est))
    meta = probe(str(raw))
    return VideoFile(path=str(raw), video_id=f"dy_{vid}", source_url=url, author=info["author"],
                     title=info["title"], duration=meta["duration"], has_audio=meta["has_audio"],
                     width=meta["width"], height=meta["height"])


# ------------------------------------------------------------------ ffmpeg
def probe(path: str) -> dict:
    """Trả về {'duration': giây, 'has_audio': bool, 'width', 'height'}."""
    try:
        out = subprocess.run(
            [config.ffmpeg_bin("ffprobe"), "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", path],
            capture_output=True, text=True, timeout=60, check=True,
        ).stdout
    except subprocess.CalledProcessError as e:
        raise DownloadError("File không phải video hợp lệ.") from e
    d = json.loads(out)
    streams = d.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    if v is None:
        raise DownloadError("File không có hình ảnh video.")
    return {
        "duration": float(d.get("format", {}).get("duration") or v.get("duration") or 0),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
        "width": int(v.get("width") or 0),
        "height": int(v.get("height") or 0),
    }


def cleanup(*paths: str | None) -> None:
    """Xóa file tạm ngay sau khi xong, vì server miễn phí rất ít dung lượng."""
    for p in paths:
        if p:
            try:
                Path(p).unlink(missing_ok=True)
            except OSError:
                pass


def clear_tmp() -> None:
    shutil.rmtree(config.TMP_DIR, ignore_errors=True)
    config.TMP_DIR.mkdir(exist_ok=True)
