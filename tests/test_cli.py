from datetime import UTC, datetime, timedelta

from typer.testing import CliRunner

from ytm_stats import cli
from ytm_stats.client import AuthError, ClientError
from ytm_stats.store import PlayStore
from ytm_stats.sync import SyncSummary

runner = CliRunner()


def _seed_store(db_path, synced_at: str) -> PlayStore:
    store = PlayStore(db_path)
    store.initialize()
    store.save_sync_result(
        [
            {
                "videoId": "v1",
                "title": "Saved Track",
                "artists": [{"name": "Saved Artist"}],
                "album": {"name": "Album"},
                "duration": "3:00",
            }
        ],
        ["vid:v1"],
        synced_at,
    )
    return store


def test_fresh_db_skips_auto_sync(tmp_path, monkeypatch):
    db_path = tmp_path / "history.db"
    fresh_ts = (datetime.now(UTC) - timedelta(seconds=10)).isoformat()
    _seed_store(db_path, fresh_ts)

    calls = []
    monkeypatch.setattr(cli, "sync_once", lambda auth, db: calls.append((auth, db)))

    result = runner.invoke(cli.app, ["--db", str(db_path), "top-songs"])
    assert result.exit_code == 0
    assert "Saved Track" in result.output
    assert calls == []


def test_stale_db_triggers_auto_sync(tmp_path, monkeypatch):
    db_path = tmp_path / "history.db"
    stale_ts = (datetime.now(UTC) - timedelta(seconds=120)).isoformat()
    _seed_store(db_path, stale_ts)

    calls = []

    def fake_sync(auth, db):
        calls.append((auth, db))
        return SyncSummary(0, False, False, 1, datetime.now(UTC).isoformat())

    monkeypatch.setattr(cli, "sync_once", fake_sync)

    result = runner.invoke(cli.app, ["--db", str(db_path), "top-songs"])
    assert result.exit_code == 0
    assert "Saved Track" in result.output
    assert len(calls) == 1


def test_no_sync_skips_auto_sync_on_stale_db(tmp_path, monkeypatch):
    db_path = tmp_path / "history.db"
    stale_ts = (datetime.now(UTC) - timedelta(seconds=120)).isoformat()
    _seed_store(db_path, stale_ts)

    calls = []
    monkeypatch.setattr(cli, "sync_once", lambda auth, db: calls.append((auth, db)))

    result = runner.invoke(cli.app, ["--db", str(db_path), "top-songs", "--no-sync"])
    assert result.exit_code == 0
    assert "Saved Track" in result.output
    assert calls == []


def test_stale_db_offline_warns_and_shows_saved_stats(tmp_path, monkeypatch):
    db_path = tmp_path / "history.db"
    stale_ts = (datetime.now(UTC) - timedelta(seconds=120)).isoformat()
    store = _seed_store(db_path, stale_ts)

    def offline(auth, db):
        store.record_sync_error("Network down", datetime.now(UTC).isoformat())
        raise ClientError("Network down")

    monkeypatch.setattr(cli, "sync_once", offline)

    result = runner.invoke(cli.app, ["--db", str(db_path), "top-songs"])
    assert result.exit_code == 0
    assert "Saved Track" in result.output
    assert "Network down" in result.output


def test_uninitialized_db_auth_error_exits_nonzero(tmp_path, monkeypatch):
    db_path = tmp_path / "history.db"

    def expired(auth, db):
        raise AuthError("Headers expired")

    monkeypatch.setattr(cli, "sync_once", expired)

    result = runner.invoke(cli.app, ["--db", str(db_path), "top-songs"])
    assert result.exit_code == 1
    assert "Headers expired" in result.output


def test_no_sync_cannot_combine_with_live(tmp_path):
    db_path = tmp_path / "history.db"
    result = runner.invoke(cli.app, ["--db", str(db_path), "top-songs", "--no-sync", "--live"])
    assert result.exit_code == 1
    assert "--no-sync cannot be combined with --live." in result.output


def test_status_is_read_only_on_stale_db(tmp_path, monkeypatch):
    db_path = tmp_path / "history.db"
    stale_ts = (datetime.now(UTC) - timedelta(seconds=120)).isoformat()
    _seed_store(db_path, stale_ts)

    calls = []
    monkeypatch.setattr(cli, "sync_once", lambda auth, db: calls.append((auth, db)))

    result = runner.invoke(cli.app, ["--db", str(db_path), "status"])
    assert result.exit_code == 0
    assert calls == []


def test_sync_quiet_notifies_once_per_auth_expiry_and_resets(tmp_path, monkeypatch):
    db_path = tmp_path / "history.db"
    store = _seed_store(db_path, datetime.now(UTC).isoformat())
    notifications = []
    monkeypatch.setattr(cli.schedule, "notify_auth_expired", lambda msg: notifications.append(msg) or True)

    def expired(auth, db):
        store.record_sync_error("Headers expired", datetime.now(UTC).isoformat())
        raise AuthError("Headers expired")

    monkeypatch.setattr(cli, "sync_once", expired)

    first = runner.invoke(cli.app, ["--db", str(db_path), "sync", "--quiet"])
    assert first.exit_code == 1
    assert "Headers expired" in first.output
    assert len(notifications) == 1

    second = runner.invoke(cli.app, ["--db", str(db_path), "sync", "--quiet"])
    assert second.exit_code == 1
    assert second.output == ""
    assert len(notifications) == 1

    def healthy(auth, db):
        store.save_sync_result([], ["vid:v1"], datetime.now(UTC).isoformat())
        return SyncSummary(0, False, False, 1, datetime.now(UTC).isoformat())

    monkeypatch.setattr(cli, "sync_once", healthy)
    recovered = runner.invoke(cli.app, ["--db", str(db_path), "sync", "--quiet"])
    assert recovered.exit_code == 0

    monkeypatch.setattr(cli, "sync_once", expired)
    third = runner.invoke(cli.app, ["--db", str(db_path), "sync", "--quiet"])
    assert third.exit_code == 1
    assert "Headers expired" in third.output
    assert len(notifications) == 2


def test_sync_interactive_auth_error_does_not_notify(tmp_path, monkeypatch):
    db_path = tmp_path / "history.db"
    _seed_store(db_path, datetime.now(UTC).isoformat())
    notifications = []
    monkeypatch.setattr(cli.schedule, "notify_auth_expired", lambda msg: notifications.append(msg) or True)

    def expired(auth, db):
        raise AuthError("Headers expired")

    monkeypatch.setattr(cli, "sync_once", expired)

    result = runner.invoke(cli.app, ["--db", str(db_path), "sync"])
    assert result.exit_code == 1
    assert "Headers expired" in result.output
    assert notifications == []


def test_sync_quiet_client_error_does_not_notify(tmp_path, monkeypatch):
    db_path = tmp_path / "history.db"
    _seed_store(db_path, datetime.now(UTC).isoformat())
    notifications = []
    monkeypatch.setattr(cli.schedule, "notify_auth_expired", lambda msg: notifications.append(msg) or True)

    def offline(auth, db):
        raise ClientError("Network down")

    monkeypatch.setattr(cli, "sync_once", offline)

    result = runner.invoke(cli.app, ["--db", str(db_path), "sync", "--quiet"])
    assert result.exit_code == 1
    assert notifications == []


def test_top_albums_renders_albums_table(tmp_path):
    db_path = tmp_path / "history.db"
    _seed_store(db_path, datetime.now(UTC).isoformat())

    result = runner.invoke(cli.app, ["--db", str(db_path), "top-albums", "--no-sync"])
    assert result.exit_code == 0
    assert "Top albums" in result.output
    assert "Album" in result.output
    assert "Saved Artist" in result.output


def test_top_albums_empty_metadata_exits_cleanly(tmp_path):
    db_path = tmp_path / "history.db"
    store = PlayStore(db_path)
    store.initialize()
    store.save_sync_result(
        [
            {
                "videoId": "v1",
                "title": "Single",
                "artists": [{"name": "Solo"}],
                "album": None,
                "duration": "2:00",
            }
        ],
        ["vid:v1"],
        datetime.now(UTC).isoformat(),
    )

    result = runner.invoke(cli.app, ["--db", str(db_path), "top-albums", "--no-sync"])
    assert result.exit_code == 0
    assert "No album metadata found for the selected plays." in result.output


def test_summary_shows_totals_and_top_albums(tmp_path):
    db_path = tmp_path / "history.db"
    _seed_store(db_path, datetime.now(UTC).isoformat())

    result = runner.invoke(cli.app, ["--db", str(db_path), "summary", "--no-sync"])
    assert result.exit_code == 0
    assert "1 play, 1 unique track, 3m estimated" in result.output
    assert "Top artists" in result.output
    assert "Top songs" in result.output
    assert "Top albums" in result.output


def test_status_shows_estimated_listening_time(tmp_path):
    db_path = tmp_path / "history.db"
    _seed_store(db_path, datetime.now(UTC).isoformat())

    result = runner.invoke(cli.app, ["--db", str(db_path), "status"])
    assert result.exit_code == 0
    assert "Listening time" in result.output
    assert "3m estimated" in result.output


def test_until_and_since_closed_range_filters_plays(tmp_path):
    db_path = tmp_path / "history.db"
    local_tz = datetime.now().astimezone().tzinfo
    store = PlayStore(db_path)
    store.initialize()

    d1 = datetime(2026, 12, 10, 12, 0, tzinfo=local_tz).astimezone(UTC).isoformat()
    d2 = datetime(2026, 12, 15, 23, 59, tzinfo=local_tz).astimezone(UTC).isoformat()
    d3 = datetime(2026, 12, 16, 0, 0, tzinfo=local_tz).astimezone(UTC).isoformat()
    store.save_sync_result(
        [{"videoId": "v1", "title": "Early", "artists": [{"name": "A"}], "album": None, "duration": "2:00"}],
        ["vid:v1"],
        d1,
    )
    store.save_sync_result(
        [{"videoId": "v2", "title": "EndOfDay", "artists": [{"name": "B"}], "album": None, "duration": "2:00"}],
        ["vid:v2", "vid:v1"],
        d2,
    )
    store.save_sync_result(
        [{"videoId": "v3", "title": "NextDay", "artists": [{"name": "C"}], "album": None, "duration": "2:00"}],
        ["vid:v3", "vid:v2", "vid:v1"],
        d3,
    )

    result = runner.invoke(
        cli.app,
        ["--db", str(db_path), "top-songs", "--no-sync", "--since", "2026-12-11", "--until", "2026-12-15"],
    )
    assert result.exit_code == 0
    assert "EndOfDay" in result.output
    assert "Early" not in result.output
    assert "NextDay" not in result.output

    live_err = runner.invoke(cli.app, ["--db", str(db_path), "top-songs", "--live", "--until", "2026-12-15"])
    assert live_err.exit_code == 1
    assert "--until" in live_err.output
