# ytm-stats

Personal listening stats from your YouTube Music history, rendered in the terminal.

## Setup

Requires Python 3.11+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Authenticate (`browser.json`)

`ytm-stats` uses [ytmusicapi browser authentication](https://ytmusicapi.readthedocs.io/en/stable/setup/browser.html):

1. Open https://music.youtube.com in a signed-in browser and open DevTools → **Network**.
2. Filter for `/browse`, click around until a POST request to `browse` appears.
3. Copy its **request headers** (Firefox: *Copy Request Headers*; Chrome: select the raw request headers text).
4. Run the following command, paste the headers, then press `Ctrl-D`:

   ```bash
   ytmusicapi browser
   ```

This writes `browser.json` to the current directory. It contains your session cookies — keep it private (it is git-ignored). Sessions expire; if `ytm-stats` reports expired headers, repeat these steps.

## Usage

```bash
ytm-stats top-artists               # top 10 artists
ytm-stats top-songs --limit 20      # top 20 tracks
ytm-stats recent -n 15              # last 15 plays, oldest → newest
ytm-stats summary                   # top 5 artists and songs side by side
ytm-stats --auth ~/secrets/browser.json summary
```

`--auth` is a global option and must come **before** the subcommand. It defaults to `./browser.json`.

### Data caveats

- Stats cover only what one `get_history()` call returns: the latest ~200 history entries, labelled with buckets like *Today*, *Last week*, or *December 2026*. There are no exact timestamps.
- YouTube Music keeps **one history entry per track** (its latest play). A live check with ytmusicapi 1.12.5 returned 200 entries and 200 unique tracks. So:
  - `top-artists` counts how many distinct recent tracks each artist has.
  - `top-songs` counts are usually all `1`, which leaves the list in most-recent-first order.
- A track with several artists counts toward each of them in `top-artists`.

## Tests

```bash
pytest
```
