import pytest

from ytm_stats.analytics import (
    UNKNOWN_ARTIST,
    UNKNOWN_TITLE,
    ArtistCount,
    SongCount,
    Track,
    recent_tracks,
    top_artists,
    top_songs,
)


def entry(video_id, title, artists, album=None, played="Today"):
    return {
        "videoId": video_id,
        "title": title,
        "artists": [{"name": name, "id": f"UC_{name}"} for name in artists] if artists is not None else None,
        "album": {"name": album, "id": f"MPRE_{album}"} if album else None,
        "duration": "3:30",
        "played": played,
        "feedbackToken": "token",
        "isAvailable": True,
    }


@pytest.fixture
def history():
    return [
        entry("a1", "Midnight City", ["M83"], "Hurry Up, We're Dreaming", "Today"),
        entry("b1", "Get Lucky", ["Daft Punk", "Pharrell Williams"], "Random Access Memories", "Today"),
        entry("a1", "Midnight City", ["M83"], "Hurry Up, We're Dreaming", "Yesterday"),
        entry("c1", "Wait", ["M83"], "Hurry Up, We're Dreaming", "Yesterday"),
        entry("b1", "Get Lucky", ["Daft Punk", "Pharrell Williams"], "Random Access Memories", "This week"),
        entry("d1", "Happy", ["Pharrell Williams"], None, "Last week"),
        entry("a1", "Midnight City", ["M83"], "Hurry Up, We're Dreaming", "Last week"),
    ]


def test_top_artists_counts_every_credited_artist(history):
    assert top_artists(history, 10) == [
        ArtistCount("M83", 4),
        ArtistCount("Pharrell Williams", 3),
        ArtistCount("Daft Punk", 2),
    ]


def test_top_artists_respects_limit(history):
    assert top_artists(history, 1) == [ArtistCount("M83", 4)]


def test_top_artists_ties_keep_most_recent_first():
    tied = [entry("x", "X", ["Later"]), entry("y", "Y", ["Earlier"])]
    assert [a.name for a in top_artists(tied, 10)] == ["Later", "Earlier"]


def test_top_artists_ignores_duplicate_and_missing_artists():
    payload = [
        entry("x", "X", ["Solo", "Solo"]),
        entry("y", "Y", None),
        {"videoId": "z", "title": "Z", "artists": [{"name": None, "id": None}]},
    ]
    assert top_artists(payload, 10) == [ArtistCount("Solo", 1)]


def test_top_songs_groups_by_video_id(history):
    assert top_songs(history, 3) == [
        SongCount("Midnight City", "M83", 3),
        SongCount("Get Lucky", "Daft Punk, Pharrell Williams", 2),
        SongCount("Wait", "M83", 1),
    ]


def test_top_songs_falls_back_to_title_and_artist_without_video_id():
    payload = [entry(None, "Live Take", ["Band"]), entry(None, "Live Take", ["Band"]), entry(None, None, None)]
    assert top_songs(payload, 10) == [
        SongCount("Live Take", "Band", 2),
        SongCount(UNKNOWN_TITLE, UNKNOWN_ARTIST, 1),
    ]


def test_recent_tracks_returns_latest_in_chronological_order(history):
    assert recent_tracks(history, 3) == [
        Track("Midnight City", "M83", "Hurry Up, We're Dreaming", "Yesterday"),
        Track("Get Lucky", "Daft Punk, Pharrell Williams", "Random Access Memories", "Today"),
        Track("Midnight City", "M83", "Hurry Up, We're Dreaming", "Today"),
    ]


def test_recent_tracks_handles_missing_album():
    assert recent_tracks([entry("d1", "Happy", ["Pharrell Williams"])], 5) == [
        Track("Happy", "Pharrell Williams", "", "Today")
    ]


def test_empty_history():
    assert top_artists([], 5) == []
    assert top_songs([], 5) == []
    assert recent_tracks([], 5) == []
