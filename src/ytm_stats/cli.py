import json
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from ytm_stats import analytics, display, schedule
from ytm_stats.client import (
    AUTH_HINT,
    AuthError,
    ClientError,
    History,
    fetch_history,
    load_client,
    parse_browser_headers,
    write_auth_headers,
)
from ytm_stats.store import DEFAULT_DB_PATH, PlayStore
from ytm_stats.sync import is_sync_stale, sync_once

app = typer.Typer(
    help="Personal listening stats from your YouTube Music history.",
    epilog=(
        "\b\n"
        "Stats command options (top-artists, top-songs, top-albums, recent, summary):\n"
        "  -n, --limit INT     Rows to show (defaults: 10, 10, 10, 15, 5)\n"
        "  -p, --period TEXT   Time window: 7d, 30d, 90d, or all (default: all)\n"
        "  --since YYYY-MM-DD  Plays on or after a local date\n"
        "  --until YYYY-MM-DD  Plays on or before a local date\n"
        "  --live              Query YouTube Music directly, skip local database\n"
        "  --no-sync           Read the local database without syncing first\n"
        "  --json              Output results as JSON (also available on status)\n"
        "\n"
        "\b\n"
        "Other command options:\n"
        "  sync -q, --quiet             Suppress output on a successful sync\n"
        "  schedule install --interval  Minutes between syncs (default: 10)\n"
        "\n"
        "Run `ytm-stats COMMAND --help` for full details on any command."
    ),
    no_args_is_help=True,
    add_completion=False,
    # Locals include the parsed auth headers (cookies), so never print them in tracebacks.
    pretty_exceptions_show_locals=False,
)
schedule_app = typer.Typer(
    help="Manage periodic background syncing via macOS launchd.",
    no_args_is_help=True,
)
app.add_typer(schedule_app, name="schedule")

console = Console()
err_console = Console(stderr=True)

_PERIOD_DAYS = {"7d": 7, "30d": 30, "90d": 90}
_ANCHOR_LOST_MSG = (
    "History overlap was lost because more than 200 tracks were played or history was cleared. "
    "Reset the snapshot without logging plays."
)
_AUTH_EXPIRED_NOTIFICATION = "YouTube Music session expired. Run ytm-stats auth to refresh browser.json."

Limit = Annotated[int, typer.Option("--limit", "-n", min=1, help="Number of rows to show.")]
Period = Annotated[str, typer.Option("--period", "-p", help="Time window: 7d, 30d, 90d, or all.")]
Since = Annotated[str | None, typer.Option("--since", help="Only include plays on or after YYYY-MM-DD.")]
Until = Annotated[str | None, typer.Option("--until", help="Only include plays on or before YYYY-MM-DD.")]
Live = Annotated[bool, typer.Option("--live", help="Query YouTube Music live instead of the local database.")]
NoSync = Annotated[bool, typer.Option("--no-sync", help="Read the local database without syncing first.")]
JsonOutput = Annotated[bool, typer.Option("--json", help="Output results as JSON.")]


@dataclass(frozen=True)
class AppConfig:
    auth: Path
    db: Path


@app.callback()
def main(
    ctx: typer.Context,
    auth: Annotated[
        Path,
        typer.Option("--auth", envvar="YTM_STATS_AUTH", help="Path to browser.json auth headers."),
    ] = Path("browser.json"),
    db: Annotated[
        Path,
        typer.Option("--db", envvar="YTM_STATS_DB", help="Path to the local SQLite history database."),
    ] = DEFAULT_DB_PATH,
) -> None:
    ctx.obj = AppConfig(auth=auth, db=db)


def _config(ctx: typer.Context) -> AppConfig:
    return ctx.obj


def _emit_json(payload: object) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def _parse_local_date(value: str, flag: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        err_console.print(display.error_panel(f"Invalid date for {flag}: {value}", "Use YYYY-MM-DD format."))
        raise typer.Exit(code=1) from None


def _local_midnight_utc(day: date) -> datetime:
    return datetime(day.year, day.month, day.day).astimezone().astimezone(UTC)


def _resolve_window(period: str, since: str | None, until: str | None) -> tuple[datetime | None, datetime | None]:
    if since is not None or until is not None:
        if period.lower() != "all":
            err_console.print(display.error_panel("--period cannot be combined with --since or --until."))
            raise typer.Exit(code=1)
        since_date = _parse_local_date(since, "--since") if since is not None else None
        until_date = _parse_local_date(until, "--until") if until is not None else None
        if since_date is not None and until_date is not None and since_date > until_date:
            err_console.print(display.error_panel("--since must be on or before --until."))
            raise typer.Exit(code=1)
        since_utc = _local_midnight_utc(since_date) if since_date is not None else None
        before_utc = _local_midnight_utc(until_date + timedelta(days=1)) if until_date is not None else None
        return since_utc, before_utc

    normalized = period.lower()
    if normalized == "all":
        return None, None
    days = _PERIOD_DAYS.get(normalized)
    if days is None:
        err_console.print(
            display.error_panel(f"Invalid --period value: {period}", "Choose one of: 7d, 30d, 90d, all.")
        )
        raise typer.Exit(code=1)
    return datetime.now(UTC) - timedelta(days=days), None


def _load_live_history(cfg: AppConfig, json_output: bool = False) -> History:
    try:
        history = fetch_history(load_client(cfg.auth))
    except AuthError as exc:
        err_console.print(display.error_panel(str(exc), AUTH_HINT))
        raise typer.Exit(code=1) from None
    except ClientError as exc:
        err_console.print(display.error_panel(str(exc)))
        raise typer.Exit(code=1) from None
    if not history:
        if json_output:
            return []
        console.print("[yellow]No listening history found.[/yellow]")
        raise typer.Exit()
    return history


def _load_entries(
    ctx: typer.Context,
    period: str,
    since: str | None,
    until: str | None,
    live: bool,
    no_sync: bool,
    json_output: bool = False,
) -> History:
    cfg = _config(ctx)
    if live:
        if no_sync:
            err_console.print(display.error_panel("--no-sync cannot be combined with --live."))
            raise typer.Exit(code=1)
        if period.lower() != "all" or since is not None or until is not None:
            err_console.print(
                display.error_panel(
                    "--period, --since, and --until require the local database and cannot be combined with --live."
                )
            )
            raise typer.Exit(code=1)
        return _load_live_history(cfg, json_output=json_output)

    since_utc, before_utc = _resolve_window(period, since, until)
    store = PlayStore(cfg.db)
    state = store.get_sync_state()
    synced_at = state.synced_at if state is not None else ""
    had_baseline = bool(synced_at)

    if not no_sync and (not had_baseline or is_sync_stale(synced_at)):
        try:
            result = sync_once(cfg.auth, cfg.db)
        except AuthError as exc:
            if not had_baseline:
                err_console.print(display.error_panel(str(exc), AUTH_HINT))
                raise typer.Exit(code=1) from None
        except ClientError as exc:
            if not had_baseline:
                err_console.print(display.error_panel(str(exc)))
                raise typer.Exit(code=1) from None
        else:
            if result.seeded:
                msg = (
                    f"Initialized baseline snapshot with {result.total_history} tracks. "
                    "Keep listening and run again to see play counts."
                )
                if json_output:
                    err_console.print(f"[yellow]{msg}[/yellow]")
                    return []
                console.print(f"[green]{msg}[/green]")
                raise typer.Exit()
            if result.anchor_lost:
                err_console.print(display.warning_panel(_ANCHOR_LOST_MSG))
        state = store.get_sync_state()

    if state is None or not state.synced_at:
        msg = (
            "Local history database has not been initialized yet. "
            "Run ytm-stats sync first, omit --no-sync, or pass --live."
        )
        if json_output:
            err_console.print(f"[yellow]{msg}[/yellow]")
            return []
        console.print(f"[yellow]{msg}[/yellow]")
        raise typer.Exit()

    if state.last_error:
        err_console.print(
            display.warning_panel(
                f"Last sync failed: {state.last_error}",
                "Fix the issue and run ytm-stats sync. If headers expired, run ytm-stats auth.",
            )
        )

    entries = store.load_entries(since=since_utc, before=before_utc)
    if not entries:
        if json_output:
            return []
        if since_utc is not None or before_utc is not None:
            console.print("[yellow]No plays recorded in the selected time window.[/yellow]")
        else:
            console.print(
                "[yellow]Baseline saved. No new plays recorded yet.[/yellow] "
                "Keep listening and run [bold]ytm-stats sync[/bold] again."
            )
        raise typer.Exit()
    return entries


@app.command("auth")
def auth_cmd(ctx: typer.Context) -> None:
    """Refresh browser.json from copied YouTube Music request headers."""
    cfg = _config(ctx)
    if sys.stdin.isatty():
        console.print(
            "1. Open https://music.youtube.com in a signed-in private or incognito window.\n"
            "2. Open the DevTools Network tab and filter for /browse.\n"
            "3. Click around until a POST request to browse appears and copy its request headers.\n"
            "4. Paste the headers below, then press Ctrl-D.\n"
        )
        try:
            headers_raw = sys.stdin.read()
        except KeyboardInterrupt:
            console.print("Canceled.")
            raise typer.Exit(code=130) from None
    else:
        headers_raw = sys.stdin.read()

    try:
        headers, client = parse_browser_headers(headers_raw)
        history = fetch_history(client)
    except (AuthError, ClientError) as exc:
        err_console.print(display.error_panel(str(exc)))
        raise typer.Exit(code=1) from None

    write_auth_headers(cfg.auth, headers)
    result = sync_once(cfg.auth, cfg.db, fetcher=lambda _: history)
    console.print(f"[green]Saved auth headers[/green] to {cfg.auth}.")
    if result.seeded:
        console.print(
            f"[green]Initialized baseline snapshot[/green] with {result.total_history} tracks. "
            "Future syncs will record new plays."
        )
    elif result.anchor_lost:
        console.print(
            "[yellow]History overlap was lost[/yellow] because more than 200 tracks were played "
            f"or history was cleared. Reset the snapshot to {result.total_history} tracks without logging plays."
        )
    else:
        noun = "play" if result.recorded == 1 else "plays"
        console.print(f"[green]Recorded {result.recorded} new {noun}.[/green]")


@app.command("sync")
def sync_cmd(
    ctx: typer.Context,
    quiet: Annotated[bool, typer.Option("--quiet", "-q", help="Suppress output on successful sync.")] = False,
) -> None:
    """Fetch recent YouTube Music history and log new plays to SQLite."""
    cfg = _config(ctx)
    try:
        result = sync_once(cfg.auth, cfg.db)
    except AuthError as exc:
        if quiet:
            store = PlayStore(cfg.db)
            state = store.get_sync_state()
            if state is None or not state.auth_notified_at:
                err_console.print(display.error_panel(str(exc), AUTH_HINT))
                schedule.notify_auth_expired(_AUTH_EXPIRED_NOTIFICATION)
                store.mark_auth_notified(datetime.now(UTC).isoformat())
            raise typer.Exit(code=1) from None
        err_console.print(display.error_panel(str(exc), AUTH_HINT))
        raise typer.Exit(code=1) from None
    except ClientError as exc:
        err_console.print(display.error_panel(str(exc)))
        raise typer.Exit(code=1) from None

    if quiet:
        if result.anchor_lost:
            err_console.print(display.warning_panel(_ANCHOR_LOST_MSG))
        return

    if result.seeded:
        console.print(
            f"[green]Initialized baseline snapshot[/green] with {result.total_history} tracks. "
            "Future syncs will record new plays."
        )
    elif result.anchor_lost:
        console.print(
            "[yellow]History overlap was lost[/yellow] because more than 200 tracks were played "
            f"or history was cleared. Reset the snapshot to {result.total_history} tracks without logging plays."
        )
    else:
        noun = "play" if result.recorded == 1 else "plays"
        console.print(f"[green]Recorded {result.recorded} new {noun}.[/green]")


@app.command("status")
def status_cmd(
    ctx: typer.Context,
    json_output: JsonOutput = False,
) -> None:
    """Show local history database statistics and sync health."""
    info = PlayStore(_config(ctx).db).stats()
    if json_output:
        _emit_json(
            {
                "db_path": str(info.db_path),
                "total_plays": info.total_plays,
                "unique_tracks": info.unique_tracks,
                "listening_seconds": info.total_duration_seconds,
                "listening_time": display.format_duration(info.total_duration_seconds),
                "first_play_at": info.first_play_at,
                "last_play_at": info.last_play_at,
                "last_synced_at": info.last_synced_at,
                "last_error": info.last_error,
                "last_error_at": info.last_error_at,
            }
        )
        return
    console.print(display.status_table(info))


@app.command("top-artists")
def top_artists(
    ctx: typer.Context,
    limit: Limit = 10,
    period: Period = "all",
    since: Since = None,
    until: Until = None,
    live: Live = False,
    no_sync: NoSync = False,
    json_output: JsonOutput = False,
) -> None:
    """Most-played artists."""
    entries = _load_entries(ctx, period, since, until, live, no_sync, json_output)
    artists = analytics.top_artists(entries, limit)
    if json_output:
        _emit_json([asdict(artist) for artist in artists])
        return
    console.print(display.artists_table(artists))


@app.command("top-songs")
def top_songs(
    ctx: typer.Context,
    limit: Limit = 10,
    period: Period = "all",
    since: Since = None,
    until: Until = None,
    live: Live = False,
    no_sync: NoSync = False,
    json_output: JsonOutput = False,
) -> None:
    """Most-played tracks."""
    entries = _load_entries(ctx, period, since, until, live, no_sync, json_output)
    songs = analytics.top_songs(entries, limit)
    if json_output:
        _emit_json([asdict(song) for song in songs])
        return
    console.print(display.songs_table(songs))


@app.command("top-albums")
def top_albums(
    ctx: typer.Context,
    limit: Limit = 10,
    period: Period = "all",
    since: Since = None,
    until: Until = None,
    live: Live = False,
    no_sync: NoSync = False,
    json_output: JsonOutput = False,
) -> None:
    """Most-played albums."""
    entries = _load_entries(ctx, period, since, until, live, no_sync, json_output)
    albums = analytics.top_albums(entries, limit)
    if json_output:
        _emit_json([asdict(album) for album in albums])
        return
    if not albums:
        console.print("[yellow]No album metadata found for the selected plays.[/yellow]")
        raise typer.Exit()
    console.print(display.albums_table(albums))


@app.command("recent")
def recent(
    ctx: typer.Context,
    limit: Limit = 15,
    period: Period = "all",
    since: Since = None,
    until: Until = None,
    live: Live = False,
    no_sync: NoSync = False,
    json_output: JsonOutput = False,
) -> None:
    """Most recently played tracks in chronological order."""
    entries = _load_entries(ctx, period, since, until, live, no_sync, json_output)
    tracks = analytics.recent_tracks(entries, limit)
    if json_output:
        _emit_json([asdict(track) for track in tracks])
        return
    console.print(display.recent_table(tracks))


@app.command("summary")
def summary(
    ctx: typer.Context,
    limit: Limit = 5,
    period: Period = "all",
    since: Since = None,
    until: Until = None,
    live: Live = False,
    no_sync: NoSync = False,
    json_output: JsonOutput = False,
) -> None:
    """Top artists, songs, and albums with listening totals."""
    entries = _load_entries(ctx, period, since, until, live, no_sync, json_output)
    artists = analytics.top_artists(entries, limit)
    songs = analytics.top_songs(entries, limit)
    albums = analytics.top_albums(entries, limit)
    unique_tracks = analytics.unique_track_count(entries)
    listening_seconds = analytics.total_listening_seconds(entries)
    if json_output:
        _emit_json(
            {
                "total_plays": len(entries),
                "unique_tracks": unique_tracks,
                "listening_seconds": listening_seconds,
                "listening_time": display.format_duration(listening_seconds),
                "top_artists": [asdict(artist) for artist in artists],
                "top_songs": [asdict(song) for song in songs],
                "top_albums": [asdict(album) for album in albums],
            }
        )
        return
    console.print(
        display.summary_view(
            artists,
            songs,
            albums,
            len(entries),
            unique_tracks,
            listening_seconds,
        )
    )


@schedule_app.command("install")
def schedule_install(
    ctx: typer.Context,
    interval: Annotated[
        int,
        typer.Option("--interval", min=1, help="Sync interval in minutes."),
    ] = 10,
) -> None:
    """Install and load a macOS launchd job to sync in the background."""
    cfg = _config(ctx)
    try:
        plist_path = schedule.install_schedule(cfg.auth, cfg.db, interval_minutes=interval)
    except schedule.ScheduleError as exc:
        err_console.print(display.error_panel(str(exc)))
        raise typer.Exit(code=1) from None
    unit = "minute" if interval == 1 else "minutes"
    console.print(f"[green]Installed launchd schedule[/green] running every {interval} {unit}: {plist_path}")


@schedule_app.command("uninstall")
def schedule_uninstall() -> None:
    """Unload and remove the macOS launchd sync job."""
    try:
        removed = schedule.uninstall_schedule()
    except schedule.ScheduleError as exc:
        err_console.print(display.error_panel(str(exc)))
        raise typer.Exit(code=1) from None
    if removed:
        console.print("[green]Removed launchd schedule.[/green]")
    else:
        console.print("[yellow]No launchd schedule was installed.[/yellow]")


@schedule_app.command("status")
def schedule_status_cmd() -> None:
    """Show whether the macOS launchd sync job is installed and loaded."""
    try:
        info = schedule.schedule_status()
    except schedule.ScheduleError as exc:
        err_console.print(display.error_panel(str(exc)))
        raise typer.Exit(code=1) from None
    state = "loaded" if info.loaded else ("installed (not loaded)" if info.installed else "not installed")
    console.print(f"Schedule: [bold]{state}[/bold]")
    if info.installed:
        console.print(f"Plist: {info.plist_path}")
        if info.interval_minutes is not None:
            unit = "minute" if info.interval_minutes == 1 else "minutes"
            console.print(f"Interval: every {info.interval_minutes} {unit}")
        if info.log_path is not None:
            console.print(f"Log: {info.log_path}")
