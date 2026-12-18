"""Thanh tiến trình có phần trăm + danh sách từng bước (✅ xong / ⏳ đang làm / ⬜ chưa làm).

Việc nặng chạy ở luồng phụ và chỉ báo tiến độ qua hàm report(a, b, chữ, est):
  - a == b : tiến độ chính xác (ví dụ đã tải 45% dung lượng)
  - a <  b : không đo được, thanh tự chạy từ a tới gần b trong khoảng est giây
Luồng chính đọc tiến độ và vẽ lại giao diện mỗi 0,3 giây.
"""
from __future__ import annotations

import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import streamlit as st

Report = Callable[..., None]


_last = {"key": None}


def console_report(a: float, b: float | None = None, detail: str = "", est: float | None = None) -> None:
    """Dùng cho script dòng lệnh: in ra [45%] Đang tải… (chỉ in khi đổi bước hoặc mỗi 10%)."""
    key = (int(a * 10), " ".join(detail.split()[:3]))
    if key != _last["key"]:
        _last["key"] = key
        print(f"[{int(a * 100):3d}%] {detail}", flush=True)


class Tracker:
    def __init__(self, title: str, steps: list[str], container=None):
        c = container or st
        self.title = title
        self.steps = steps
        self.state = ["todo"] * len(steps)
        self.status = c.status(title, expanded=True)
        with self.status:
            self.bar = st.progress(0, text="0%")
            self.box = st.empty()
        self.pct = 0.0
        self.phases: list[tuple[int, float]] | None = None
        self.detail = ""
        self.t0 = time.time()
        self._lock = threading.Lock()
        self._render()

    # ---------------------------------------------------------------- vẽ
    def _render(self) -> None:
        icons = {"todo": "⬜", "run": "⏳", "done": "✅", "skip": "⏭️", "fail": "❌"}
        lines = []
        for name, s in zip(self.steps, self.state):
            lines.append(f"{icons[s]} **{name}**" if s == "run" else f"{icons[s]} {name}")
        self.box.markdown("  \n".join(lines))
        pct = int(min(max(self.pct, 0), 100))
        running = next((n for n, s in zip(self.steps, self.state) if s == "run"), "")
        sec = int(time.time() - self.t0)
        text = f"{pct}% · {self.detail or running} · {sec}s" if running or self.detail else f"{pct}%"
        self.bar.progress(pct, text=text)
        self.status.update(label=f"{self.title} — {pct}%")

    # ---------------------------------------------------------------- bước
    def run(self, i: int, lo: float, hi: float, fn: Callable, *args,
            phases: list[tuple[int, float]] | None = None, **kwargs):
        """Chạy fn(*args, report=..., **kwargs) ở luồng phụ, cập nhật bước i trong khoảng lo–hi (%).

        phases=[(bước, tiến độ bắt đầu 0–1), ...]: một hàm gồm nhiều bước con; bước nào
        đang chạy sẽ được đánh dấu ⏳ theo tiến độ hàm báo về.
        """
        self.phases = phases
        self.state[i] = "run"
        self.detail = ""
        self.pct = lo
        shared = {"a": 0.0, "b": 0.0, "detail": "", "est": None, "t": time.time()}

        def report(a: float, b: float | None = None, detail: str = "", est: float | None = None) -> None:
            with self._lock:
                shared.update(a=a, b=a if b is None else b, detail=detail, est=est, t=time.time())

        with ThreadPoolExecutor(max_workers=1) as ex:
            fut = ex.submit(fn, *args, report=report, **kwargs)
            while not fut.done():
                self._tick(lo, hi, shared)
                time.sleep(0.3)
            try:
                result = fut.result()
            except BaseException:
                self.state[i] = "fail"
                self._render()
                raise
        for j, _ in phases or []:
            self.state[j] = "done"
        self.phases = None
        self.state[i] = "done"
        self.pct = hi
        self.detail = ""
        self._render()
        return result

    def _tick(self, lo: float, hi: float, shared: dict) -> None:
        with self._lock:
            a, b, detail, est, t = shared["a"], shared["b"], shared["detail"], shared["est"], shared["t"]
        frac = a
        if b > a:
            # không đo được: chạy dần về phía b, chậm lại khi gần tới (không bao giờ chạm b)
            k = (time.time() - t) / max(est or 10, 1)
            frac = a + (b - a) * 0.95 * (1 - math.exp(-2 * k))
        self.pct = max(self.pct, lo + (hi - lo) * min(frac, 1))
        self.detail = detail
        if self.phases:
            started = [(j, st0) for j, st0 in self.phases if frac >= st0] or [self.phases[0]]
            cur, cur_start = max(started, key=lambda x: x[1])
            for j, st0 in self.phases:
                self.state[j] = "run" if j == cur else "done" if st0 < cur_start else "todo"
        self._render()

    def mark(self, i: int, state: str, pct: float | None = None) -> None:
        self.state[i] = state
        if pct is not None:
            self.pct = pct
        self._render()

    def done(self, label: str = "Xong!") -> None:
        self.state = ["done" if s in ("run", "todo") else s for s in self.state]
        self.pct = 100
        self.detail = ""
        self._render()
        self.status.update(label=f"{label} — 100% · {int(time.time() - self.t0)}s", state="complete", expanded=False)

    def fail(self, label: str = "Có lỗi") -> None:
        self.state = ["fail" if s == "run" else s for s in self.state]
        self._render()
        self.status.update(label=label, state="error", expanded=True)
