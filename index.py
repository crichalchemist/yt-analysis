"""Store one channel's scan, measurements and labels in a SQLite file."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from statistics import median

from acquire import Channel
from choose import Listed, Plan
from watch import Watched

TABLES = """
CREATE TABLE IF NOT EXISTS channel (
    only_row INTEGER PRIMARY KEY CHECK (only_row = 1),
    id TEXT, handle TEXT, name TEXT, plan TEXT
);
CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY, title TEXT, position INTEGER, listed_views INTEGER, age_days INTEGER, duration REAL,
    group_name TEXT, state TEXT, detail TEXT,
    upload_date TEXT, views INTEGER, likes INTEGER, comments INTEGER,
    frames_source TEXT, shots_per_minute REAL, first_minute_changes INTEGER, words_per_minute REAL
);
CREATE TABLE IF NOT EXISTS labels (
    video_id TEXT, input_hash TEXT, model TEXT, answers TEXT, made_at TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (video_id, input_hash)
);
"""


def open_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(TABLES)
    return conn


def save_scan(conn: sqlite3.Connection, channel: Channel, plan: Plan) -> None:
    """Save the listing and plan. Labels and measurements from earlier runs stay."""
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO channel VALUES (1, ?, ?, ?, ?)",
            (channel.id, channel.handle, channel.name, json.dumps(plan._asdict())),
        )
        conn.execute("UPDATE videos SET position = NULL")
        conn.executemany(
            "INSERT INTO videos (id, title, position, listed_views, age_days, duration) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET title = excluded.title, position = excluded.position, "
            "listed_views = excluded.listed_views, age_days = excluded.age_days, duration = excluded.duration",
            channel.videos,
        )


def load_scan(conn: sqlite3.Connection) -> tuple[Channel, Plan] | None:
    row = conn.execute("SELECT id, handle, name, plan FROM channel").fetchone()
    if row is None:
        return None
    videos = conn.execute(
        "SELECT id, title, position, listed_views, age_days, duration FROM videos "
        "WHERE position IS NOT NULL ORDER BY position"
    )
    return Channel(*row[:3], [Listed(*video) for video in videos]), Plan(**json.loads(row[3]))


def set_state(conn: sqlite3.Connection, video_id: str, state: str, detail: str = "") -> None:
    """State is fetched, no_captions, too_new, unavailable, failed or labeled."""
    with conn:
        conn.execute("UPDATE videos SET state = ?, detail = ? WHERE id = ?", (state, detail, video_id))


def set_groups(conn: sqlite3.Connection, groups: dict[str, str]) -> None:
    """Replace every video's group. Groups are strong, weak or recent."""
    with conn:
        conn.execute("UPDATE videos SET group_name = NULL")
        conn.executemany("UPDATE videos SET group_name = ? WHERE id = ?", [(g, video) for video, g in groups.items()])


def save_measurements(
    conn: sqlite3.Connection, video_id: str, info: dict, watched: Watched, words_per_minute: float | None,
) -> None:
    with conn:
        conn.execute(
            "UPDATE videos SET upload_date = ?, views = ?, likes = ?, comments = ?, frames_source = ?, "
            "shots_per_minute = ?, first_minute_changes = ?, words_per_minute = ? WHERE id = ?",
            (info.get("upload_date"), info.get("view_count"), info.get("like_count"), info.get("comment_count"),
             watched.source, watched.shots_per_minute, watched.first_minute_changes, words_per_minute, video_id),
        )


def save_label(conn: sqlite3.Connection, video_id: str, input_hash: str, model: str, answers: dict) -> None:
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO labels (video_id, input_hash, model, answers) VALUES (?, ?, ?, ?)",
            (video_id, input_hash, model, json.dumps(answers)),
        )


def has_label(conn: sqlite3.Connection, video_id: str, input_hash: str) -> bool:
    found = conn.execute("SELECT 1 FROM labels WHERE video_id = ? AND input_hash = ?", (video_id, input_hash))
    return found.fetchone() is not None


def ids_in_state(conn: sqlite3.Connection, state: str) -> set[str]:
    return {row[0] for row in conn.execute("SELECT id FROM videos WHERE state = ?", (state,))}


def ids_with_cut_counts(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT id FROM videos WHERE shots_per_minute IS NOT NULL")}


def summary(conn: sqlite3.Connection) -> dict:
    def middle(column: str, where: str) -> float | None:
        rows = conn.execute(f"SELECT {column} FROM videos WHERE {column} IS NOT NULL AND {where}").fetchall()
        return median(row[0] for row in rows) if rows else None

    def counts(column: str, where: str) -> dict:
        return dict(conn.execute(
            f"SELECT {column}, COUNT(*) FROM videos WHERE {column} IS NOT NULL AND {where} GROUP BY {column}"
        ).fetchall())

    labeled = "state = 'labeled'"
    return {
        "states": counts("state", "1"),
        "groups": counts("group_name", labeled),
        "views": middle("listed_views", "position IS NOT NULL"),
        "shots_per_minute": middle("shots_per_minute", labeled),
        "words_per_minute": middle("words_per_minute", labeled),
        "preview_only": counts("frames_source", labeled).get("preview", 0),
        "failures": conn.execute("SELECT title, detail FROM videos WHERE state IN ('failed', 'unavailable') ORDER BY position").fetchall(),
    }
