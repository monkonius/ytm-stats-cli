# ytm-stats session handoff

Updated 2026-12-27.

This Typer and Rich CLI snapshots YouTube Music history through `ytmusicapi` into a local SQLite database to count plays over time. It includes an optional macOS `launchd` background schedule and a `--live` fallback.

## Current state

| Area | Status |
|---|---|
| Baseline v0.1.0 | Committed on `main` as `47be887` and pushed to the public repository https://github.com/monkonius/ytm-stats-cli. `browser.json` is excluded and absent remotely. |
| Option 1 build | SQLite storage, `sync`, `status`, `schedule`, `--period`, `--since`, and `--live` are implemented locally and left uncommitted for review. |
| Test suite | Passing tests in `tests/test_analytics.py`, `tests/test_sync.py`, and `tests/test_store.py`. |
| Git policy | Ask the user for explicit confirmation before any state-changing Git command. |

### Files

- `src/ytm_stats/__main__.py` provides the `python -m ytm_stats` entrypoint used by `launchd`.
- `src/ytm_stats/cli.py` defines the Typer app with global `--auth` (`YTM_STATS_AUTH`, default `./browser.json`) and `--db` (`YTM_STATS_DB`, default `~/.local/share/ytm-stats/history.db`). Subcommands are `sync`, `status`, `schedule` (`install`, `uninstall`, `status`), `top-artists`, `top-songs`, `recent`, and `summary`. Stats commands read the local SQLite database by default and accept `--period` (`7d`, `30d`, `90d`, `all`), `--since YYYY-MM-DD`, and `--live`.
- `src/ytm_stats/client.py` provides `load_client` and `fetch_history`, plus `ClientError` and `AuthError`.
- `src/ytm_stats/store.py` provides `PlayStore` with WAL-mode SQLite tables `plays` and `sync_state`, `sync_lock` using `fcntl.flock`, and `format_local_timestamp`. Rows normalize into the `Entry` shape expected by `analytics.py`.
- `src/ytm_stats/sync.py` provides `diff_history` with a three-item strictly increasing anchor match, clean cold-start baseline, and zero-overlap `anchor_lost` guard. `sync_once` coordinates locking, syncing, and storing or clearing `sync_state.last_error`.
- `src/ytm_stats/schedule.py` generates and manages the macOS `launchd` agent `com.ytm-stats.sync`. Tests do not install a real agent.
- `src/ytm_stats/analytics.py` defines `top_artists`, `top_songs`, and `recent_tracks` over `Entry` mappings.
- `src/ytm_stats/display.py` builds the Rich tables (`artists_table`, `songs_table`, `recent_table`, `status_table`), `summary_view`, `warning_panel`, and `error_panel`.

### Behavior decisions

- `recent` takes the latest N entries and renders them from oldest to newest.
- Multi-artist tracks count toward each credited artist. Duplicate and empty artist names are ignored.
- Ties keep most-recent-first order because `Counter.most_common` is stable.
- `top_songs` groups by `videoId` and falls back to `(title, artist)` when `videoId` is missing.
- Cold-start sync stores the initial 200-track snapshot in `sync_state` without inserting fake timestamps into `plays`.
- `--since YYYY-MM-DD` interprets the date as local midnight converted to UTC and cannot be combined with a non-default `--period`.
- All user-supplied strings are wrapped in `rich.text.Text`, and `pretty_exceptions_show_locals=False` keeps cookies out of tracebacks.

## Verified facts

| Fact | How verified |
|---|---|
| `ytmusicapi` 1.12.5 `get_history()` returns `videoId`, `title`, `artists`, `album`, `duration`, `played`, and `feedbackToken`. | Read installed source in `mixins/library.py` and `parsers/playlists.py`. |
| History has no timestamps, only bucket labels such as `Today` and `Last week`, and keeps one entry per track (200 entries and 200 unique `videoId` values). | Live API call. |
| `feedbackToken` rotates on every fetch. Two `get_history()` calls 2 seconds apart with identical top 10 `videoId` values returned different `feedbackToken` values (`same_top_tok: False`, `top10_toks_same: False`). | Live API probe on 2026-12-27. |
| Signed-out or expired sessions return HTTP 200 with a "Sign in" `messageRenderer`, which raises `YTMusicServerError(None)` and maps to `AuthError`. | Live API call with fake headers. |
| Non-JSON replies raise `JSONDecodeError` and map to `ClientError`. | Sandbox run. |
| `ytmusicapi` has no play-count or Recap endpoint, and YouTube Data API v3 watch history (`HL`) returns `403 watchHistoryNotAccessible`. | Source inspection and web search. |

## Known caveats

- Back-to-back loops of the same track stay at index 0 and are invisible to positional diffing.
- Multiple replays of the same track inside one sync interval collapse into one play.
- Quick skips cannot be filtered because `get_history()` omits play duration.
- When `browser.json` expires, background `sync` writes `sync_state.last_error`. Subsequent stats commands show a warning panel until the headers are refreshed and `ytm-stats sync` succeeds.

## Environment and commands

The `.venv` environment uses uv CPython 3.13.17, and the project requires Python 3.11 or newer. Stale paths left after renaming `ytm-stats` to `ytm-stats-cli` were repaired in `.venv/bin/*` and `.venv/lib/python3.13/site-packages/_editable_impl_ytm_stats.pth`.

`browser.json` sits in the project root, holds live session cookies, and is git-ignored. Never print or read its values.

```bash
source .venv/bin/activate
pytest -q
ytm-stats --help
ytm-stats sync
ytm-stats status
ytm-stats summary --live
```

## User rules

- Write no filler comments, speculative abstractions, or broad `try/except` blocks.
- Verify facts before claiming them.
- Ask before any state-changing Git command such as commit or push.
- Keep responses concise and use tables for comparisons.
