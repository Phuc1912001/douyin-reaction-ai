"""Hàng chờ chạy nền: dán link xong là việc nằm trên server, đóng web vẫn chạy tiếp.

Một luồng (thread) riêng của server lấy từng link: tải video gốc từ Douyin → dịch tiêu đề → lưu vào kho.
Hàng chờ nằm trong bộ nhớ server nên dùng chung cho mọi tab đang mở. Nếu server khởi động lại
giữa chừng thì các link chưa xong sẽ mất (video đã lưu vào kho thì vẫn còn).
"""
from __future__ import annotations

import queue
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

import downloader
import storage
import translate

KEEP_DONE = 50  # giữ tối đa bấy nhiêu việc đã xong trong danh sách


@dataclass
class Job:
    id: str
    link: str
    state: str = "waiting"  # waiting | running | done | skipped | error
    pct: float = 0.0
    msg: str = "Đang chờ…"
    video_id: str = ""
    title: str = ""
    created: float = field(default_factory=time.time)


_lock = threading.Lock()
_jobs: list[Job] = []
_queue: "queue.Queue[Job]" = queue.Queue()
_worker: threading.Thread | None = None
version = 0  # tăng mỗi khi danh sách video thay đổi → trang biết mà tải lại
tmp_items: list[dict] = []  # chế độ chưa cài kho: video giữ tạm trên server


def _bump() -> None:
    global version
    version += 1


def add(text: str) -> int:
    """Thêm các link (mỗi dòng 1 link) vào hàng chờ. Trả về số link mới thêm."""
    global _worker
    if storage.enabled():
        storage.repo_id()  # kiểm tra token + tạo kho ngay ở luồng chính, lỗi thì báo liền
    lines = list(dict.fromkeys(x.strip() for x in text.splitlines() if x.strip()))
    added = 0
    with _lock:
        pending = {j.link for j in _jobs if j.state in ("waiting", "running")}
        for line in lines:
            if line in pending:
                continue
            job = Job(id=uuid.uuid4().hex[:8], link=line)
            _jobs.append(job)
            _queue.put(job)
            added += 1
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_loop, name="douyin-jobs", daemon=True)
            _worker.start()
    return added


def snapshot() -> list[dict]:
    with _lock:
        return [asdict(j) for j in reversed(_jobs)]


def active() -> bool:
    with _lock:
        return any(j.state in ("waiting", "running") for j in _jobs)


def clear_finished() -> None:
    with _lock:
        _jobs[:] = [j for j in _jobs if j.state in ("waiting", "running")]


def remove_tmp(video_id: str) -> None:
    with _lock:
        for v in [v for v in tmp_items if v["video_id"] == video_id]:
            tmp_items.remove(v)
            downloader.cleanup(v.get("path"))
    _bump()


def _set(job: Job, **kw) -> None:
    with _lock:
        for k, v in kw.items():
            setattr(job, k, v)


def _have_ids() -> set[str]:
    if storage.enabled():
        return {v["video_id"] for v in storage.list_videos()}
    return {v["video_id"] for v in tmp_items}


def _run(job: Job) -> None:
    _set(job, state="running", pct=1, msg="Đang đọc link…")
    vid, _ = downloader.video_key(job.link)
    if vid in _have_ids():
        _set(job, state="skipped", pct=100, msg="Đã có trong kho", video_id=vid)
        return
    share = 70 if storage.enabled() else 100

    def report(a, b=None, detail="", est=None):  # noqa: ARG001
        _set(job, pct=max(job.pct, a * share), msg=detail or job.msg)

    vf = downloader.download_original(job.link, report=report)
    name = "_".join(x for x in (_safe(vf.author), vf.video_id.removeprefix("dy_")) if x) + ".mp4"
    item = {"video_id": vf.video_id, "path": vf.path, "name": name, "author": vf.author, "title": vf.title,
            "duration": vf.duration, "width": vf.width, "height": vf.height, "source_url": vf.source_url,
            "size": Path(vf.path).stat().st_size}
    _set(job, msg="Đang dịch tiêu đề…")
    item["title_vi"] = translate.to_vi(vf.title)  # dịch lỗi thì để trống, vẫn lưu video
    _set(job, video_id=vf.video_id, title=vf.title)
    if storage.enabled():
        try:
            storage.save(item, report=lambda a, b=None, d="", e=None: _set(
                job, pct=max(job.pct, 70 + a * 30), msg=d or job.msg))
        finally:
            downloader.cleanup(vf.path)  # đã lên kho → xóa bản trên server cho đỡ tốn ổ đĩa
    else:
        item["saved_at"] = time.time()
        with _lock:
            tmp_items.insert(0, item)
    _set(job, state="done", pct=100, msg="Đã lưu vào kho" if storage.enabled() else "Đã lưu tạm")


def _safe(name: str, limit: int = 24) -> str:
    name = re.sub(r"[\\/:*?\"<>|#\s]+", "_", name or "").strip("_.")
    return name[:limit].rstrip("_.")


def _loop() -> None:
    while True:  # chạy suốt đời server; lúc rảnh chỉ nằm chờ, không tốn CPU
        job = _queue.get()
        try:
            _run(job)
        except Exception as e:  # noqa: BLE001  1 link lỗi không dừng hàng chờ
            _set(job, state="error", msg=str(e)[:300])
        finally:
            _bump()
            with _lock:  # bỏ bớt việc cũ đã xong
                done = [j for j in _jobs if j.state not in ("waiting", "running")]
                for j in done[:-KEEP_DONE]:
                    _jobs.remove(j)
