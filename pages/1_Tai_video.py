"""Trang 📥 Tải video: dán 1 hoặc nhiều link Douyin → tải bản gốc (không watermark, không nén) về máy."""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

import streamlit as st

import ai
import cache
import config
import downloader
import limits
import subtitles
import translator
from progress import Tracker

st.set_page_config(page_title="Tải video Douyin", page_icon="📥", layout="wide")
S = st.session_state
config.ensure_ffmpeg_on_path()

st.title("📥 Tải video Douyin")
st.caption("Dán 1 hoặc nhiều link → tải bản gốc **không logo Douyin, không nén**, giữ nguyên chất lượng, "
           "kèm tiêu đề dịch sang tiếng Việt → bấm nút để lưu về máy.")

items: list[dict] = S.setdefault("dl_items", [])


def _safe(name: str, limit: int = 40) -> str:
    name = re.sub(r"[\\/:*?\"<>|#\s]+", "_", name or "").strip("_.")
    return name[:limit].rstrip("_.")


def _size(path: str) -> str:
    return f"{Path(path).stat().st_size / 1048576:.1f} MB"


def _zip(videos: list[dict]) -> str:
    """Gộp video (+ phụ đề .srt, tiêu đề .txt nếu có) thành 1 file .zip (mp4 vốn đã nén nên không nén lại)."""
    out = config.TMP_DIR / f"douyin_{len(videos)}_video.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for it in videos:
            z.write(it["path"], it["name"])
            stem = Path(it["name"]).stem
            if it.get("srt"):
                z.writestr(stem + ".srt", it["srt"].encode("utf-8"))
            title_vi = it.get("title_vi") or it.get("ai_title")
            if title_vi or it["title"]:
                z.writestr(stem + ".txt", f"{title_vi}\n\nGốc: {it['title']}".strip().encode("utf-8"))
    return str(out)


def _subs(path: str, video_id: str, tr, step: int, lo: float, hi: float) -> tuple[str, str]:
    """Phụ đề tiếng Việt (.srt) + tiêu đề AI đặt. Dùng lại bản phân tích cũ nếu video đã xem rồi."""
    an = cache.get_analysis(video_id)
    if an is None:
        if not limits.can_use():
            raise ai.AIError(limits.LIMIT_MESSAGE.format(n=config.DAILY_LIMIT))
        an = tr.run(step, lo, hi, translator.analyze_for_subtitles, path, video_id)
        cache.save_analysis(video_id, an)
        limits.consume()
    else:
        tr.mark(step, "skip", hi)
    return subtitles.to_srt(an), an.get("tieu_de", "")


links = st.text_area("Mỗi dòng một link Douyin (dán cả đoạn chia sẻ cũng được)", height=120, key="dl_links")
want_subs = st.toggle("Dịch cả phụ đề lời nói trong video (file .srt tiếng Việt)", value=False,
                      help="AI phải xem hết video nên chậm hơn và tính vào lượt dùng mỗi ngày "
                           f"(còn {limits.remaining()}/{config.DAILY_LIMIT}). Video đã xem rồi thì không tính lượt.")
if st.button("📥 Tải video", type="primary", disabled=not links.strip()):
    lines = [x.strip() for x in links.splitlines() if x.strip()]
    overall = st.progress(0, text=f"Cả lô: 0/{len(lines)} video")
    have = {it["video_id"]: it for it in items}
    steps = ["Tải video gốc từ Douyin", "AI dịch tiêu đề"] + (["AI xem video, dịch phụ đề"] if want_subs else [])
    split = (50, 60) if want_subs else (85, 100)
    for i, line in enumerate(lines, 1):
        box = st.container(border=True)
        box.markdown(f"**{i}/{len(lines)}** · `{line[:80]}`")
        tr = Tracker(f"Video {i}/{len(lines)}", steps, box)
        try:
            vid, _ = downloader.video_key(line)
            old = have.get(vid)
            if old and (old.get("srt") or not want_subs):
                tr.done("Đã có trong danh sách bên dưới")
            elif old:  # đã tải, giờ chỉ thêm phụ đề
                tr.mark(0, "skip", split[0])
                tr.mark(1, "skip", split[1])
                old["srt"], old["ai_title"] = _subs(old["path"], vid, tr, 2, split[1], 100)
                tr.done("Đã thêm phụ đề")
            else:
                vf = tr.run(0, 0, split[0], downloader.download_original, line)
                cache.save_video(vf.video_id, vf.source_url, vf.author, vf.title, vf.duration)
                name = "_".join(x for x in (_safe(vf.author, 24), vf.video_id.removeprefix("dy_")) if x) + ".mp4"
                it = {"video_id": vf.video_id, "path": vf.path, "name": name, "author": vf.author,
                      "title": vf.title, "duration": vf.duration, "width": vf.width, "height": vf.height,
                      "title_vi": "", "srt": "", "ai_title": ""}
                items.append(it)
                have[vf.video_id] = it
                try:
                    it["title_vi"] = tr.run(1, split[0], split[1], translator.translate_title, vf.title)
                except Exception as e:  # noqa: BLE001  dịch lỗi vẫn giữ video
                    box.warning(f"Không dịch được tiêu đề: {e}")
                if want_subs:
                    try:
                        it["srt"], it["ai_title"] = _subs(vf.path, vf.video_id, tr, 2, split[1], 100)
                    except Exception as e:  # noqa: BLE001
                        box.warning(f"Không dịch được phụ đề: {e}")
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
            S.dl_zip = _zip(items)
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
        title_vi = it.get("title_vi") or it.get("ai_title")
        if title_vi:
            right.markdown("**Tiêu đề tiếng Việt** (bấm biểu tượng góc phải để copy):")
            right.code(title_vi, language=None, wrap_lines=True)
        if it["title"]:
            right.caption(f"Gốc: {it['title'][:300]}")
        b1, b2 = right.columns(2)
        b1.download_button("⬇️ Tải video .mp4", Path(it["path"]).read_bytes(), it["name"], mime="video/mp4",
                           type="primary", key=f"dl_{it['video_id']}", width="stretch")
        if it.get("srt"):
            b2.download_button("💬 Tải phụ đề .srt", it["srt"].encode("utf-8"), Path(it["name"]).with_suffix(".srt").name,
                               mime="application/x-subrip", key=f"srt_{it['video_id']}", width="stretch")

if st.button("🗑️ Xóa danh sách"):
    for it in items:
        downloader.cleanup(it["path"])
    if S.get("dl_zip"):
        downloader.cleanup(S.dl_zip)
    S.dl_items, S.dl_zip = [], None
    st.rerun()
st.caption("Video lưu tạm trên server — tải về máy xong thì bấm Xóa danh sách. Server khởi động lại sẽ tự xóa.")
