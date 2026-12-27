from datetime import UTC, datetime

import pytest
import typer

from ytm_stats import analytics
from ytm_stats.cli import _resolve_since
from ytm_stats.schedule import LAUNCHD_LABEL, build_plist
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


def test_resolve_since_rejects_conflicting_period_and_since():
    with pytest.raises(typer.Exit) as exc:
        _resolve_since("7d", "2026-12-01")
    assert exc.value.exit_code == 1


def test_resolve_since_uses_local_midnight():
    resolved = _resolve_since("all", "2026-12-01")
    assert resolved is not None
    expected = datetime(2026, 12, 1, tzinfo=datetime.now().astimezone().tzinfo).astimezone(UTC)
    assert resolved == expected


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
