# ytm-stats-cli

Personal listening stats from your YouTube Music history, rendered in the terminal.

## Setup

Install the project in a Python 3.11 or newer virtual environment.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Authenticate (`browser.json`)

`ytm-stats-cli` uses [ytmusicapi browser authentication](https://ytmusicapi.readthedocs.io/en/stable/setup/browser.html).

1. Run `ytm-stats auth`.
2. Open https://music.youtube.com in a signed-in private or incognito window and open the DevTools Network tab.
3. Filter for `/browse` and click around until a POST request to `browse` appears.
4. Copy its request headers. In Firefox, select Copy Request Headers. In Chrome, select the raw request headers text.
5. Paste the headers into the terminal and press `Ctrl-D`. On macOS, you can also run `pbpaste | ytm-stats auth`.

`ytm-stats auth` checks the copied headers against YouTube Music before saving `browser.json` with owner-only permissions (`0600`), then runs a sync to clear any previous auth error. The file contains your session cookies, and `.gitignore` excludes it from Git. Keep it private. Copying headers from a fresh incognito window and closing that window without signing out helps the session last longer. If `ytm-stats` reports expired headers, run `ytm-stats auth` again.

## Usage

### Local play tracking

YouTube Music returns one history entry per unique track. `ytm-stats sync` snapshots your history to a local SQLite database at `~/.local/share/ytm-stats/history.db` and logs newly played tracks over time. `top-artists`, `top-songs`, `top-albums`, `recent`, and `summary` sync first when the last sync is at least 60 seconds old. When offline or when headers expire, they print a warning and show saved local data. `ytm-stats status` stays read-only so you can verify scheduled background runs.

```bash
source .venv/bin/activate
ytm-stats sync                      # First run saves baseline; later runs log new plays.
ytm-stats status                    # Database counts, listening time, last sync time, and sync health.
ytm-stats top-artists               # Top 10 artists from the local database.
ytm-stats top-songs --limit 20      # Top 20 tracks with play counts.
ytm-stats top-albums                # Top 10 albums from the local database.
ytm-stats recent -n 15              # Last 15 logged plays, oldest to newest.
ytm-stats summary -p 30d            # Last 30 days. Accepted values: 7d, 30d, 90d, all.
ytm-stats summary --since 2026-12-01 --until 2026-12-31
ytm-stats summary --json            # Print results as JSON for scripts and jq.
```

On macOS, `launchd` can run `ytm-stats sync --quiet` in the background. If `browser.json` expires during a scheduled sync, `ytm-stats` sends one macOS notification and stays quiet until a sync succeeds.

```bash
ytm-stats schedule install --interval 10
ytm-stats schedule status
ytm-stats schedule uninstall
```

### Options

Pass global options before the subcommand, and command options after it.

```bash
ytm-stats --auth ~/secrets/browser.json --db ~/data/ytm.db sync
ytm-stats summary --live            # Query YouTube Music directly and skip the local database.
```

| Flag | Scope | Default | Description |
|---|---|---|---|
| `--auth PATH` | Global | `./browser.json` | Path to `browser.json` auth headers. Also reads `YTM_STATS_AUTH`. |
| `--db PATH` | Global | `~/.local/share/ytm-stats/history.db` | Path to the local SQLite database. Also reads `YTM_STATS_DB`. |
| `-n`, `--limit INT` | `top-artists`, `top-songs`, `top-albums`, `recent`, `summary` | `10` (`15` for `recent`, `5` for `summary`) | Number of rows to show. Minimum is 1. |
| `-p`, `--period TEXT` | `top-artists`, `top-songs`, `top-albums`, `recent`, `summary` | `all` | Rolling time window: `7d`, `30d`, `90d`, or `all`. |
| `--since YYYY-MM-DD` | `top-artists`, `top-songs`, `top-albums`, `recent`, `summary` | None | Plays on or after local midnight on this date. Cannot combine with `--period` or `--live`. |
| `--until YYYY-MM-DD` | `top-artists`, `top-songs`, `top-albums`, `recent`, `summary` | None | Plays on or before the end of this local date. Cannot combine with `--period` or `--live`. |
| `--live` | `top-artists`, `top-songs`, `top-albums`, `recent`, `summary` | Off | Query YouTube Music directly and skip the local database. |
| `--no-sync` | `top-artists`, `top-songs`, `top-albums`, `recent`, `summary` | Off | Read the local database without syncing first. |
| `--json` | `top-artists`, `top-songs`, `top-albums`, `recent`, `summary`, `status` | Off | Output results as JSON. Empty results emit `[]` or zero totals. |
| `-q`, `--quiet` | `sync` | Off | Suppress output on a successful sync. |
| `--interval INT` | `schedule install` | `10` | Minutes between background syncs. Minimum is 1. |

### Data caveats

- **Tracking starts on the first sync.** The first `ytm-stats sync` saves a baseline snapshot without inserting fake timestamps for older history. Play counts accumulate from that run onward.
- **Consecutive loops and same-window replays collapse to one play.** Back-to-back loops of the same track and multiple replays inside one sync interval appear once in YouTube Music history. Because `feedbackToken` rotates on every fetch, the tool cannot detect consecutive replays.
- **Quick skips count as plays.** YouTube Music adds tracks to history shortly after playback starts without duration data, so skips cannot be filtered.
- **Live mode has no play counts.** Passing `--live` fetches about 200 unique tracks with coarse bucket labels such as `Today` and `Last week`, so `top-songs` counts are usually 1. Use the local database for `--period`, `--since`, and `--until`.
- **Listening time is an estimate.** Total listening time sums full track durations from YouTube Music metadata and does not subtract partial skips.
- **Every credited artist gets a play.** A track with several credited artists counts toward each artist in `top-artists`.

## Tests

```bash
source .venv/bin/activate
ruff check .
pytest
```
