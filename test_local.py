"""Thử nhanh không cần giao diện.

    python test_local.py video.mp4                       # phân tích + phụ đề + reaction
    python test_local.py video.mp4 --style "Người già khó tính"
    python test_local.py https://v.douyin.com/xxxx       # tải từ Douyin rồi xử lý
    python test_local.py video.mp4 --video               # tạo luôn video reaction (giai đoạn 5)
    python test_local.py video.mp4 --res HIGH --fps 2    # chữ nhỏ / cắt cảnh nhanh

Cần GEMINI_API_KEY trong .streamlit/secrets.toml hoặc biến môi trường.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import ai
import analyzer
import cache
import config
import downloader
import reactor
import subtitles
from progress import console_report
from prompts import STYLES


def main() -> int:
    p = argparse.ArgumentParser(description="Thử AI reaction video Douyin trên máy")
    p.add_argument("source", help="file .mp4 hoặc link Douyin")
    p.add_argument("--style", default=next(iter(STYLES)), choices=list(STYLES))
    p.add_argument("--fps", type=float, default=None)
    p.add_argument("--res", default=None, choices=["LOW", "MEDIUM", "HIGH"])
    p.add_argument("--no-cache", action="store_true", help="bỏ qua cache, gọi AI lại")
    p.add_argument("--video", action="store_true", help="tạo video reaction .mp4")
    p.add_argument("--layout", default="9:16", choices=["9:16", "16:9"])
    a = p.parse_args()

    src = a.source
    try:
        if Path(src).exists():
            vf = downloader.from_upload(Path(src).read_bytes(), Path(src).name)
            out_base = Path(src).with_suffix("")
        else:
            print("Đang tải video từ Douyin…")
            vf = downloader.download(src, report=console_report)
            out_base = config.OUTPUT_DIR / vf.video_id
    except downloader.DownloadError as e:
        print(f"LỖI: {e}")
        return 1
    cache.save_video(vf.video_id, vf.source_url, vf.author, vf.title, vf.duration)
    print(f"Video: {vf.video_id} · {vf.duration:.1f}s · tác giả: {vf.author or '?'}")

    try:
        analysis = None if a.no_cache else cache.get_analysis(vf.video_id)
        if analysis:
            print("(lấy bản phân tích từ cache)")
        else:
            print("AI đang xem video…")
            analysis = analyzer.analyze(vf.path, vf.video_id, fps=a.fps, media_res=a.res, duration=vf.duration,
                                        report=console_report)
            cache.save_analysis(vf.video_id, analysis)

        print("\n=== PHÂN TÍCH ===")
        print(json.dumps(analysis, ensure_ascii=False, indent=2))

        Path(f"{out_base}.vi.vtt").write_text(subtitles.to_vtt(analysis), encoding="utf-8")
        Path(f"{out_base}.vi.srt").write_text(subtitles.to_srt(analysis), encoding="utf-8")
        print(f"\nPhụ đề: {out_base}.vi.vtt / .srt")

        print(f"\n=== REACTION ({a.style}) ===")
        cached = None if a.no_cache else cache.get_reaction(vf.video_id, a.style)
        if cached:
            print(cached)
        else:
            for chunk in reactor.react_stream(analysis, a.style, vf.video_id):
                print(chunk, end="", flush=True)
            print()

        if a.video:
            import editor
            import script_writer

            print("\n=== KỊCH BẢN EDIT ===")
            reaction = cache.get_reaction(vf.video_id, a.style)
            script = None if a.no_cache else cache.get_script(vf.video_id, a.style)
            if not script_writer.is_fresh(script, reaction):
                script = script_writer.write_script(analysis, a.style, vf.duration, a.layout, vf.video_id, reaction)
            script["layout"] = a.layout
            print(json.dumps(script, ensure_ascii=False, indent=2))
            out = config.OUTPUT_DIR / f"{vf.video_id}_{a.layout.replace(':', 'x')}.mp4"
            editor.render(vf.path, script, analysis, str(out), author=vf.author, report=console_report)
            print(f"\nVideo reaction: {out}")

        print("\n=== TOKEN ===")
        for row in cache.usage_report():
            if row["video_id"] == vf.video_id:
                print(row)
    except (ai.QuotaError, ai.AIError, downloader.DownloadError) as e:
        print(f"\nLỖI: {e}")
        return 1
    finally:
        downloader.cleanup(vf.path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
