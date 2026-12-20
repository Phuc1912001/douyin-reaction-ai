"""Dán link Douyin → web lấy bản gốc (không logo, không nén) lưu vào kho, chạy nền → xem / tải về máy / xóa.

Kho lâu dài: Hugging Face (storage.py), cần HF_TOKEN + APP_PASSWORD trong Secrets.
Chưa cài kho: video chỉ giữ tạm trên server, mất khi app khởi động lại.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import streamlit as st

import auth
import config
import downloader
import jobs
import storage
import translate

st.set_page_config(page_title="Tải video Douyin", page_icon="📥", layout="wide")
S = st.session_state
config.ensure_ffmpeg_on_path()

USE_LIB = storage.enabled()  # có kho Hugging Face hay chỉ lưu tạm
local: dict[str, str] = S.setdefault("local_files", {})  # video_id → file trên server (khỏi tải lại từ kho)


# ------------------------------------------------------------------ tiện ích
def _mb(n: float) -> str:
    return f"{n / 1073741824:.2f} GB" if n >= 1073741824 else f"{n / 1048576:.1f} MB"


def _info_line(v: dict) -> str:
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    shape = "dọc" if h > w else ("vuông" if h == w else "ngang")
    m, s = divmod(int(v.get("duration") or 0), 60)
    return f"**{v.get('author') or 'Douyin'}** · {m}:{s:02d} · {w}×{h} ({shape}) · {_mb(int(v.get('size') or 0))}"


@st.cache_data(ttl=3600, show_spinner=False)
def _vi(title: str) -> str:
    return translate.to_vi(title)


def title_vi(v: dict) -> str:
    """Tiêu đề tiếng Việt: đã lưu trong kho thì dùng luôn, video cũ chưa có thì dịch (nhớ 1 giờ)."""
    return v.get("title_vi") or _vi(v.get("title") or "")


# ------------------------------------------------------------------ danh sách video (kho hoặc tạm)
def videos() -> list[dict]:
    if not USE_LIB:
        return [v for v in jobs.tmp_items if Path(v["path"]).exists()]
    if S.get("lib") is None:
        S.lib = storage.list_videos()
    return S.lib


def video_file(vid: str) -> str:
    """Đường dẫn file trên server: có sẵn thì dùng, không thì tải từ kho về."""
    p = local.get(vid) or next((v["path"] for v in jobs.tmp_items if v["video_id"] == vid), None)
    if p and Path(p).exists():
        return p
    local[vid] = storage.fetch(vid)
    return local[vid]


def remove(vid: str) -> None:
    if USE_LIB:
        storage.delete(vid)
        S.lib = [v for v in S.lib if v["video_id"] != vid]
    else:
        jobs.remove_tmp(vid)
    downloader.cleanup(local.pop(vid, None))


# ================================================================== khóa mật khẩu
st.title("📥 Tải video Douyin")
if USE_LIB:
    if not config.get("APP_PASSWORD"):
        st.warning("Kho video đang khóa vì chưa đặt mật khẩu. Thêm dòng `APP_PASSWORD = \"...\"` vào Secrets.")
        st.stop()
    if S.get("cookie_action") == "clear":
        S.cookie_action = None
        auth.clear_cookie()  # vừa bấm Khóa lại → xóa cookie nhớ đăng nhập
    if not S.get("unlocked") and not S.get("locked_out") and auth.remembered():
        S.unlocked = True  # cookie nhớ đăng nhập còn hạn → vào luôn
    if not S.get("unlocked"):
        with st.form("unlock"):
            pw = st.text_input("Mật khẩu", type="password")
            remember = st.checkbox(f"Nhớ đăng nhập trên máy này {auth.DAYS} ngày", value=True)
            if st.form_submit_button("🔓 Mở khóa", type="primary"):
                if auth.check_password(pw):
                    S.unlocked, S.locked_out = True, False
                    S.cookie_action = "write" if remember else None
                    st.rerun()
                st.error("Sai mật khẩu.")
        st.stop()
    if S.pop("cookie_action", None) == "write":
        auth.write_cookie()

# ================================================================== dán link
st.caption("Dán link Douyin rồi nhấn **Enter**: web lấy video gốc **không logo, không nén** và "
           + ("**lưu vào kho**" if USE_LIB else "giữ tạm trên server")
           + " — **không tải về máy bạn**. Muốn có file trên máy thì bấm **⬇️ Tải về máy** ở video đó. "
             "Việc chạy nền trên server: **đóng web vẫn chạy tiếp**.")
link = st.container().chat_input("Dán link Douyin vào đây rồi nhấn Enter (nhiều link: mỗi dòng 1 link)")
if not USE_LIB:
    st.info("Chưa cài kho nên video **mất khi app khởi động lại**. Muốn lưu lâu dài (free ~100GB): "
            "thêm `HF_TOKEN` (token Write của huggingface.co) và `APP_PASSWORD` vào Secrets.")
if link:
    try:
        n = jobs.add(link)
        st.toast(f"Đã thêm {n} link vào hàng chờ" if n else "Link này đang trong hàng chờ rồi")
    except storage.StorageError as e:
        st.error(str(e))

STATE = {"waiting": ("⏳", "Đang chờ"), "running": ("🔄", "Đang chạy"), "done": ("✅", "Xong"),
         "skipped": ("↩️", "Bỏ qua"), "error": ("❌", "Lỗi")}


@st.fragment(run_every=2 if jobs.active() else None)
def queue_panel() -> None:
    """Hàng chờ: tự cập nhật mỗi 2 giây khi còn việc; video mới lưu xong thì tải lại danh sách kho."""
    js = jobs.snapshot()
    if not js:
        return
    busy = sum(j["state"] in ("waiting", "running") for j in js)
    c1, c2 = st.columns([3, 1])
    c1.markdown(f"#### Hàng chờ · {busy} việc đang làm" if busy else "#### Hàng chờ · đã xong hết")
    if c2.button("🧹 Xóa việc đã xong", width="stretch", disabled=busy == len(js)):
        jobs.clear_finished()
        st.rerun(scope="fragment")
    for j in js[:20]:
        icon, label = STATE[j["state"]]
        with st.container(border=True):
            st.markdown(f"{icon} **{label}** · `{j['link'][:80]}`" + (f"  \n{j['title'][:120]}" if j["title"] else ""))
            if j["state"] == "running":
                st.progress(min(int(j["pct"]), 100), text=j["msg"])
            elif j["state"] == "error":
                st.error(j["msg"])
            elif j["state"] == "skipped":
                st.caption(j["msg"])
    # Chỉ khi khung này TỰ cập nhật một mình (không phải lúc cả trang đang chạy vì bạn vừa bấm nút)
    # mới vẽ lại cả trang: có video mới thì hiện vào kho, hết việc thì tắt tự cập nhật.
    if not S.get("full_run") and (S.get("seen_version") != jobs.version or (busy == 0 and S.get("was_busy"))):
        S.was_busy = False
        st.rerun()
    S.was_busy = busy > 0


# có video mới lưu xong / bị xóa → tải lại danh sách kho (không bắt vẽ lại, để không mất cú bấm của bạn)
if S.get("seen_version") != jobs.version:
    S.seen_version = jobs.version
    S.lib = None
S.full_run = True
queue_panel()
S.full_run = False

try:
    lib = videos()
except storage.StorageError as e:
    st.error(str(e))
    st.stop()

# ================================================================== danh sách video
st.divider()
used = sum(int(v.get("size") or 0) for v in lib)
h1, h2, h3 = st.columns([3, 1, 1])
if USE_LIB:
    h1.markdown(f"### 📚 Kho video · {len(lib)} video")
    h1.progress(min(used / (storage.QUOTA_GB * 1073741824), 1.0), text=f"Đã dùng {_mb(used)} / {storage.QUOTA_GB} GB")
    if h2.button("🔄 Làm mới", width="stretch"):
        S.lib = None
        st.rerun()
    if h3.button("🔒 Khóa lại", width="stretch", help="Khóa và quên đăng nhập trên máy này"):
        S.unlocked, S.locked_out, S.cookie_action = False, True, "clear"
        st.rerun()
else:
    h1.markdown(f"### Video đã tải · {len(lib)} video · {_mb(used)}")

if not lib:
    st.info("Chưa có video nào. Dán link ở ô phía trên rồi nhấn Enter." if not jobs.active()
            else "Video đang được lấy về, xong sẽ hiện ở đây.")
    st.stop()

f1, f2 = st.columns([4, 1])
q = f1.text_input("🔎 Tìm theo tiêu đề / tác giả", key="lib_q").strip().lower()
cols = f2.selectbox("Số cột", [3, 4, 5, 6], index=1, key="lib_cols")
shown = [v for v in lib if not q or q in f"{v.get('title') or ''} {v.get('title_vi') or ''} {v.get('author') or ''}".lower()]
per_page = cols * 3  # 3 hàng mỗi trang
pages = max(1, -(-len(shown) // per_page))
page = st.number_input(f"Trang (1–{pages})", 1, pages, 1, key="lib_page") if pages > 1 else 1
batch = shown[(page - 1) * per_page: page * per_page]

for row in range(0, len(batch), cols):
    for col, v in zip(st.columns(cols), batch[row: row + cols]):
        vid = v["video_id"]
        with col.container(border=True):
            try:
                st.video(video_file(vid))
            except storage.StorageError as e:
                st.error(str(e))
            m, sec = divmod(int(v.get("duration") or 0), 60)
            st.caption(f"**{(v.get('author') or 'Douyin')[:20]}** · {m}:{sec:02d} · {_mb(int(v.get('size') or 0))}")
            vi = title_vi(v)
            t = vi or v.get("title") or ""
            if t:
                st.caption(t[:80] + ("…" if len(t) > 80 else ""))
            b1, b2, b3 = st.columns(3)
            b1.download_button("⬇️", lambda vid=vid: Path(video_file(vid)).read_bytes(),
                               v.get("name") or f"{vid}.mp4", mime="video/mp4", type="primary",
                               key=f"dl_{vid}", width="stretch", help="Tải về máy")
            with b2.popover("ℹ️", width="stretch", help="Thông tin, copy tiêu đề"):
                st.markdown(_info_line(v))
                if v.get("saved_at"):
                    st.caption(f"Lưu lúc {dt.datetime.fromtimestamp(v['saved_at']):%d/%m/%Y %H:%M}")
                if v.get("source_url"):
                    st.markdown(f"[Mở link gốc trên Douyin]({v['source_url']})")
                if vi:
                    st.markdown("**Tiêu đề tiếng Việt**")
                    st.code(vi, language=None, wrap_lines=True)
                if v.get("title"):
                    st.markdown("**Tiêu đề gốc**")
                    st.code(v["title"], language=None, wrap_lines=True)
            with b3.popover("🗑️", width="stretch", help="Xóa"):
                st.write("Xóa vĩnh viễn video này?")
                if st.button("Xóa vĩnh viễn", type="primary", key=f"del_{vid}"):
                    try:
                        with st.spinner("Đang xóa…"):
                            remove(vid)
                        st.rerun()
                    except storage.StorageError as e:
                        st.error(str(e))
