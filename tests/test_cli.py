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
