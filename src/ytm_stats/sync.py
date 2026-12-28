from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ytm_stats.analytics import Entry, artist_label, title_of
from ytm_stats.client import ClientError, History, fetch_history, load_client
from ytm_stats.store import PlayStore, sync_lock

AUTO_SYNC_COOLDOWN_SECONDS = 60


@dataclass(frozen=True)
class DiffResult:
    new_entries: list[Entry]
    snapshot: list[str]
    seeded: bool
    anchor_lost: bool


@dataclass(frozen=True)
class SyncSummary:
    recorded: int
    seeded: bool
    anchor_lost: bool
    total_history: int
    synced_at: str


def track_key(entry: Entry) -> str:
    video_id = entry.get("videoId")
    if video_id:
        return f"vid:{video_id}"
    return f"meta:{title_of(entry)}\x00{artist_label(entry)}"


def is_sync_stale(
    synced_at: str | None,
    now: datetime | None = None,
    cooldown_seconds: int = AUTO_SYNC_COOLDOWN_SECONDS,
) -> bool:
    if not synced_at:
        return True
    last = datetime.fromisoformat(synced_at)
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    current = (now or datetime.now(UTC)).astimezone(UTC)
    return (current - last.astimezone(UTC)).total_seconds() >= cooldown_seconds


def diff_history(
    previous_keys: list[str],
    current_history: list[Entry],
    anchor_size: int = 3,
) -> DiffResult:
    if not current_history:
        return DiffResult([], list(previous_keys), seeded=False, anchor_lost=False)

    current_keys = [track_key(entry) for entry in current_history]
    if not previous_keys:
        return DiffResult([], current_keys, seeded=True, anchor_lost=False)

    prev_pos: dict[str, int] = {}
    for idx, key in enumerate(previous_keys):
        prev_pos.setdefault(key, idx)

    mapped = [prev_pos.get(key) for key in current_keys]
    n_prev = len(previous_keys)
    n_curr = len(current_keys)

    # Track the smallest previous index below each position so replayed tracks
    # cannot match as the unmoved tail.
    suffix_min: list[int | None] = [None] * n_curr
    running_min: int | None = None
    for i in range(n_curr - 1, -1, -1):
        pos = mapped[i]
        if pos is not None and (running_min is None or pos < running_min):
            running_min = pos
        suffix_min[i] = running_min

    for k in range(n_curr):
        remaining = n_curr - k
        required = min(anchor_size, n_prev, remaining)
        # Prevent a stray single-track match deep in history from acting as an anchor.
        if n_prev >= anchor_size and remaining < anchor_size:
            head_pos = mapped[k]
            if head_pos is None or head_pos >= anchor_size:
                continue
        valid = True
        for idx in range(k, k + required):
            pos = mapped[idx]
            if pos is None:
                valid = False
                break
            if idx + 1 < n_curr:
                min_after = suffix_min[idx + 1]
                if min_after is not None and pos >= min_after:
                    valid = False
                    break
        if valid:
            # Store oldest to newest so row ids follow chronological order.
            return DiffResult(
                new_entries=list(reversed(current_history[:k])),
                snapshot=current_keys,
                seeded=False,
                anchor_lost=False,
            )

    return DiffResult([], current_keys, seeded=False, anchor_lost=True)


def sync_once(
    auth_path: Path,
    db_path: Path,
    fetcher: Callable[[Path], History] | None = None,
    now: datetime | None = None,
) -> SyncSummary:
    timestamp = (now or datetime.now(UTC)).astimezone(UTC).isoformat()
    load_history = fetcher or (lambda path: fetch_history(load_client(path)))

    with sync_lock(db_path):
        store = PlayStore(db_path)
        store.initialize()
        try:
            history = load_history(auth_path)
        except ClientError as exc:
            store.record_sync_error(str(exc), timestamp)
            raise

        state = store.get_sync_state()
        previous_keys = state.snapshot if state is not None else []
        diff = diff_history(previous_keys, history)
        recorded = store.save_sync_result(diff.new_entries, diff.snapshot, timestamp)
        return SyncSummary(
            recorded=recorded,
            seeded=diff.seeded,
            anchor_lost=diff.anchor_lost,
            total_history=len(history),
            synced_at=timestamp,
        )
