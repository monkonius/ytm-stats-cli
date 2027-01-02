import os
import plistlib
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LAUNCHD_LABEL = "com.ytm-stats.sync"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
DEFAULT_LOG_PATH = Path.home() / ".local" / "share" / "ytm-stats" / "sync.log"


class ScheduleError(Exception):
    pass


@dataclass(frozen=True)
class ScheduleInfo:
    installed: bool
    loaded: bool
    plist_path: Path
    interval_minutes: int | None
    log_path: Path | None


def build_plist(
    auth_path: Path,
    db_path: Path,
    interval_minutes: int,
    log_path: Path,
) -> dict[str, Any]:
    return {
        "Label": LAUNCHD_LABEL,
        "ProgramArguments": [
            sys.executable,
            "-m",
            "ytm_stats",
            "--auth",
            str(auth_path.resolve()),
            "--db",
            str(db_path.resolve()),
            "sync",
            "--quiet",
        ],
        "StartInterval": interval_minutes * 60,
        "RunAtLoad": True,
        "StandardOutPath": str(log_path.resolve()),
        "StandardErrorPath": str(log_path.resolve()),
    }


def _gui_domain() -> str:
    return f"gui/{os.getuid()}"


def _ensure_macos() -> None:
    if sys.platform != "darwin":
        raise ScheduleError("Background scheduling via launchd is only supported on macOS.")


def install_schedule(
    auth_path: Path,
    db_path: Path,
    interval_minutes: int = 10,
    log_path: Path = DEFAULT_LOG_PATH,
    plist_path: Path = PLIST_PATH,
) -> Path:
    _ensure_macos()
    if not auth_path.is_file():
        raise ScheduleError(f"Auth file not found: {auth_path}")
    if interval_minutes < 1:
        raise ScheduleError("Interval must be at least 1 minute.")

    log_path.parent.mkdir(parents=True, exist_ok=True)
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    payload = build_plist(auth_path, db_path, interval_minutes, log_path)
    plist_path.write_bytes(plistlib.dumps(payload))

    domain = _gui_domain()
    subprocess.run(["launchctl", "bootout", domain, str(plist_path)], check=False, capture_output=True)
    result = subprocess.run(
        ["launchctl", "bootstrap", domain, str(plist_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
        raise ScheduleError(f"Failed to load launchd agent: {detail}")
    return plist_path


def uninstall_schedule(plist_path: Path = PLIST_PATH) -> bool:
    _ensure_macos()
    existed = plist_path.exists()
    subprocess.run(["launchctl", "bootout", _gui_domain(), str(plist_path)], check=False, capture_output=True)
    if existed:
        plist_path.unlink()
    return existed


def schedule_status(plist_path: Path = PLIST_PATH) -> ScheduleInfo:
    _ensure_macos()
    installed = plist_path.is_file()
    interval_minutes: int | None = None
    log_path: Path | None = None
    if installed:
        data = plistlib.loads(plist_path.read_bytes())
        start_interval = data.get("StartInterval")
        if isinstance(start_interval, int):
            interval_minutes = start_interval // 60
        std_out = data.get("StandardOutPath")
        if isinstance(std_out, str):
            log_path = Path(std_out)

    loaded = (
        subprocess.run(
            ["launchctl", "print", f"{_gui_domain()}/{LAUNCHD_LABEL}"],
            check=False,
            capture_output=True,
        ).returncode
        == 0
    )
    return ScheduleInfo(
        installed=installed,
        loaded=loaded,
        plist_path=plist_path,
        interval_minutes=interval_minutes,
        log_path=log_path,
    )


def notify_auth_expired(message: str, title: str = "ytm-stats") -> bool:
    if sys.platform != "darwin":
        return False
    try:
        result = subprocess.run(
            [
                "osascript",
                "-e",
                "on run argv",
                "-e",
                "display notification (item 1 of argv) with title (item 2 of argv)",
                "-e",
                "end run",
                "--",
                message,
                title,
            ],
            check=False,
            capture_output=True,
        )
    except OSError:
        return False
    return result.returncode == 0
