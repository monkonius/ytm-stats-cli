import sqlite3
import subprocess
from datetime import UTC, datetime

import pytest
import typer

from ytm_stats import analytics
from ytm_stats.cli import _resolve_window
from ytm_stats.schedule import LAUNCHD_LABEL, build_plist, notify_auth_expired
from ytm_stats.store import PlayStore


def entry(video_id: str, title: str, artists: list[str], album: str | None = "Album") -> dict:
    return {
        "videoId": video_id,
        "title": title,
        "artists": [{"name": name, "id": f"UC_{name}"} for name in artists],
        "album": {"name": album, "id": "MPRE_1"} if album else None,
        "duration": "3:30",
        "played": "Today",
    }


def test_store_round_trip_and_analytics_integration(tmp_path):
    db_path = tmp_path / "history.db"
    store = PlayStore(db_path)
    store.initialize()

    t1 = datetime(2026, 12, 20, 12, 0, tzinfo=UTC).isoformat()
    t2 = datetime(2026, 12, 27, 12, 0, tzinfo=UTC).isoformat()

    store.save_sync_result(
        [entry("a1", "Midnight City", ["M83"]), entry("b1", "Get Lucky", ["Daft Punk", "Pharrell Williams"])],
        ["vid:b1", "vid:a1"],
        t1,
    )
    store.save_sync_result([entry("a1", "Midnight City", ["M83"], album=None)], ["vid:a1", "vid:b1"], t2)

    all_entries = store.load_entries()
    assert len(all_entries) == 3
    assert analytics.top_songs(all_entries, 5) == [
        analytics.SongCount("Midnight City", "M83", 2),
        analytics.SongCount("Get Lucky", "Daft Punk, Pharrell Williams", 1),
    ]
    assert analytics.top_artists(all_entries, 5) == [
        analytics.ArtistCount("M83", 2),
        analytics.ArtistCount("Daft Punk", 1),
        analytics.ArtistCount("Pharrell Williams", 1),
    ]

    recent = analytics.recent_tracks(all_entries, 2)
    assert [t.title for t in recent] == ["Get Lucky", "Midnight City"]
    assert recent[0].album == "Album"
    assert recent[1].album == ""


def test_store_since_filter_and_stats(tmp_path):
    db_path = tmp_path / "history.db"
    store = PlayStore(db_path)
    store.initialize()

    t1 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC).isoformat()
    t2 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC).isoformat()
    store.save_sync_result([entry("a1", "Old Track", ["A"])], ["vid:a1"], t1)
    store.save_sync_result([entry("a1", "Old Track", ["A"]), entry("b1", "New Track", ["B"])], ["vid:b1", "vid:a1"], t2)

    filtered = store.load_entries(since=datetime(2026, 12, 20, 0, 0, tzinfo=UTC))
    assert [e["title"] for e in filtered] == ["New Track", "Old Track"]

    info = store.stats()
    assert info.total_plays == 3
    assert info.unique_tracks == 2
    assert info.total_duration_seconds == 630
    assert info.first_play_at == t1
    assert info.last_play_at == t2
    assert info.last_synced_at == t2
    assert info.last_error is None


def test_store_uses_wal_mode(tmp_path):
    db_path = tmp_path / "history.db"
    store = PlayStore(db_path)
    store.initialize()
    with store._connection() as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"


def test_store_before_filter_and_closed_range(tmp_path):
    db_path = tmp_path / "history.db"
    store = PlayStore(db_path)
    store.initialize()

    t1 = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    t3 = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)
    store.save_sync_result([entry("a1", "Boundary Start", ["A"])], ["vid:a1"], t1.isoformat())
    store.save_sync_result([entry("b1", "Inside", ["B"])], ["vid:b1", "vid:a1"], t2.isoformat())
    store.save_sync_result([entry("c1", "Boundary End", ["C"])], ["vid:c1", "vid:b1", "vid:a1"], t3.isoformat())

    bounded = store.load_entries(since=t1, before=t3)
    assert [e["title"] for e in bounded] == ["Inside", "Boundary Start"]


def test_resolve_window_rejects_invalid_combinations():
    with pytest.raises(typer.Exit) as exc:
        _resolve_window("7d", "2026-12-01", None)
    assert exc.value.exit_code == 1

    with pytest.raises(typer.Exit) as exc:
        _resolve_window("7d", None, "2026-12-31")
    assert exc.value.exit_code == 1

    with pytest.raises(typer.Exit) as exc:
        _resolve_window("all", "2026-12-31", "2026-12-01")
    assert exc.value.exit_code == 1

    with pytest.raises(typer.Exit) as exc:
        _resolve_window("all", None, "not-a-date")
    assert exc.value.exit_code == 1


def test_resolve_window_uses_local_midnights():
    since_utc, before_utc = _resolve_window("all", "2026-12-01", "2026-12-31")
    assert since_utc == datetime(2026, 12, 1).astimezone().astimezone(UTC)
    assert before_utc == datetime(2027, 1, 1).astimezone().astimezone(UTC)


def test_store_migrates_legacy_sync_state_and_tracks_auth_notification(tmp_path):
    db_path = tmp_path / "legacy.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE sync_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                snapshot_json TEXT NOT NULL,
                synced_at TEXT NOT NULL,
                last_error TEXT,
                last_error_at TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO sync_state (id, snapshot_json, synced_at, last_error, last_error_at) "
            "VALUES (1, '[]', '', NULL, NULL)"
        )
    conn.close()

    store = PlayStore(db_path)
    legacy_state = store.get_sync_state()
    assert legacy_state is not None
    assert legacy_state.auth_notified_at is None

    store.initialize()
    ts = datetime(2026, 12, 30, 7, 0, tzinfo=UTC).isoformat()
    store.mark_auth_notified(ts)
    notified = store.get_sync_state()
    assert notified is not None
    assert notified.auth_notified_at == ts

    store.save_sync_result([], ["vid:a1"], ts)
    cleared = store.get_sync_state()
    assert cleared is not None
    assert cleared.auth_notified_at is None


def test_notify_auth_expired_invokes_osascript_on_macos(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr("ytm_stats.schedule.sys.platform", "darwin")
    monkeypatch.setattr("ytm_stats.schedule.subprocess.run", fake_run)
    assert notify_auth_expired("Session expired") is True
    assert len(calls) == 1
    assert calls[0][0] == "osascript"
    assert calls[0][-2:] == ["Session expired", "ytm-stats"]

    monkeypatch.setattr("ytm_stats.schedule.sys.platform", "linux")
    assert notify_auth_expired("Session expired") is False
    assert len(calls) == 1


def test_build_plist_structure(tmp_path):
    auth = tmp_path / "browser.json"
    db = tmp_path / "history.db"
    log = tmp_path / "sync.log"
    plist = build_plist(auth, db, interval_minutes=15, log_path=log)

    assert plist["Label"] == LAUNCHD_LABEL
    assert plist["StartInterval"] == 900
    assert plist["RunAtLoad"] is True
    assert plist["ProgramArguments"][1:] == [
        "-m",
        "ytm_stats",
        "--auth",
        str(auth.resolve()),
        "--db",
        str(db.resolve()),
        "sync",
        "--quiet",
    ]
    assert plist["StandardOutPath"] == str(log.resolve())
    assert plist["StandardErrorPath"] == str(log.resolve())
