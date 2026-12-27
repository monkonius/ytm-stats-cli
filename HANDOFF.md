# ytm-stats — Session Handoff

_Last updated: 2026-12-27_

**In one line:** a working Typer + Rich CLI that reads YouTube Music history through `ytmusicapi`. `top-songs` is close to useless because YouTube Music's history keeps one entry per track. **The next step is waiting on a user decision** about how to get real play counts (see [Open decision](#open-decision-blocking)).

## Current state

| Area | Status |
|---|---|
| Scaffold (`pyproject.toml`, `src/` layout, `.gitignore`, `README.md`) | Done |
| `client.py`, `analytics.py`, `display.py`, `cli.py` | Done, tested against the live account |
| `tests/test_analytics.py` (9 tests, mocked `get_history()` payloads) | Passing |
| `ytm-stats --help` entrypoint | Working |
| Git | **No repo initialized.** The user requires explicit confirmation before any state-changing git command. |

### Files
- `src/ytm_stats/cli.py`: Typer app. The global `--auth` option (default `./browser.json`) is stored in `ctx.obj` and must come **before** the subcommand. Commands: `top-artists` (default `--limit` 10), `top-songs` (10), `recent` (15), `summary` (5). `-n` is short for `--limit`, minimum 1. Every command loads history through `_history()`, which turns `AuthError`/`ClientError` into a Rich error panel and exit code 1. Empty history prints a notice and exits 0.
- `src/ytm_stats/client.py`: `load_client(Path) -> YTMusic` and `fetch_history(YTMusic) -> History`. Exceptions: `ClientError`, plus `AuthError(ClientError)`, which adds the `AUTH_HINT` telling the user to run `ytmusicapi browser`.
- `src/ytm_stats/analytics.py`: pure functions over `Mapping` entries: `top_artists`, `top_songs`, `recent_tracks`. They return frozen dataclasses `ArtistCount`, `SongCount`, `Track`.
- `src/ytm_stats/display.py`: Rich tables (`artists_table`, `songs_table`, `recent_table`), `summary_view` (a `Columns` layout that stacks the tables when the terminal is narrow), and `error_panel`.

### Behavior decisions already made
- **`recent`** takes the N latest entries and shows them **oldest → newest**, reading the user's "chronological order" literally. The user hasn't objected; reversing it is a one-line change in `recent_tracks`.
- **Multi-artist tracks** count toward each artist. Duplicate or empty artist names within one entry are ignored.
- **Ties** keep most-recent-first order (`Counter.most_common` is stable).
- **`top_songs` grouping** uses `videoId`, falling back to `(title, artist)` when it's missing.
- **All user-supplied strings go into `rich.text.Text`**, so titles like `[Official Video]` aren't parsed as Rich markup.
- **`pretty_exceptions_show_locals=False`** on the Typer app, because locals include the cookie headers.

## Verified facts (don't re-research)

| Fact | How verified |
|---|---|
| `ytmusicapi` 1.12.5 `get_history()` entries have the keys `videoId`, `title`, `artists` (list of `{name, id}` or `None`), `album` (`{name, id}` or `None`), `duration`, `played` (a bucket label), and `feedbackToken` | Read the installed source (`mixins/library.py`, `parsers/playlists.py`) |
| History has **no timestamps**, only labels such as `Today`, `Last week`, `December 2026` | Live call |
| **History has one entry per track:** the live call returned 200 entries and 200 unique `videoId`s | Live call on the user's account |
| **A signed-out or expired session returns HTTP 200** with a "Sign in to view your history" `messageRenderer`. `get_history()` then raises `YTMusicServerError(None)`, which `fetch_history` treats as `AuthError` | Live call with fake headers |
| A non-JSON reply (for example from a proxy) raises `JSONDecodeError`, because ytmusicapi calls `json.loads` before checking the status code. Treated as `ClientError` | Seen in the sandbox |
| Browser auth needs both `cookie` and `authorization` (containing `SAPISIDHASH`). Without `authorization`, ytmusicapi falls back to OAuth and gives a confusing error, which is why `load_client` checks for both headers itself | Read source (`auth/auth_parse.py`); checked the user's `browser.json` key names only |
| `ytmusicapi` has **no** play-count or Recap endpoint | Searched the installed source |
| YouTube Data API v3 watch history (`HL`) returns `403 watchHistoryNotAccessible` | Web search |

## Open decision (blocking)

The user said `top-songs` is useless as it stands and asked for alternatives. The options below were presented; **the user hasn't chosen one yet. Ask before implementing.**

1. **Google Takeout import (recommended).** Add a `--takeout PATH` source using `watch-history.json`, which has one entry per play with an ISO `time`. This is the only official source with exact counts and past history.
2. **Local snapshots.** A `ytm-stats sync` command saves history to a local file such as SQLite and counts replays by watching tracks move back to the top. It only counts from the first sync, and replays of the same track between two syncs count once.
3. **Last.fm scrobbling.** Accurate, but only from setup onward, and it depends on a third-party service.
4. **Remove the `Plays` column from `top-songs`** as a stopgap.

Rejected: scraping myactivity.google.com (no API, fragile, likely against Google's terms).

### If Takeout is chosen: plan
1. **Get a real export from the user first.** At takeout.google.com, select only **YouTube and YouTube Music** → history only → **JSON** format. Inspect the real file **before** writing the parser.
2. **Unverified, so confirm against the real file:**
   - Which field tells YouTube Music plays apart from regular YouTube videos (`header` vs `products`, and their values). Web sources disagree.
   - Whether repeat plays really appear as separate entries.
   - How deleted or private items and ads appear (`subtitles` is missing or empty?).
   - Whether `title` always starts with `"Watched "`.
3. **Expected entry shape** (unverified): `{"header", "title": "Watched …", "titleUrl": "https://www.youtube.com/watch?v=ID", "subtitles": [{"name": "Artist - Topic", "url"}], "time": "ISO-8601Z", "products": [...]}`.
4. **Suggested design:**
   - A new `src/ytm_stats/takeout.py` that loads the file and normalizes entries into the same mapping shape `analytics.py` already uses (`videoId`, `title`, `artists`, `played`). That lets `top_artists` and `top_songs` work unchanged.
   - Strip the `" - Topic"` suffix from artist names.
   - Add `--takeout PATH` as a global option in the `cli.py` callback, and consider `--since YYYY-MM-DD`.
   - Keep `ytmusicapi` as the default source and for `recent`.
5. **Tests:** fixture-based tests for the parser and normalizer in `tests/test_takeout.py`. No network.
6. **Update `README.md`:** the "Data caveats" section and the Takeout export steps.

## Environment and commands

- **venv:** `.venv`, created by `uv` with **CPython 3.13.17** (the project requires Python ≥ 3.11). Installed with `uv pip install --python .venv/bin/python -e ".[dev]"`.
- **Network:** PyPI and YouTube calls are blocked in the agent sandbox and need sandbox bypass (user approval). Tests and `--help` run fully sandboxed.
- **`browser.json`:** in the project root, belongs to the user, and contains live session cookies. **Never print or read its values.** Checking key names is fine. It's git-ignored.

```bash
.venv/bin/pytest -q                     # 9 passed
.venv/bin/ytm-stats --help
.venv/bin/ytm-stats summary             # live, needs network
.venv/bin/ytm-stats --auth missing.json summary; echo $?   # error panel, exit 1
```

## User rules to respect
- **No filler comments, no speculative abstractions, no broad `try/except`.** Comment only to explain a non-obvious *why*.
- **Verify before claiming.** Inspect the installed source or official docs, and cite sources.
- **Ask before any state-changing git command** (commit, push, and so on).
- **Keep responses concise**, and use tables for comparisons.
