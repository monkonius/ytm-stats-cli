from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

Entry = Mapping[str, Any]

UNKNOWN_ARTIST = "Unknown artist"
UNKNOWN_TITLE = "Unknown title"


@dataclass(frozen=True)
class ArtistCount:
    name: str
    plays: int


@dataclass(frozen=True)
class SongCount:
    title: str
    artist: str
    plays: int


@dataclass(frozen=True)
class AlbumCount:
    album: str
    artist: str
    plays: int


@dataclass(frozen=True)
class Track:
    title: str
    artist: str
    album: str
    played: str


def artist_names(entry: Entry) -> list[str]:
    names = (artist.get("name") for artist in entry.get("artists") or [])
    return list(dict.fromkeys(name for name in names if name))


def artist_label(entry: Entry) -> str:
    return ", ".join(artist_names(entry)) or UNKNOWN_ARTIST


def title_of(entry: Entry) -> str:
    return entry.get("title") or UNKNOWN_TITLE


def album_name(entry: Entry) -> str:
    return (entry.get("album") or {}).get("name") or ""


def song_key(entry: Entry) -> Any:
    return entry.get("videoId") or (title_of(entry), artist_label(entry))


def parse_duration_seconds(duration: str | None) -> int:
    if not duration:
        return 0
    parts = duration.strip().split(":")
    if len(parts) not in (2, 3) or not all(part.isdigit() and part.isascii() for part in parts):
        return 0
    values = [int(part) for part in parts]
    if len(values) == 2:
        return values[0] * 60 + values[1]
    return values[0] * 3600 + values[1] * 60 + values[2]


def total_listening_seconds(history: Iterable[Entry]) -> int:
    return sum(parse_duration_seconds(entry.get("duration")) for entry in history)


def unique_track_count(history: Iterable[Entry]) -> int:
    return len({song_key(entry) for entry in history})


def top_artists(history: Iterable[Entry], limit: int) -> list[ArtistCount]:
    counts = Counter(name for entry in history for name in artist_names(entry))
    return [ArtistCount(name, plays) for name, plays in counts.most_common(limit)]


def top_songs(history: Iterable[Entry], limit: int) -> list[SongCount]:
    counts: Counter[Any] = Counter()
    labels: dict[Any, tuple[str, str]] = {}
    for entry in history:
        key = song_key(entry)
        counts[key] += 1
        labels.setdefault(key, (title_of(entry), artist_label(entry)))
    return [SongCount(*labels[key], plays) for key, plays in counts.most_common(limit)]


def top_albums(history: Iterable[Entry], limit: int) -> list[AlbumCount]:
    counts: Counter[tuple[str, str]] = Counter()
    for entry in history:
        album = album_name(entry)
        if not album:
            continue
        names = artist_names(entry)
        primary = names[0] if names else UNKNOWN_ARTIST
        counts[(album, primary)] += 1
    return [AlbumCount(album, artist, plays) for (album, artist), plays in counts.most_common(limit)]


def recent_tracks(history: Iterable[Entry], limit: int) -> list[Track]:
    latest = list(history)[:limit]
    return [
        Track(
            title=title_of(entry),
            artist=artist_label(entry),
            album=album_name(entry),
            played=entry.get("played") or "",
        )
        for entry in reversed(latest)
    ]
