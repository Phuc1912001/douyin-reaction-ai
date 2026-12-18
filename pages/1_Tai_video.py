"""Trang 📥 Tải video: dán 1 hoặc nhiều link Douyin → tải bản gốc (không watermark, không nén) về máy."""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

import streamlit as st

import cache
import config
import downloader
from progress import Tracker

st.set_page_config(page_title="Tải video Douyin", page_icon="📥", layout="wide")
S = st.session_state
config.ensure_ffmpeg_on_path()

st.title("📥 Tải video Douyin")
st.caption("Dán 1 hoặc nhiều link → tải bản gốc **không logo Douyin, không nén**, giữ nguyên chất lượng → bấm nút để lưu về máy.")

items: list[dict] = S.setdefault("dl_items", [])


def _safe(name: str, limit: int = 40) -> str:
    name = re.sub(r"[\\/:*?\"<>|#\s]+", "_", name or "").strip("_.")
    return name[:limit].rstrip("_.")


def _size(path: str) -> str:
    return f"{Path(path).stat().st_size / 1048576:.1f} MB"


def _zip(paths: list[tuple[str, str]]) -> str:
    """Gộp các video thành 1 file .zip (không nén lại: mp4 vốn đã nén)."""
    out = config.TMP_DIR / f"douyin_{len(paths)}_video.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for path, name in paths:
            z.write(path, name)
    return str(out)


links = st.text_area("Mỗi dòng một link Douyin (dán cả đoạn chia sẻ cũng được)", height=120, key="dl_links")
if st.button("📥 Tải video", type="primary", disabled=not links.strip()):
    lines = [x.strip() for x in links.splitlines() if x.strip()]
    overall = st.progress(0, text=f"Cả lô: 0/{len(lines)} video")
    have = {it["video_id"] for it in items}
    for i, line in enumerate(lines, 1):
        box = st.container(border=True)
        box.markdown(f"**{i}/{len(lines)}** · `{line[:80]}`")
        tr = Tracker(f"Video {i}/{len(lines)}", ["Tải video gốc từ Douyin"], box)
        try:
            vid, _ = downloader.video_key(line)
            if vid in have:
                tr.done("Đã có trong danh sách bên dưới")
            else:
                vf = tr.run(0, 0, 100, downloader.download_original, line)
                cache.save_video(vf.video_id, vf.source_url, vf.author, vf.title, vf.duration)
                name = "_".join(x for x in (_safe(vf.author, 24), vf.video_id.removeprefix("dy_")) if x) + ".mp4"
                items.append({"video_id": vf.video_id, "path": vf.path, "name": name, "author": vf.author,
                              "title": vf.title, "duration": vf.duration, "width": vf.width, "height": vf.height})
                have.add(vf.video_id)
                tr.done(f"Xong · {_size(vf.path)}")
        except Exception as e:  # noqa: BLE001  1 link lỗi không dừng cả lô
            tr.fail("Có lỗi")
            box.error(str(e))
        overall.progress(int(i / len(lines) * 100), text=f"Cả lô: {i}/{len(lines)} video")
    S.pop("dl_zip", None)  # danh sách đổi → làm lại file zip

# bỏ các file đã mất (server khởi động lại / dọn thư mục tạm)
items[:] = [it for it in items if Path(it["path"]).exists()]
if not items:
    st.stop()

st.subheader(f"Video đã tải ({len(items)})")
if len(items) > 1:
    c1, c2 = st.columns([2, 1])
    if c1.button(f"🗜️ Gộp {len(items)} video thành 1 file .zip", width="stretch"):
        with st.spinner("Đang gộp…"):
            S.dl_zip = _zip([(it["path"], it["name"]) for it in items])
    if S.get("dl_zip") and Path(S.dl_zip).exists():
        c2.download_button(f"⬇️ Tải .zip ({_size(S.dl_zip)})", Path(S.dl_zip).read_bytes(), Path(S.dl_zip).name,
                           mime="application/zip", type="primary", width="stretch")

for it in items:
    with st.container(border=True):
        left, right = st.columns([1, 2])
        left.video(it["path"])
        shape = "dọc" if it["height"] > it["width"] else ("vuông" if it["height"] == it["width"] else "ngang")
        m, s = divmod(int(it["duration"]), 60)
        right.markdown(f"**{it['author'] or 'Douyin'}** · {m}:{s:02d} · {it['width']}×{it['height']} ({shape}) · "
                       f"{_size(it['path'])}")
        if it["title"]:
            right.caption(it["title"][:300])
        right.download_button("⬇️ Tải video .mp4", Path(it["path"]).read_bytes(), it["name"], mime="video/mp4",
                              type="primary", key=f"dl_{it['video_id']}")

if st.button("🗑️ Xóa danh sách"):
    for it in items:
        downloader.cleanup(it["path"])
    if S.get("dl_zip"):
        downloader.cleanup(S.dl_zip)
    S.dl_items, S.dl_zip = [], None
    st.rerun()
st.caption("Video lưu tạm trên server — tải về máy xong thì bấm Xóa danh sách. Server khởi động lại sẽ tự xóa.")
