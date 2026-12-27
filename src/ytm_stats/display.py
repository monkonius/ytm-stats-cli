from rich.columns import Columns
from rich.console import RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ytm_stats.analytics import ArtistCount, SongCount, Track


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


def recent_table(tracks: list[Track]) -> Table:
    table = Table(title="Recently played (oldest → newest)", title_justify="left", title_style="bold magenta")
    table.add_column("Played", style="dim")
    table.add_column("Title")
    table.add_column("Artist")
    table.add_column("Album", style="dim")
    for track in tracks:
        table.add_row(Text(track.played), Text(track.title, style="bold"), Text(track.artist), Text(track.album))
    return table


def summary_view(artists: list[ArtistCount], songs: list[SongCount]) -> RenderableType:
    return Columns([artists_table(artists), songs_table(songs)], padding=(1, 4))


def error_panel(message: str, hint: str | None = None) -> Panel:
    body = Text(message, style="bold")
    if hint:
        body.append("\n\n").append(hint, style="yellow")
    return Panel(body, title="ytm-stats error", title_align="left", border_style="red", expand=False)
