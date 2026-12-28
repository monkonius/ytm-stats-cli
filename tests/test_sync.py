from datetime import UTC, datetime

import pytest

from ytm_stats.client import AuthError
from ytm_stats.store import PlayStore
from ytm_stats.sync import diff_history, is_sync_stale, sync_once, track_key


def entry(video_id: str, title: str | None = None, artist: str = "Artist") -> dict:
    return {
        "videoId": video_id,
        "title": title or f"Song {video_id}",
        "artists": [{"name": artist, "id": f"UC_{artist}"}],
        "album": {"name": "Album", "id": "MPRE_1"},
        "duration": "3:00",
        "played": "Today",
    }


def keys_of(entries: list[dict]) -> list[str]:
    return [track_key(item) for item in entries]


def test_cold_start_seeds_snapshot_without_inserting_plays():
    history = [entry("a"), entry("b"), entry("c")]
    result = diff_history([], history)
    assert result.seeded is True
    assert result.anchor_lost is False
    assert result.new_entries == []
    assert result.snapshot == keys_of(history)


def test_identical_history_records_zero_plays():
    history = [entry("a"), entry("b"), entry("c"), entry("d")]
    result = diff_history(keys_of(history), history)
    assert result.seeded is False
    assert result.anchor_lost is False
    assert result.new_entries == []


def test_single_and_batch_new_plays_returned_oldest_first():
    previous = [entry("c"), entry("d"), entry("e"), entry("f")]
    single = [entry("b"), entry("c"), entry("d"), entry("e"), entry("f")]
    res_single = diff_history(keys_of(previous), single)
    assert [e["videoId"] for e in res_single.new_entries] == ["b"]

    batch = [entry("a"), entry("b"), entry("c"), entry("d"), entry("e"), entry("f")]
    res_batch = diff_history(keys_of(previous), batch)
    assert [e["videoId"] for e in res_batch.new_entries] == ["b", "a"]


def test_replay_promoted_to_top_is_recorded():
    previous = [entry("x"), entry("y"), entry("z"), entry("w")]
    current = [entry("y"), entry("x"), entry("z"), entry("w")]
    result = diff_history(keys_of(previous), current)
    assert [e["videoId"] for e in result.new_entries] == ["y"]


def test_interleaved_replay_of_previous_head():
    previous = [entry("x"), entry("y"), entry("z"), entry("w")]
    current = [entry("x"), entry("a"), entry("y"), entry("z"), entry("w")]
    result = diff_history(keys_of(previous), current)
    assert [e["videoId"] for e in result.new_entries] == ["a", "x"]


def test_deleted_head_records_zero_plays():
    previous = [entry("x"), entry("y"), entry("z"), entry("w")]
    current = [entry("y"), entry("z"), entry("w")]
    result = diff_history(keys_of(previous), current)
    assert result.anchor_lost is False
    assert result.new_entries == []


def test_deep_jitter_does_not_trigger_false_positives():
    previous = [entry(f"t{i}") for i in range(30)]
    current = previous[:20] + [previous[22], previous[20], previous[24], previous[21]] + previous[25:]
    result = diff_history(keys_of(previous), current)
    assert result.anchor_lost is False
    assert result.new_entries == []


def test_in_order_album_replay_is_recorded():
    previous = [entry(f"t{i}") for i in range(30)]
    replayed = [previous[24], previous[25], previous[26]]
    current = replayed + previous[:24] + previous[27:]
    result = diff_history(keys_of(previous), current)
    assert result.anchor_lost is False
    assert [e["videoId"] for e in result.new_entries] == ["t26", "t25", "t24"]


def test_long_in_order_playlist_replay_is_recorded():
    previous = [entry(f"t{i}") for i in range(30)]
    replayed = previous[10:20]
    current = replayed + previous[:10] + previous[20:]
    result = diff_history(keys_of(previous), current)
    assert result.anchor_lost is False
    assert [e["videoId"] for e in result.new_entries] == [f"t{i}" for i in range(19, 9, -1)]


def test_replay_after_head_promoted_above_head():
    previous = [entry(f"t{i}") for i in range(6)]
    current = [previous[1], previous[2], previous[3], previous[0], previous[4], previous[5]]
    result = diff_history(keys_of(previous), current)
    assert result.anchor_lost is False
    assert [e["videoId"] for e in result.new_entries] == ["t3", "t2", "t1"]


def test_album_replay_followed_by_head_replay():
    previous = [entry(f"t{i}") for i in range(20)]
    replayed = [previous[0], previous[10], previous[11], previous[12]]
    current = replayed + previous[1:10] + previous[13:]
    result = diff_history(keys_of(previous), current)
    assert result.anchor_lost is False
    assert [e["videoId"] for e in result.new_entries] == ["t12", "t11", "t10", "t0"]


def test_small_history_album_replay_with_short_tail():
    previous = [entry(f"t{i}") for i in range(5)]
    current = [previous[2], previous[3], previous[4], previous[0], previous[1]]
    result = diff_history(keys_of(previous), current)
    assert result.anchor_lost is False
    assert [e["videoId"] for e in result.new_entries] == ["t4", "t3", "t2"]


def test_zero_overlap_sets_anchor_lost_and_inserts_nothing():
    previous = [entry("a"), entry("b"), entry("c"), entry("d")]
    current = [entry("w"), entry("x"), entry("y"), entry("z")]
    result = diff_history(keys_of(previous), current)
    assert result.anchor_lost is True
    assert result.new_entries == []
    assert result.snapshot == keys_of(current)


def test_stray_single_match_at_tail_is_rejected():
    previous = [entry("a"), entry("b"), entry("c"), entry("d"), entry("e")]
    current = [entry("w"), entry("x"), entry("y"), entry("z"), entry("e")]
    result = diff_history(keys_of(previous), current)
    assert result.anchor_lost is True
    assert result.new_entries == []


def test_empty_fetch_preserves_previous_snapshot():
    previous = keys_of([entry("a"), entry("b"), entry("c")])
    result = diff_history(previous, [])
    assert result.snapshot == previous
    assert result.new_entries == []
    assert result.seeded is False
    assert result.anchor_lost is False


def test_sync_once_records_and_clears_auth_error(tmp_path):
    db_path = tmp_path / "history.db"
    auth_path = tmp_path / "browser.json"
    t1 = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 27, 10, 10, tzinfo=UTC)
    t3 = datetime(2026, 12, 27, 10, 20, tzinfo=UTC)

    seed = sync_once(auth_path, db_path, fetcher=lambda _: [entry("b"), entry("c"), entry("d")], now=t1)
    assert seed.seeded is True
    assert seed.recorded == 0

    def fail(_path):
        raise AuthError("Session expired")

    with pytest.raises(AuthError, match="Session expired"):
        sync_once(auth_path, db_path, fetcher=fail, now=t2)

    store = PlayStore(db_path)
    state = store.get_sync_state()
    assert state is not None
    assert state.last_error == "Session expired"
    assert state.last_error_at == t2.isoformat()

    ok = sync_once(auth_path, db_path, fetcher=lambda _: [entry("a"), entry("b"), entry("c"), entry("d")], now=t3)
    assert ok.recorded == 1
    refreshed = store.get_sync_state()
    assert refreshed is not None
    assert refreshed.last_error is None
    assert refreshed.last_error_at is None


def test_is_sync_stale_respects_cooldown():
    now = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
    assert is_sync_stale(None, now=now) is True
    assert is_sync_stale("", now=now) is True
    assert is_sync_stale(datetime(2026, 12, 27, 11, 59, 30, tzinfo=UTC).isoformat(), now=now) is False
    assert is_sync_stale(datetime(2026, 12, 27, 11, 59, 0, tzinfo=UTC).isoformat(), now=now) is True
    assert is_sync_stale(datetime(2026, 12, 27, 11, 58, 0, tzinfo=UTC).isoformat(), now=now) is True
