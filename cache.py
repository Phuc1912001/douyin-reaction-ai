"""SQLite: link đã xử lý thì trả kết quả ngay, không gọi AI lại.

Lưu ý: trên Streamlit Community Cloud file cache.db mất khi app ngủ/khởi động lại.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    video_id   TEXT PRIMARY KEY,
    source_url TEXT,
    author     TEXT,
    title      TEXT,
    duration   REAL,
    created    REAL
);
CREATE TABLE IF NOT EXISTS analyses (
    video_id TEXT PRIMARY KEY,
    data     TEXT NOT NULL,
    created  REAL
);
CREATE TABLE IF NOT EXISTS reactions (
    video_id TEXT,
    style    TEXT,
    text     TEXT NOT NULL,
    created  REAL,
    PRIMARY KEY (video_id, style)
);
CREATE TABLE IF NOT EXISTS scripts (
    video_id TEXT,
    style    TEXT,
    data     TEXT NOT NULL,
    created  REAL,
    PRIMARY KEY (video_id, style)
);
CREATE TABLE IF NOT EXISTS usage (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            REAL,
    video_id      TEXT,
    step          TEXT,
    model         TEXT,
    prompt_tokens INTEGER,
    output_tokens INTEGER,
    thought_tokens INTEGER,
    total_tokens  INTEGER
);
CREATE TABLE IF NOT EXISTS limits (
    user_key TEXT,
    day      TEXT,
    count    INTEGER,
    PRIMARY KEY (user_key, day)
);
"""


@contextmanager
def _db():
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init() -> None:
    with _db() as c:
        c.executescript(SCHEMA)


# ------------------------------------------------------------ video meta
def save_video(video_id: str, source_url: str = "", author: str = "", title: str = "", duration: float = 0) -> None:
    with _db() as c:
        c.execute(
            """INSERT INTO videos VALUES (?,?,?,?,?,?)
               ON CONFLICT(video_id) DO UPDATE SET
                 source_url=COALESCE(NULLIF(excluded.source_url,''), source_url),
                 author=COALESCE(NULLIF(excluded.author,''), author),
                 title=COALESCE(NULLIF(excluded.title,''), title),
                 duration=COALESCE(NULLIF(excluded.duration,0), duration)""",
            (video_id, source_url, author, title, duration, time.time()),
        )


def get_video(video_id: str) -> dict | None:
    with _db() as c:
        row = c.execute("SELECT * FROM videos WHERE video_id=?", (video_id,)).fetchone()
    return dict(row) if row else None


def recent_videos(limit: int = 5) -> list[dict]:
    """Video đã phân tích gần đây, làm 'video mẫu' cho trang chủ."""
    with _db() as c:
        rows = c.execute(
            """SELECT v.* FROM videos v JOIN analyses a USING(video_id)
               ORDER BY a.created DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------ analysis
def get_analysis(video_id: str) -> dict | None:
    with _db() as c:
        row = c.execute("SELECT data FROM analyses WHERE video_id=?", (video_id,)).fetchone()
    return json.loads(row["data"]) if row else None


def save_analysis(video_id: str, data: dict) -> None:
    with _db() as c:
        c.execute(
            "INSERT OR REPLACE INTO analyses VALUES (?,?,?)",
            (video_id, json.dumps(data, ensure_ascii=False), time.time()),
        )


def clear_derived(video_id: str) -> None:
    """Xóa reaction/kịch bản cũ khi bản phân tích được làm lại."""
    with _db() as c:
        c.execute("DELETE FROM reactions WHERE video_id=?", (video_id,))
        c.execute("DELETE FROM scripts WHERE video_id=?", (video_id,))


# ------------------------------------------------------------ reaction
def get_reaction(video_id: str, style: str) -> str | None:
    with _db() as c:
        row = c.execute(
            "SELECT text FROM reactions WHERE video_id=? AND style=?", (video_id, style)
        ).fetchone()
    return row["text"] if row else None


def save_reaction(video_id: str, style: str, text: str) -> None:
    with _db() as c:
        c.execute(
            "INSERT OR REPLACE INTO reactions VALUES (?,?,?,?)", (video_id, style, text, time.time())
        )


# ------------------------------------------------------------ edit script
def get_script(video_id: str, style: str) -> dict | None:
    with _db() as c:
        row = c.execute(
            "SELECT data FROM scripts WHERE video_id=? AND style=?", (video_id, style)
        ).fetchone()
    return json.loads(row["data"]) if row else None


def save_script(video_id: str, style: str, data: dict) -> None:
    with _db() as c:
        c.execute(
            "INSERT OR REPLACE INTO scripts VALUES (?,?,?,?)",
            (video_id, style, json.dumps(data, ensure_ascii=False), time.time()),
        )


# ------------------------------------------------------------ token usage
def log_usage(video_id: str, step: str, model: str, usage) -> None:
    if usage is None:
        return
    g = lambda name: getattr(usage, name, None) or 0  # noqa: E731
    with _db() as c:
        c.execute(
            """INSERT INTO usage (ts, video_id, step, model, prompt_tokens, output_tokens,
                                  thought_tokens, total_tokens) VALUES (?,?,?,?,?,?,?,?)""",
            (
                time.time(), video_id, step, model,
                g("prompt_token_count"), g("candidates_token_count"),
                g("thoughts_token_count"), g("total_token_count"),
            ),
        )


def usage_report(limit: int = 50) -> list[dict]:
    with _db() as c:
        rows = c.execute(
            """SELECT video_id, step, model, SUM(prompt_tokens) AS vao, SUM(output_tokens) AS ra,
                      SUM(thought_tokens) AS thinking, SUM(total_tokens) AS tong, COUNT(*) AS so_lan
               FROM usage GROUP BY video_id, step, model ORDER BY tong DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------ limits
def get_count(user_key: str, day: str) -> int:
    with _db() as c:
        row = c.execute(
            "SELECT count FROM limits WHERE user_key=? AND day=?", (user_key, day)
        ).fetchone()
    return row["count"] if row else 0


def incr_count(user_key: str, day: str) -> int:
    with _db() as c:
        c.execute(
            """INSERT INTO limits VALUES (?,?,1)
               ON CONFLICT(user_key, day) DO UPDATE SET count=count+1""",
            (user_key, day),
        )
        row = c.execute(
            "SELECT count FROM limits WHERE user_key=? AND day=?", (user_key, day)
        ).fetchone()
    return row["count"]


init()
