from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from ytm_stats import analytics, display
from ytm_stats.client import AUTH_HINT, AuthError, ClientError, History, fetch_history, load_client

app = typer.Typer(
    help="Personal listening stats from your YouTube Music history.",
    no_args_is_help=True,
    add_completion=False,
    # Locals include the parsed auth headers (cookies), so never print them in tracebacks.
    pretty_exceptions_show_locals=False,
)
console = Console()
err_console = Console(stderr=True)


Limit = Annotated[int, typer.Option("--limit", "-n", min=1, help="Number of rows to show.")]


@app.callback()
def main(
    ctx: typer.Context,
    auth: Annotated[Path, typer.Option("--auth", help="Path to browser.json auth headers.")] = Path("browser.json"),
) -> None:
    ctx.obj = auth


def _history(ctx: typer.Context) -> History:
    try:
        history = fetch_history(load_client(ctx.obj))
    except AuthError as exc:
        err_console.print(display.error_panel(str(exc), AUTH_HINT))
        raise typer.Exit(code=1) from None
    except ClientError as exc:
        err_console.print(display.error_panel(str(exc)))
        raise typer.Exit(code=1) from None
    if not history:
        console.print("[yellow]No listening history found.[/yellow]")
        raise typer.Exit()
    return history


@app.command("top-artists")
def top_artists(ctx: typer.Context, limit: Limit = 10) -> None:
    """Most-played recent artists."""
    console.print(display.artists_table(analytics.top_artists(_history(ctx), limit)))


@app.command("top-songs")
def top_songs(ctx: typer.Context, limit: Limit = 10) -> None:
    """Most-played recent tracks."""
    console.print(display.songs_table(analytics.top_songs(_history(ctx), limit)))


@app.command("recent")
def recent(ctx: typer.Context, limit: Limit = 15) -> None:
    """Most recently played tracks in chronological order."""
    console.print(display.recent_table(analytics.recent_tracks(_history(ctx), limit)))


@app.command("summary")
def summary(ctx: typer.Context, limit: Limit = 5) -> None:
    """Top artists and top songs side by side."""
    history = _history(ctx)
    console.print(display.summary_view(analytics.top_artists(history, limit), analytics.top_songs(history, limit)))
