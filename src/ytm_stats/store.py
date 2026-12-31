from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
import fcntl
import json
from pathlib import Path
import sqlite3
from typing import Any

from ytm_stats.analytics import Entry, artist_names, parse_duration_seconds, title_of

DEFAULT_DB_PATH = Path.home() / ".local" / "share" / "ytm-stats" / "history.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS plays (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT,
    title TEXT NOT NULL,
    artists_json TEXT NOT NULL,
    album TEXT,
    duration TEXT,
    played_at TEXT NOT NULL,
    source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_plays_played_at ON plays (played_at);
CREATE INDEX IF NOT EXISTS idx_plays_video_id ON plays (video_id);
CREATE TABLE IF NOT EXISTS sync_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    snapshot_json TEXT NOT NULL,
    synced_at TEXT NOT NULL,
    last_error TEXT,
    last_error_at TEXT,
    auth_notified_at TEXT
);
"""


@dataclass(frozen=True)
class SyncState:
    snapshot: list[str]
    synced_at: str
    last_error: str | None
    last_error_at: str | None
    auth_notified_at: str | None = None


@dataclass(frozen=True)
class StoreStats:
    db_path: Path
    total_plays: int
    unique_tracks: int
    first_play_at: str | None
    last_play_at: str | None
    last_synced_at: str | None
    last_error: str | None
    last_error_at: str | None
    total_duration_seconds: int = 0


@contextmanager
def sync_lock(db_path: Path) -> Iterator[None]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = db_path.with_suffix(".lock")
    with lock_path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _to_utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def format_local_timestamp(iso_ts: str) -> str:
    return _to_utc(datetime.fromisoformat(iso_ts)).astimezone().strftime("%Y-%m-%d %H:%M")


class PlayStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def initialize(self) -> None:
        with self._connection() as conn:
            conn.executescript(_SCHEMA)
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(sync_state)").fetchall()}
            if "auth_notified_at" not in cols:
                conn.execute("ALTER TABLE sync_state ADD COLUMN auth_notified_at TEXT")

    def get_sync_state(self) -> SyncState | None:
        if not self.db_path.exists():
            return None
        with self._connection() as conn:
            row = conn.execute("SELECT * FROM sync_state WHERE id = 1").fetchone()
        if row is None:
            return None
        return SyncState(
            snapshot=json.loads(row["snapshot_json"]),
            synced_at=row["synced_at"],
            last_error=row["last_error"],
            last_error_at=row["last_error_at"],
            auth_notified_at=row["auth_notified_at"] if "auth_notified_at" in row.keys() else None,
        )

    def save_sync_result(
        self,
        new_plays: list[Entry],
        snapshot: list[str],
        synced_at: str,
        source: str = "sync",
    ) -> int:
        rows = [
            (
                entry.get("videoId") or None,
                title_of(entry),
                json.dumps(artist_names(entry)),
                (entry.get("album") or {}).get("name"),
                entry.get("duration"),
                synced_at,
                source,
            )
            for entry in new_plays
        ]
        with self._connection() as conn:
            if rows:
                conn.executemany(
                    """
                    INSERT INTO plays (video_id, title, artists_json, album, duration, played_at, source)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows,
                )
            conn.execute(
                """
                INSERT INTO sync_state (id, snapshot_json, synced_at, last_error, last_error_at, auth_notified_at)
                VALUES (1, ?, ?, NULL, NULL, NULL)
                ON CONFLICT(id) DO UPDATE SET
                    snapshot_json = excluded.snapshot_json,
                    synced_at = excluded.synced_at,
                    last_error = NULL,
                    last_error_at = NULL,
                    auth_notified_at = NULL
                """,
                (json.dumps(snapshot), synced_at),
            )
        return len(rows)

    def mark_auth_notified(self, notified_at: str) -> None:
        with self._connection() as conn:
            conn.execute("UPDATE sync_state SET auth_notified_at = ? WHERE id = 1", (notified_at,))

    def record_sync_error(self, error: str, error_at: str) -> None:
        with self._connection() as conn:
            updated = conn.execute(
                "UPDATE sync_state SET last_error = ?, last_error_at = ? WHERE id = 1",
                (error, error_at),
            ).rowcount
            if not updated:
                conn.execute(
                    """
                    INSERT INTO sync_state (id, snapshot_json, synced_at, last_error, last_error_at)
                    VALUES (1, '[]', '', ?, ?)
                    """,
                    (error, error_at),
                )

    def load_entries(
        self,
        since: datetime | None = None,
        before: datetime | None = None,
    ) -> list[dict[str, Any]]:
        if not self.db_path.exists():
            return []
        clauses: list[str] = []
        params: list[str] = []
        if since is not None:
            clauses.append("played_at >= ?")
            params.append(_to_utc(since).isoformat())
        if before is not None:
            clauses.append("played_at < ?")
            params.append(_to_utc(before).isoformat())
        query = "SELECT video_id, title, artists_json, album, duration, played_at FROM plays"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY played_at DESC, id DESC"
        with self._connection() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            {
                "videoId": row["video_id"],
                "title": row["title"],
                "artists": [{"name": name} for name in json.loads(row["artists_json"])],
                "album": {"name": row["album"]} if row["album"] else None,
                "duration": row["duration"],
                "played": format_local_timestamp(row["played_at"]),
            }
            for row in rows
        ]

    def stats(self) -> StoreStats:
        if not self.db_path.exists():
            return StoreStats(self.db_path, 0, 0, None, None, None, None, None)
        with self._connection() as conn:
            agg = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_plays,
                    COUNT(DISTINCT COALESCE(video_id, title || char(0) || artists_json)) AS unique_tracks,
                    MIN(played_at) AS first_play_at,
                    MAX(played_at) AS last_play_at
                FROM plays
                """
            ).fetchone()
            durations = conn.execute("SELECT duration FROM plays WHERE duration IS NOT NULL").fetchall()
            state = conn.execute(
                "SELECT synced_at, last_error, last_error_at FROM sync_state WHERE id = 1"
            ).fetchone()
        return StoreStats(
            db_path=self.db_path,
            total_plays=agg["total_plays"],
            unique_tracks=agg["unique_tracks"],
            first_play_at=agg["first_play_at"],
            last_play_at=agg["last_play_at"],
            last_synced_at=(state["synced_at"] or None) if state else None,
            last_error=state["last_error"] if state else None,
            last_error_at=state["last_error_at"] if state else None,
            total_duration_seconds=sum(parse_duration_seconds(row["duration"]) for row in durations),
        )
