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


def top_artists(history: Iterable[Entry], limit: int) -> list[ArtistCount]:
    counts = Counter(name for entry in history for name in artist_names(entry))
    return [ArtistCount(name, plays) for name, plays in counts.most_common(limit)]


def top_songs(history: Iterable[Entry], limit: int) -> list[SongCount]:
    counts: Counter[Any] = Counter()
    labels: dict[Any, tuple[str, str]] = {}
    for entry in history:
        title, artist = title_of(entry), artist_label(entry)
        key = entry.get("videoId") or (title, artist)
        counts[key] += 1
        labels.setdefault(key, (title, artist))
    return [SongCount(*labels[key], plays) for key, plays in counts.most_common(limit)]


def recent_tracks(history: Iterable[Entry], limit: int) -> list[Track]:
    latest = list(history)[:limit]
    return [
        Track(
            title=title_of(entry),
            artist=artist_label(entry),
            album=(entry.get("album") or {}).get("name") or "",
            played=entry.get("played") or "",
        )
        for entry in reversed(latest)
    ]
