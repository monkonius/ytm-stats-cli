from rich.columns import Columns
from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ytm_stats.analytics import AlbumCount, ArtistCount, SongCount, Track
from ytm_stats.store import StoreStats, format_local_timestamp


def format_duration(total_seconds: int) -> str:
    if total_seconds <= 0:
        return "0m"
    if total_seconds < 60:
        return "<1m"
    minutes = total_seconds // 60
    hours, rem_minutes = divmod(minutes, 60)
    return f"{hours}h {rem_minutes}m" if hours else f"{rem_minutes}m"


def _format_ts(iso_ts: str | None) -> str:
    return format_local_timestamp(iso_ts) if iso_ts else "-"


def _ranked_table(title: str, *columns: str) -> Table:
    table = Table(title=title, title_justify="left", title_style="bold magenta")
    table.add_column("#", justify="right", style="dim")
    for column in columns:
        table.add_column(column)
    table.add_column("Plays", justify="right", style="cyan")
    return table


def artists_table(artists: list[ArtistCount]) -> Table:
    table = _ranked_table("Top artists", "Artist")
    for rank, artist in enumerate(artists, start=1):
        table.add_row(str(rank), Text(artist.name, style="bold"), str(artist.plays))
    return table


def songs_table(songs: list[SongCount]) -> Table:
    table = _ranked_table("Top songs", "Title", "Artist")
    for rank, song in enumerate(songs, start=1):
        table.add_row(str(rank), Text(song.title, style="bold"), Text(song.artist), str(song.plays))
    return table


def albums_table(albums: list[AlbumCount]) -> Table:
    table = _ranked_table("Top albums", "Album", "Artist")
    for rank, album in enumerate(albums, start=1):
        table.add_row(str(rank), Text(album.album, style="bold"), Text(album.artist), str(album.plays))
    return table


def recent_table(tracks: list[Track]) -> Table:
    table = Table(title="Recently played, oldest to newest", title_justify="left", title_style="bold magenta")
    table.add_column("Played", style="dim")
    table.add_column("Title")
    table.add_column("Artist")
    table.add_column("Album", style="dim")
    for track in tracks:
        table.add_row(Text(track.played), Text(track.title, style="bold"), Text(track.artist), Text(track.album))
    return table


def status_table(stats: StoreStats) -> Table:
    table = Table(title="Local history store", title_justify="left", title_style="bold magenta", show_header=False)
    table.add_column("Field", style="bold")
    table.add_column("Value")
    table.add_row("Database", Text(str(stats.db_path)))
    table.add_row("Total plays", str(stats.total_plays))
    table.add_row("Unique tracks", str(stats.unique_tracks))
    listening = (
        f"{format_duration(stats.total_duration_seconds)} estimated" if stats.total_duration_seconds > 0 else "-"
    )
    table.add_row("Listening time", listening)
    table.add_row("First play", _format_ts(stats.first_play_at))
    table.add_row("Latest play", _format_ts(stats.last_play_at))
    table.add_row("Last sync", _format_ts(stats.last_synced_at))
    if stats.last_error:
        err_text = Text(f"Error ({_format_ts(stats.last_error_at)}): {stats.last_error}", style="red")
    elif stats.last_synced_at:
        err_text = Text("OK", style="green")
    else:
        err_text = Text("Not synced yet", style="yellow")
    table.add_row("Sync health", err_text)
    return table


def summary_view(
    artists: list[ArtistCount],
    songs: list[SongCount],
    albums: list[AlbumCount],
    total_plays: int,
    unique_tracks: int,
    listening_seconds: int,
) -> RenderableType:
    play_noun = "play" if total_plays == 1 else "plays"
    track_noun = "unique track" if unique_tracks == 1 else "unique tracks"
    header = Text(
        f"{total_plays} {play_noun}, {unique_tracks} {track_noun}, {format_duration(listening_seconds)} estimated",
        style="dim",
    )
    tables = [artists_table(artists), songs_table(songs)]
    if albums:
        tables.append(albums_table(albums))
    return Group(header, Columns(tables, padding=(1, 4)))


def warning_panel(message: str, hint: str | None = None) -> Panel:
    body = Text(message, style="bold")
    if hint:
        body.append("\n\n").append(hint)
    return Panel(body, title="ytm-stats warning", title_align="left", border_style="yellow", expand=False)


def error_panel(message: str, hint: str | None = None) -> Panel:
    body = Text(message, style="bold")
    if hint:
        body.append("\n\n").append(hint, style="yellow")
    return Panel(body, title="ytm-stats error", title_align="left", border_style="red", expand=False)
