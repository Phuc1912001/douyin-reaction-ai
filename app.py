"""Giao diện Streamlit: dán link Douyin → AI xem video → reaction tiếng Việt + phụ đề → (tùy chọn) video reaction."""
from __future__ import annotations

import time
from pathlib import Path

import streamlit as st

import ai
import analyzer
import cache
import config
import downloader
import limits
import reactor
import subtitles
from progress import Tracker
from prompts import STYLES

st.set_page_config(page_title="Douyin Reaction AI", page_icon="🎬", layout="wide")

S = st.session_state
S.setdefault("current", None)  # {video_id, analysis, meta, video: bytes | None}
S.setdefault("style", next(iter(STYLES)))
S.setdefault("show_upload", False)
S.setdefault("error", None)


# ====================================================================== helpers
def show_error(e: Exception) -> None:
    if isinstance(e, ai.QuotaError):
        st.warning(str(e))
    elif isinstance(e, downloader.Blocked):
        st.warning(str(e))
        S.show_upload = True
    elif isinstance(e, (downloader.DownloadError, ai.AIError)):
        st.error(str(e))
    else:
        st.error(f"Có lỗi bất ngờ: {e}")


def load_cached(video_id: str) -> bool:
    analysis = cache.get_analysis(video_id)
    if not analysis:
        return False
    S.current = {
        "video_id": video_id,
        "analysis": analysis,
        "meta": cache.get_video(video_id) or {"video_id": video_id},
        "video": None,
    }
    return True


def analyze_and_save(vf: downloader.VideoFile, tr: Tracker, step: int, lo: float, hi: float) -> None:
    """Video mới: AI xem → lưu cache. Đếm 1 lượt."""
    cache.save_video(vf.video_id, vf.source_url, vf.author, vf.title, vf.duration)
    try:
        analysis = tr.run(step, lo, hi, analyzer.analyze, vf.path, vf.video_id, duration=vf.duration)
        tr.mark(step + 1, "run", hi)
        cache.save_analysis(vf.video_id, analysis)
        limits.consume()
        video_bytes = Path(vf.path).read_bytes()
    finally:
        downloader.cleanup(vf.path)  # xóa ngay, server miễn phí ít dung lượng
    S.current = {
        "video_id": vf.video_id,
        "analysis": analysis,
        "meta": cache.get_video(vf.video_id),
        "video": video_bytes,
    }
    tr.done("Xong! AI đang viết lời bình 👇")


def out_of_quota(tr: Tracker) -> None:
    tr.fail("Hết lượt hôm nay")
    st.warning(limits.LIMIT_MESSAGE.format(n=config.DAILY_LIMIT))


def run_from_link(text: str) -> None:
    S.error = None
    tr = Tracker("Đang xử lý video", ["Kiểm tra link", "Tải video từ Douyin", "AI xem video và dịch lời thoại",
                                      "Lưu kết quả"])
    try:
        video_id, _url = tr.run(0, 0, 5, lambda report: downloader.video_key(text))
        if load_cached(video_id):
            tr.done("Đã có sẵn kết quả ⚡")
            return
        if not limits.can_use():
            return out_of_quota(tr)
        vf = tr.run(1, 5, 40, downloader.download, text)
        analyze_and_save(vf, tr, 2, 40, 97)
    except Exception as e:  # noqa: BLE001
        tr.fail("Có lỗi, xem thông báo bên dưới")
        show_error(e)


def run_from_upload(file) -> None:
    S.error = None
    tr = Tracker("Đang xử lý file", ["Đọc và chuẩn bị video", "AI xem video và dịch lời thoại", "Lưu kết quả"])
    try:
        vf = tr.run(0, 0, 25, downloader.from_upload, file.getvalue(), file.name)
        if load_cached(vf.video_id):
            S.current["video"] = Path(vf.path).read_bytes()
            downloader.cleanup(vf.path)
            tr.done("Đã có sẵn kết quả ⚡")
            return
        if not limits.can_use():
            downloader.cleanup(vf.path)
            return out_of_quota(tr)
        vf.title = Path(file.name).stem
        analyze_and_save(vf, tr, 1, 25, 97)
    except Exception as e:  # noqa: BLE001
        tr.fail("Có lỗi, xem thông báo bên dưới")
        show_error(e)


def source_line(meta: dict) -> str:
    author = meta.get("author") or ""
    url = meta.get("source_url") or ""
    who = f"@{author}" if author else "tác giả gốc"
    return f"📌 Nguồn: [{who} trên Douyin]({url})" if url else f"📌 Nguồn: {who} trên Douyin"


# ====================================================================== input
st.title("🎬 Douyin Reaction AI")
st.caption("Dán link Douyin — AI xem hết video, dịch sang tiếng Việt và bình luận cho bạn.")

with st.form("input"):
    c1, c2 = st.columns([3, 1])
    link = c1.text_input(
        "Link Douyin", placeholder="Dán link hoặc cả đoạn text chia sẻ, ví dụ https://v.douyin.com/abc123/",
        label_visibility="collapsed",
    )
    style = c2.selectbox("Phong cách", list(STYLES), index=list(STYLES).index(S.style),
                         label_visibility="collapsed")
    submitted = st.form_submit_button("Reaction! 🔥", type="primary", width="stretch")

with st.expander("📁 Không tải được từ link? Tải file .mp4 lên", expanded=S.show_upload):
    up = st.file_uploader("Chọn video", type=["mp4", "mov", "webm", "m4v"], label_visibility="collapsed")
    up_clicked = st.button("Reaction file này", disabled=up is None)

if submitted:
    S.style = style
    if link.strip():
        run_from_link(link)
    else:
        st.info("Dán link Douyin vào ô trên trước nhé.")
if up_clicked and up is not None:
    S.style = style
    run_from_upload(up)


# ====================================================================== sidebar (vẽ sau khi xử lý để số lượt luôn đúng)
with st.sidebar:
    st.header("ℹ️ Thông tin")
    st.write(f"Bạn còn **{limits.remaining()}/{config.DAILY_LIMIT}** video mới hôm nay.")
    st.caption("Video đã có người xem rồi thì không tính lượt và hiện kết quả ngay.")
    with st.expander("📊 Thống kê token"):
        rows = cache.usage_report(30)
        if rows:
            st.dataframe(rows, hide_index=True)
        else:
            st.caption("Chưa có lần gọi AI nào.")
    st.caption(f"Model: {config.MODEL_ANALYZE} / {config.MODEL_TEXT} · độ phân giải {config.MEDIA_RES}")


# ====================================================================== home (chưa có kết quả)
cur = S.current
if cur is None:
    samples = cache.recent_videos(5)
    if samples:
        st.subheader("✨ Video mẫu — bấm xem ngay")
        cols = st.columns(len(samples))
        for col, v in zip(cols, samples):
            label = (cache.get_analysis(v["video_id"]) or {}).get("tieu_de") or v.get("title") or v["video_id"]
            if col.button(label[:40], key=f"sample_{v['video_id']}", width="stretch"):
                load_cached(v["video_id"])
                st.rerun()
    st.stop()


# ====================================================================== kết quả
analysis = cur["analysis"]
meta = cur["meta"] or {}
vid = cur["video_id"]
vtt = subtitles.to_vtt(analysis)

st.divider()
st.subheader(analysis.get("tieu_de") or meta.get("title") or "Kết quả")
left, right = st.columns([2, 3], gap="large")

with right:
    st.markdown("**📝 Tóm tắt**")
    st.write(analysis.get("tom_tat") or "_(không có)_")

    if analysis.get("boi_canh_van_hoa"):
        with st.expander("🇨🇳→🇻🇳 Giải thích văn hóa", expanded=True):
            for item in analysis["boi_canh_van_hoa"]:
                st.markdown(f"- **{item.get('thuat_ngu')}**: {item.get('giai_thich', '')}")

    st.markdown(f"**🎙️ Reaction — {S.style}**")
    text = cache.get_reaction(vid, S.style)
    if text:
        st.markdown(text)
    else:
        try:
            text = st.write_stream(reactor.react_stream(analysis, S.style, vid))
            if isinstance(text, list):
                text = "".join(map(str, text))
        except (ai.QuotaError, ai.AIError) as e:
            show_error(e)
            text = ""

    c1, c2 = st.columns([2, 1])
    new_style = c1.selectbox("Đổi phong cách", list(STYLES), index=list(STYLES).index(S.style),
                             key="restyle", label_visibility="collapsed")
    if c2.button("🔄 Đổi phong cách", width="stretch", disabled=new_style == S.style):
        S.style = new_style  # chỉ chạy lại bước chữ, không gửi lại video
        st.rerun()

    if text:
        with st.expander("📋 Copy lời bình"):
            st.code(text, language=None, wrap_lines=True)
    d1, d2, d3 = st.columns(3)
    d1.download_button("⬇️ Lời bình .txt", (text or "").encode("utf-8"), f"{vid}_reaction.txt",
                       width="stretch", disabled=not text)
    d2.download_button("⬇️ Phụ đề .vtt", vtt.encode("utf-8"), f"{vid}.vi.vtt", width="stretch")
    d3.download_button("⬇️ Phụ đề .srt", subtitles.to_srt(analysis).encode("utf-8"), f"{vid}.vi.srt",
                       width="stretch")
    st.caption(source_line(meta))

with left:
    if cur.get("video") is None and meta.get("source_url"):
        # link đã cache: kết quả chữ đã hiện, giờ mới tải video để xem (không tốn AI)
        tr = Tracker("Đang tải video để xem kèm phụ đề", ["Tải video (không tốn lượt AI)"])
        try:
            vf = tr.run(0, 0, 100, downloader.download, meta["source_url"])
            cur["video"] = Path(vf.path).read_bytes()
            downloader.cleanup(vf.path)
            tr.done("Đã tải video")
        except Exception:  # noqa: BLE001
            tr.fail("Không tải được video để xem")
            cur["video"] = b""
    if cur.get("video"):
        st.video(cur["video"], subtitles={"Tiếng Việt": vtt.encode("utf-8")})
        st.caption("Bật phụ đề **Tiếng Việt** bằng nút CC trên trình phát.")
    elif meta.get("source_url"):
        st.info(f"Không tải được video để xem. [Mở trên Douyin]({meta['source_url']})")

    with st.expander("🔍 Bản phân tích chi tiết (để tự kiểm tra AI)"):
        st.dataframe(
            [
                {"giây": f"{d['bat_dau']:.1f}–{d['ket_thuc']:.1f}", "lời gốc": d["loi_goc"],
                 "dịch": d["loi_dich"], "chữ trên màn hình": d["chu_tren_man_hinh"], "hình": d["hinh_anh"]}
                for d in analysis.get("dien_bien", [])
            ],
            hide_index=True,
        )
        if analysis.get("diem_hai"):
            st.markdown("**Điểm hài:** " + " · ".join(f"{x['giay']:.0f}s {x['mo_ta']}" for x in analysis["diem_hai"]))
        if cur.get("video") and st.button("🔎 AI đọc sai chữ? Phân tích lại ở độ nét cao (tốn 1 lượt)",
                                          disabled=not limits.can_use()):
            src = config.TMP_DIR / f"{vid}_hi_{int(time.time())}.mp4"
            src.write_bytes(cur["video"])
            tr = Tracker("Đang phân tích lại ở độ nét cao", ["AI xem lại video (độ nét cao, 2 khung hình/giây)"])
            try:
                new = tr.run(0, 0, 100, analyzer.analyze, str(src), vid, fps=2, media_res="HIGH",
                             duration=meta.get("duration") or analysis.get("thoi_luong"))
                tr.done()
                cache.save_analysis(vid, new)
                cache.clear_derived(vid)
                limits.consume()
                cur["analysis"] = new
                st.rerun()
            except (ai.QuotaError, ai.AIError) as e:
                tr.fail("Có lỗi")
                show_error(e)
            finally:
                downloader.cleanup(str(src))


# ====================================================================== giai đoạn 5: tạo video
st.divider()
st.subheader("🎞️ Tạo video reaction tự động")
st.caption(
    "AI đọc lời reaction bằng giọng tiếng Việt, đúng giây từng cảnh, kèm zoom và dừng hình. "
    "Video ra dài bằng video gốc (cộng vài giây dừng hình), 720p. "
    "Video dài render lâu hơn — nên chạy trên máy tính của bạn (server miễn phí render chậm)."
)

import tts  # noqa: E402  (chỉ cần khi tạo video)

v1, v2, v3 = st.columns(3)
layout = v1.radio("Khung hình", ["9:16", "16:9"], horizontal=True)
voice_label = v2.selectbox(
    "Giọng đọc", list(tts.VOICES),
    help="Muốn giọng Adam thật của ElevenLabs: thêm ELEVENLABS_API_KEY vào Secrets (gói free ~10.000 ký tự/tháng).",
)
preview = v3.toggle("Xem trước kịch bản", value=False, help="Tắt để chạy tự động 100%")
show_text = v3.toggle("Hiện chữ trên video", value=False,
                      help="Mặc định tắt: không có chữ nào trên video vì giọng AI đã đọc. "
                           "Bật để thêm phụ đề, chữ meme, tiêu đề và dòng nguồn.")


RENDER_STEPS = ["Tạo giọng đọc tiếng Việt", "Dựng video: zoom, dừng hình", "Ghép giọng AI vào video",
                "Xuất file .mp4"]
RENDER_PHASES = [0.0, 0.22, 0.67, 0.72]  # tiến độ (0–1) mà editor.render bắt đầu mỗi bước trên


def script_job(an: dict, video_id: str, duration: float, force: bool = False):
    """Hàm chạy trong Tracker: lấy kịch bản từ cache hoặc nhờ AI viết."""
    import script_writer

    style, lay = S.style, layout  # luồng phụ không đọc được session_state → lấy trước
    reaction = cache.get_reaction(video_id, style)  # video đọc đúng đoạn reaction đang hiện trên trang

    def job(report):
        sc = None if force else cache.get_script(video_id, style)
        if not script_writer.is_fresh(sc, reaction):
            report(0.0, 1.0, "AI đang cắt lời reaction thành câu và canh đúng giây…", 10)
            sc = script_writer.write_script(an, style, duration, lay, video_id, reaction)
        return {**sc, "layout": lay}

    return job


def render_job(src: str, sc: dict, an: dict, out: Path, author: str):
    import editor

    voice, text_on = tts.VOICES[voice_label], show_text

    def job(report):
        return editor.render(src, sc, an, str(out), voice=voice, author=author, report=report,
                             show_text=text_on)

    return job


def video_duration() -> float:
    return float(meta.get("duration") or analysis.get("thoi_luong") or 60)


def make_video(sc: dict | None, force_script: bool = False, only_script: bool = False) -> dict | None:
    """Kịch bản (nếu chưa có) → dựng video, hiện % và từng bước."""
    steps = ([] if sc else ["AI viết kịch bản edit"]) + ([] if only_script else RENDER_STEPS)
    tr = Tracker("Đang viết kịch bản" if only_script else "Đang tạo video reaction", steps)
    src = None
    try:
        first = 0
        if sc is None:
            sc = tr.run(0, 0, 100 if only_script else 12, script_job(analysis, vid, video_duration(), force_script))
            first = 1
        if only_script:
            tr.done("Kịch bản xong — sửa bên dưới rồi bấm Render")
            return sc
        if not cur.get("video"):
            tr.fail("Chưa có file video")
            st.error("Chưa có file video để edit. Tải file .mp4 lên ở ô phía trên rồi thử lại.")
            return sc
        src = config.TMP_DIR / f"{vid}_src_{int(time.time())}.mp4"
        src.write_bytes(cur["video"])
        out = config.OUTPUT_DIR / f"{vid}_{S.style}_{layout.replace(':', 'x')}.mp4".replace(" ", "_")
        tr.run(first, 12 if first else 0, 100, render_job(str(src), sc, analysis, out, meta.get("author") or ""),
               phases=[(first + k, ph) for k, ph in enumerate(RENDER_PHASES)])
        tr.done("Xong video! 🎉")
        S.rendered = str(out)
    except (ai.QuotaError, ai.AIError) as e:
        tr.fail("Có lỗi")
        show_error(e)
    except Exception as e:  # noqa: BLE001
        tr.fail("Dựng video lỗi")
        st.error(f"Dựng video lỗi: {e}")
    finally:
        if src:
            downloader.cleanup(str(src))
    return sc


if st.button("🎬 Tạo video", type="primary", width="stretch"):
    if preview:
        S.draft = make_video(None, only_script=True)
    else:
        make_video(None)

if preview and S.get("draft") and S.draft.get("su_kien") is not None:
    st.markdown("**Kịch bản** — sửa câu nói, mốc giây, chữ meme rồi bấm Render.")
    S.draft["tieu_de"] = st.text_input("Tiêu đề", S.draft.get("tieu_de", ""))
    rows = [{"giay": e.get("giay"), "loai": e.get("loai"), "cau": e.get("cau", ""),
             "chu": e.get("chu", ""), "keo_dai": e.get("keo_dai")} for e in S.draft["su_kien"]]
    edited = st.data_editor(
        rows,
        num_rows="dynamic",
        column_config={
            "giay": st.column_config.NumberColumn("Giây", min_value=0.0, step=0.1),
            "loai": st.column_config.SelectboxColumn("Loại", options=["noi", "zoom", "chu_to", "dung_hinh"]),
            "cau": st.column_config.TextColumn("Câu nói", width="large"),
            "chu": st.column_config.TextColumn("Chữ meme"),
            "keo_dai": st.column_config.NumberColumn("Kéo dài (s)", min_value=0.5, max_value=3.0, step=0.1),
        },
        width="stretch",
        key="script_editor",
    )
    if st.button("▶️ Render với kịch bản này", type="primary"):
        import script_writer

        final = script_writer.validate({**S.draft, "su_kien": list(edited)}, video_duration(), layout)
        cache.save_script(vid, S.style, final)
        make_video(final)

if S.get("rendered") and Path(S.rendered).exists() and Path(S.rendered).name.startswith(vid):
    st.video(S.rendered)
    st.download_button("⬇️ Tải video .mp4", Path(S.rendered).read_bytes(), Path(S.rendered).name,
                       mime="video/mp4", type="primary")


# ====================================================================== chạy lô
with st.expander("📦 Chạy lô — dán nhiều link, máy tự edit lần lượt"):
    batch = st.text_area("Mỗi dòng một link Douyin", height=120)
    if st.button("Chạy lô", disabled=not batch.strip()):
        lines = [x for x in batch.splitlines() if x.strip()]
        overall = st.progress(0, text=f"Cả lô: 0/{len(lines)} video")
        for i, line in enumerate(lines, 1):
            box = st.container(border=True)
            box.markdown(f"**{i}/{len(lines)}** · `{line.strip()[:80]}`")
            tr = Tracker(f"Video {i}/{len(lines)}",
                         ["Tải video từ Douyin", "AI xem video", "AI viết kịch bản edit", *RENDER_STEPS], box)
            vf = None
            try:
                vf = tr.run(0, 0, 15, downloader.download, line)
                cache.save_video(vf.video_id, vf.source_url, vf.author, vf.title, vf.duration)
                an = cache.get_analysis(vf.video_id)
                if an is None:
                    if not limits.can_use():
                        raise ai.AIError(limits.LIMIT_MESSAGE.format(n=config.DAILY_LIMIT))
                    an = tr.run(1, 15, 45, analyzer.analyze, vf.path, vf.video_id, duration=vf.duration)
                    cache.save_analysis(vf.video_id, an)
                    limits.consume()
                else:
                    tr.mark(1, "skip", 45)  # đã có trong cache
                sc = tr.run(2, 45, 52, script_job(an, vf.video_id, vf.duration))
                out = config.OUTPUT_DIR / f"{vf.video_id}_{layout.replace(':', 'x')}.mp4"
                tr.run(3, 52, 100, render_job(vf.path, sc, an, out, vf.author),
                       phases=[(3 + k, ph) for k, ph in enumerate(RENDER_PHASES)])
                tr.done("Xong 🎉")
                box.video(str(out))
                box.download_button("⬇️ Tải", out.read_bytes(), out.name, mime="video/mp4", key=f"dl_{i}")
            except ai.QuotaError as e:
                tr.fail("Hết lượt AI")
                box.warning(str(e))
                break  # hết quota thì dừng cả lô
            except Exception as e:  # noqa: BLE001
                tr.fail("Có lỗi")
                box.error(str(e))
            finally:
                if vf:
                    downloader.cleanup(vf.path)
                overall.progress(int(i / len(lines) * 100), text=f"Cả lô: {i}/{len(lines)} video")
