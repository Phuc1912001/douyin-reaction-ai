"""Kho video lâu dài trên Hugging Face (dataset riêng tư, free ~100GB).

Cấu trúc trong repo:
  index.json            danh sách video + thông tin (file nhỏ)
  videos/<video_id>.mp4 file video gốc

Streamlit Cloud xóa file mỗi khi app khởi động lại, nên video phải cất ở đây mới giữ được.
Xóa video = xóa khỏi index + xóa vĩnh viễn file trên Hugging Face để trả lại dung lượng.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from functools import lru_cache
from pathlib import Path

import config

INDEX = "index.json"
QUOTA_GB = 100  # dung lượng riêng tư free của Hugging Face
CACHE_DIR = config.TMP_DIR / "hf_cache"
_write_lock = threading.RLock()  # luồng nền đang lưu + người dùng bấm xóa cùng lúc → không ghi đè index.json


class StorageError(RuntimeError):
    pass


def _noop(*_a, **_k) -> None:
    pass


def enabled() -> bool:
    return bool(config.get("HF_TOKEN"))


@lru_cache(maxsize=1)
def _api():
    from huggingface_hub import HfApi  # import chậm: chỉ nạp khi dùng kho

    return HfApi(token=config.get("HF_TOKEN"))


@lru_cache(maxsize=1)
def repo_id() -> str:
    """HF_REPO trong Secrets, không có thì <tên-tài-khoản>/douyin-videos. Tự tạo repo riêng tư nếu chưa có."""
    rid = config.get("HF_REPO") or f"{_api().whoami()['name']}/douyin-videos"
    _api().create_repo(rid, repo_type="dataset", private=True, exist_ok=True)
    return rid


def _wrap(e: Exception) -> StorageError:
    msg = str(e)
    if "401" in msg or "Invalid user token" in msg or "Unauthorized" in msg:
        return StorageError("HF_TOKEN sai hoặc đã bị xóa. Tạo token mới (quyền Write) rồi dán lại vào Secrets.")
    if "403" in msg and "storage" in msg.lower():
        return StorageError(f"Kho Hugging Face đã đầy ({QUOTA_GB}GB). Xóa bớt video cũ rồi lưu lại.")
    if "403" in msg:
        return StorageError("HF_TOKEN không có quyền ghi. Tạo token loại Write rồi dán lại vào Secrets.")
    return StorageError(f"Lỗi kho Hugging Face: {msg[:300]}")


def _video_path(video_id: str) -> str:
    return f"videos/{video_id}.mp4"


def list_videos() -> list[dict]:
    """Danh sách video đã lưu, mới nhất trước. Repo chưa có index → rỗng."""
    from huggingface_hub.errors import EntryNotFoundError

    try:
        p = _api().hf_hub_download(repo_id(), INDEX, repo_type="dataset", cache_dir=CACHE_DIR)
    except EntryNotFoundError:
        return []
    except Exception as e:  # noqa: BLE001
        raise _wrap(e) from e
    data = json.loads(Path(p).read_text(encoding="utf-8"))
    return sorted(data.get("videos", []), key=lambda v: v.get("saved_at", 0), reverse=True)


def _index_op(videos: list[dict]):
    from huggingface_hub import CommitOperationAdd

    body = json.dumps({"videos": videos}, ensure_ascii=False, indent=1).encode("utf-8")
    return CommitOperationAdd(path_in_repo=INDEX, path_or_fileobj=body)


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


META = ("video_id", "name", "author", "title", "title_vi", "duration", "width", "height", "source_url")


def save(item: dict, report=_noop) -> dict:
    """Đưa 1 video (dict có 'path') lên kho. Đã có thì chỉ cập nhật thông tin."""
    try:
        with _write_lock:
            return _save(item, report)
    except StorageError:
        raise
    except Exception as e:  # noqa: BLE001
        raise _wrap(e) from e


def _save(item: dict, report) -> dict:
    from huggingface_hub import CommitOperationAdd

    videos = list_videos()
    old = next((v for v in videos if v["video_id"] == item["video_id"]), None)
    meta = {k: item.get(k, "") for k in META}
    ops = []
    if old:
        meta = {**old, **{k: v for k, v in meta.items() if v}}
        report(0.5, None, "Video đã có trong kho, cập nhật thông tin…", 3)
    else:
        size = Path(item["path"]).stat().st_size
        report(0.05, None, "Đang chuẩn bị…", 2)
        meta.update(size=size, sha256=_sha256(item["path"]), saved_at=time.time())
        ops.append(CommitOperationAdd(path_in_repo=_video_path(item["video_id"]), path_or_fileobj=item["path"]))
        report(0.1, 0.95, f"Đang lưu lên kho ({size / 1048576:.1f} MB)…", 5 + size / 1048576 * 0.4)
    videos = [meta] + [v for v in videos if v["video_id"] != item["video_id"]]
    ops.append(_index_op(videos))
    _api().create_commit(repo_id(), ops, repo_type="dataset", commit_message=f"Lưu {item['video_id']}")
    report(1.0, None, "Đã lưu vào kho")
    return meta


def delete(video_id: str) -> None:
    """Xóa khỏi kho và xóa vĩnh viễn file trên Hugging Face (lịch sử git vẫn giữ file nếu không xóa hẳn)."""
    from huggingface_hub import CommitOperationDelete

    try:
        with _write_lock:
            videos = list_videos()
            gone = next((v for v in videos if v["video_id"] == video_id), None)
            ops = [_index_op([v for v in videos if v["video_id"] != video_id])]
            if gone:
                ops.insert(0, CommitOperationDelete(path_in_repo=_video_path(video_id)))
            _api().create_commit(repo_id(), ops, repo_type="dataset", commit_message=f"Xóa {video_id}")
    except Exception as e:  # noqa: BLE001
        raise _wrap(e) from e
    if gone:
        try:  # trả lại dung lượng; lỗi ở đây không ảnh hưởng việc đã xóa khỏi danh sách
            lfs = [f for f in _api().list_lfs_files(repo_id(), repo_type="dataset")
                   if f.file_oid == gone.get("sha256") or f.filename == _video_path(video_id)]
            if lfs:
                _api().permanently_delete_lfs_files(repo_id(), lfs, repo_type="dataset")
        except Exception:  # noqa: BLE001
            pass


def fetch(video_id: str) -> str:
    """Tải file video từ kho về thư mục tạm (để phát / tải về máy). Đã tải rồi thì dùng lại."""
    try:
        return _api().hf_hub_download(repo_id(), _video_path(video_id), repo_type="dataset",
                                      cache_dir=CACHE_DIR)
    except Exception as e:  # noqa: BLE001
        raise _wrap(e) from e
