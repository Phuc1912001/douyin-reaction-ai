"""Ghép video gốc + giọng AI + phụ đề + hiệu ứng → file .mp4 reaction hoàn chỉnh.

Quy trình:
1. Đọc từng câu "noi" thành giọng (edge-tts).
2. Tính các điểm dừng hình: do kịch bản yêu cầu, hoặc tự thêm khi câu nói dài hơn khoảng trống.
3. Cắt video gốc thành từng đoạn tại các mốc dừng hình / zoom; mỗi đoạn tự zoom và giữ khung hình cuối.
4. Nối các đoạn, dựng khung 9:16 (hoặc 16:9) với nền mờ, gắn phụ đề .ass, ducking âm thanh gốc.
"""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import config
import subtitles
import tts
from downloader import probe, run_ffmpeg

config.ensure_ffmpeg_on_path()
from pydub import AudioSegment  # noqa: E402  (cần ffmpeg trong PATH trước khi import)

FPS = 30
SR = 44100
ZOOM = 1.3
MAX_AUTO_FREEZE = 5.0
SIZES = {"9:16": (720, 1280), "16:9": (1280, 720)}


@dataclass
class Speech:
    t: float  # giây trên video gốc
    text: str
    path: str = ""
    dur: float = 0.0
    out_t: float = 0.0  # giây trên video đầu ra


@dataclass
class Plan:
    duration: float
    freezes: dict[float, float] = field(default_factory=dict)  # giây gốc → số giây dừng
    zooms: list[tuple[float, float]] = field(default_factory=list)

    def add_freeze(self, t: float, d: float) -> None:
        t = round(min(max(t, 0.0), self.duration), 2)
        self.freezes[t] = round(self.freezes.get(t, 0.0) + d, 2)

    def out_time(self, t: float) -> float:
        """Đổi mốc trên video gốc sang mốc trên video đầu ra (cộng các lần dừng hình trước đó)."""
        return t + sum(d for ft, d in self.freezes.items() if ft < t)

    @property
    def total(self) -> float:
        return self.duration + sum(self.freezes.values())


# ------------------------------------------------------------------ bước 1–2
def _synth_all(speeches: list[Speech], voice: str, work: Path, report) -> None:
    for i, s in enumerate(speeches):
        n = len(speeches)
        report(0.20 * i / n, 0.20 * (i + 1) / n, f"Đang tạo giọng đọc câu {i + 1}/{n}…", 3)
        s.path = tts.synth(s.text, work / f"voice_{i}.mp3", voice)
        s.dur = len(AudioSegment.from_file(s.path)) / 1000


def _fit_speeches(speeches: list[Speech], plan: Plan, voice: str, work: Path) -> None:
    """Câu nói dài hơn khoảng trống tới câu sau: tăng tốc 15% nếu đủ, không thì dừng hình chờ AI nói xong."""
    for i, s in enumerate(speeches):
        start = plan.out_time(s.t)
        nxt = plan.out_time(speeches[i + 1].t) if i + 1 < len(speeches) else plan.total
        gap = nxt - start - 0.25
        if s.dur <= gap:
            continue
        over = s.dur - gap
        if over <= s.dur * 0.13:
            s.path = tts.synth(s.text, work / f"voice_{i}_fast.mp3", voice, speed=15)
            s.dur = len(AudioSegment.from_file(s.path)) / 1000
            if s.dur <= gap:
                continue
            over = s.dur - gap
        is_last = i + 1 >= len(speeches)
        if is_last:  # câu cuối: giữ khung hình cuối video tới khi nói xong
            plan.add_freeze(plan.duration, over + 0.2)
            continue
        # dừng hình một chút; còn thiếu thì lùi câu sau lại để hai câu không đè lên nhau
        freeze = min(over + 0.2, MAX_AUTO_FREEZE)
        plan.add_freeze(s.t, freeze)
        left = over + 0.2 - freeze
        if left > 0:
            nxt_s = speeches[i + 1]
            pushed = nxt_s.t + left
            if pushed >= plan.duration - 0.1:  # hết video: dồn về cuối, câu sau sẽ dừng hình ở khung cuối
                pushed = plan.duration
            nxt_s.t = round(pushed, 2)
            for a, b in zip(speeches[i + 1:], speeches[i + 2:]):  # giữ đúng thứ tự
                b.t = max(b.t, a.t)
    end = _place(speeches, plan)
    if end > plan.total:  # lời bình dài hơn video: giữ khung hình cuối tới khi đọc xong
        plan.add_freeze(plan.duration, end - plan.total + 0.3)


def _place(speeches: list[Speech], plan: Plan) -> float:
    """Mốc đọc trên video đầu ra; câu sau luôn bắt đầu sau khi câu trước đọc xong. Trả về lúc đọc xong câu cuối."""
    end = 0.0
    for s in speeches:
        s.out_t = max(plan.out_time(s.t), end + 0.1 if end else 0.0)
        end = s.out_t + s.dur
    return end


def _voice_track(speeches: list[Speech], total: float, out: Path) -> None:
    track = AudioSegment.silent(duration=int(total * 1000) + 200, frame_rate=SR)
    for s in speeches:
        clip = AudioSegment.from_file(s.path).set_frame_rate(SR) + 2  # to hơn chút cho rõ
        track = track.overlay(clip, position=int(s.out_t * 1000))
    track.set_channels(2).export(out, format="wav")


# ------------------------------------------------------------------ bước 3
def _segments(plan: Plan) -> list[tuple[float, float]]:
    pts = {0.0, plan.duration}
    pts.update(t for t in plan.freezes if 0 < t < plan.duration)
    for a, b in plan.zooms:
        pts.update(x for x in (a, b) if 0 < x < plan.duration)
    pts = sorted({round(p, 2) for p in pts})
    merged = [pts[0]]
    for p in pts[1:]:
        if p - merged[-1] >= 0.1:
            merged.append(p)
        else:
            merged[-1] = p if p == plan.duration else merged[-1]
    if merged[-1] != plan.duration:
        merged[-1] = plan.duration
    return list(zip(merged[:-1], merged[1:]))


def _snap(plan: Plan, segs: list[tuple[float, float]]) -> None:
    """Dời mốc dừng hình về ranh giới đoạn gần nhất (sau khi gộp các đoạn quá ngắn)."""
    bounds = sorted({a for a, _ in segs} | {segs[-1][1]})
    snapped: dict[float, float] = {}
    for t, d in plan.freezes.items():
        nb = min(bounds, key=lambda b: abs(b - t))
        nb = round(nb, 2)
        snapped[nb] = round(snapped.get(nb, 0) + d, 2)
    plan.freezes = snapped


def _render_segments(src: str, info: dict, plan: Plan, work: Path, report) -> Path:
    has_audio = info["has_audio"]
    w0, h0 = info["width"] // 2 * 2, info["height"] // 2 * 2
    segs = _segments(plan)
    _snap(plan, segs)
    lst = []
    for i, (a, b) in enumerate(segs):
        lo, hi = 0.22 + 0.43 * i / len(segs), 0.22 + 0.43 * (i + 1) / len(segs)
        msg = f"Đang dựng đoạn {i + 1}/{len(segs)} (zoom, dừng hình)…"
        report(lo, None, msg)
        mid = (a + b) / 2
        zoom = any(za <= mid < zb for za, zb in plan.zooms)
        lead = plan.freezes.get(0.0, 0.0) if i == 0 else 0.0
        trail = plan.freezes.get(round(b, 2), 0.0)
        vf = [f"fps={FPS}", f"scale={w0}:{h0}", "setsar=1"]
        if zoom:  # cắt giữa khung rồi phóng lại đúng kích thước gốc để các đoạn nối khớp nhau
            vf += [f"crop={int(w0 / ZOOM)}:{int(h0 / ZOOM)}", f"scale={w0}:{h0}", "setsar=1"]
        if trail:
            vf.append(f"tpad=stop_mode=clone:stop_duration={trail}")
        if lead:
            vf.append(f"tpad=start_mode=clone:start_duration={lead}")
        vf.append("format=yuv420p")
        seg_len = (b - a) + trail + lead
        af = [f"aresample={SR}", "aformat=sample_fmts=s16:channel_layouts=stereo"]
        if lead:
            af.append(f"adelay=delays={int(lead * 1000)}:all=1")
        af.append(f"apad=whole_dur={seg_len:.3f}")
        out = work / f"seg_{i:03d}.mkv"
        args = ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", src]
        if not has_audio:
            args += ["-f", "lavfi", "-t", f"{seg_len:.3f}", "-i", f"anullsrc=r={SR}:cl=stereo"]
        args += [
            "-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0",
            "-vf", ",".join(vf), "-af", ",".join(af),
            "-t", f"{seg_len:.3f}",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "16",
            "-c:a", "pcm_s16le", str(out),
        ]
        run_ffmpeg(args, duration=seg_len, on_progress=lambda f, lo=lo, hi=hi, msg=msg: report(lo + (hi - lo) * f, None, msg))
        lst.append(f"file '{out.name}'")
    (work / "list.txt").write_text("\n".join(lst), encoding="utf-8")
    joined = work / "joined.mkv"
    run_ffmpeg(["-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", joined.name], cwd=str(work))
    return joined


# ------------------------------------------------------------------ bước 4
def _final(joined: Path, voice_wav: Path, ass: Path | None, work: Path, out: str, layout: str, total: float,
           report) -> None:
    W, H = SIZES[layout]
    box_h = int(H * 0.80) // 2 * 2 if layout == "9:16" else H
    subs_filter = f"subtitles={ass.name}:fontsdir=fonts," if ass else ""
    fc = (
        f"[0:v]split=2[bgsrc][fgsrc];"
        f"[bgsrc]scale={W // 4}:{H // 4}:force_original_aspect_ratio=increase,crop={W // 4}:{H // 4},"
        f"boxblur=8:2,scale={W}:{H},eq=brightness=-0.12[bg];"
        f"[fgsrc]scale={W}:{box_h}:force_original_aspect_ratio=decrease:force_divisible_by=2[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{subs_filter}format=yuv420p[v];"
        f"[0:a]aresample={SR},aformat=channel_layouts=stereo[orig];"
        f"[1:a]aresample={SR},aformat=channel_layouts=stereo,asplit=2[sc][vo];"
        f"[orig][sc]sidechaincompress=threshold=0.03:ratio=10:attack=20:release=400[duck];"
        f"[duck][vo]amix=inputs=2:duration=first:normalize=0[a]"
    )
    run_ffmpeg(
        [
            "-i", joined.name, "-i", voice_wav.name,
            "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
            "-t", f"{total:.3f}", "-r", str(FPS),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
            str(Path(out).resolve()),
        ],
        cwd=str(work),
        duration=total,
        on_progress=lambda f: report(0.72 + 0.28 * f, None, f"Đang xuất video .mp4 {int(f * 100)}%"),
    )


# ------------------------------------------------------------------ chính
def render(
    video_path: str,
    script: dict,
    analysis: dict,
    out_path: str,
    voice: str = tts.DEFAULT_VOICE,
    author: str = "",
    report: Callable[..., None] | None = None,
    show_text: bool = False,
) -> str:
    """Tạo video reaction. Trả về đường dẫn file .mp4.

    show_text=False: không có chữ nào trên video (giọng AI đã nói rồi) — chỉ zoom, dừng hình, giọng đọc.
    """
    """report(a, b, chữ, est): tiến độ 0–1, xem progress.py."""
    report = report or (lambda *a, **k: None)
    info = probe(video_path)
    duration = config.limit_duration(info["duration"])
    layout = script.get("layout") if script.get("layout") in SIZES else "9:16"
    W, H = SIZES[layout]
    plan = Plan(duration=round(duration, 2))

    speeches: list[Speech] = []
    memes: list[tuple[float, float, str]] = []  # (giây gốc, kéo dài, chữ)
    for e in script.get("su_kien", []):
        t = min(max(float(e.get("giay", 0)), 0.0), duration)
        k = float(e.get("keo_dai", 1.5))
        if e["loai"] == "noi":
            speeches.append(Speech(t=t, text=e["cau"]))
        elif e["loai"] == "dung_hinh":
            plan.add_freeze(t, k)
        elif e["loai"] == "zoom":
            plan.zooms.append((round(t, 2), round(min(t + k, duration), 2)))
        elif e["loai"] == "chu_to" and show_text:
            memes.append((t, k, e["chu"]))
    speeches.sort(key=lambda s: s.t)

    work = Path(tempfile.mkdtemp(prefix="edit_", dir=config.TMP_DIR))
    try:
        (work / "fonts").mkdir()
        for f in config.FONTS_DIR.glob("*.ttf"):
            shutil.copy(f, work / "fonts" / f.name)

        _synth_all(speeches, voice, work, report)
        report(0.20, None, "Đang canh giọng đọc khớp thời gian…")
        _fit_speeches(speeches, plan, voice, work)
        joined = _render_segments(video_path, info, plan, work, report)
        # sau khi gộp đoạn, mốc dừng hình có thể dời chút → tính lại thời điểm nói
        _place(speeches, plan)
        total = plan.total

        report(0.67, None, "Đang ghép giọng AI đúng giây + nhỏ tiếng video gốc…")
        voice_wav = work / "voice.wav"
        _voice_track(speeches, total, voice_wav)

        ass = None
        if show_text:
            ass = _write_ass(work, W, H, total, analysis, plan, speeches, memes, script, author, report)

        report(0.72, None, "Đang xuất video .mp4…")
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        _final(joined, voice_wav, ass, work, out_path, layout, total, report)
        report(1.0, None, "Xong!")
        return out_path
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _write_ass(work: Path, W: int, H: int, total: float, analysis: dict, plan: Plan, speeches: list[Speech],
           memes: list[tuple[float, float, str]], script: dict, author: str, report) -> Path:
    """Phụ đề lời gốc + lời AI + chữ meme + tiêu đề + nguồn (chỉ khi bật hiện chữ)."""
    report(0.70, None, "Đang tạo phụ đề và chữ meme…")
    subs = subtitles.cues_for_video(analysis, plan.out_time)
    voice_lines = []
    for i, s in enumerate(speeches):
        end = s.out_t + s.dur + 0.3
        if i + 1 < len(speeches):
            end = min(end, speeches[i + 1].out_t - 0.05)
        voice_lines.append((s.out_t, end, s.text))
    meme_lines = []
    for t, k, text in memes:
        a = plan.out_time(t)
        meme_lines.append((a, a + max(k, plan.freezes.get(round(t, 2), 0)), text))
    credit = f"Nguồn: @{author} trên Douyin" if author else "Nguồn: Douyin"
    ass = work / "subs.ass"
    ass.write_text(
        subtitles.to_ass(W, H, total, subs, voice_lines, meme_lines, script.get("tieu_de", ""), credit),
        encoding="utf-8",
    )
    return ass
