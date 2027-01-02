import json
import os
import tempfile
from pathlib import Path
from typing import Any

import requests
import ytmusicapi
from ytmusicapi import YTMusic
from ytmusicapi.auth.types import AuthType
from ytmusicapi.exceptions import YTMusicError, YTMusicServerError, YTMusicUserError

History = list[dict[str, Any]]

BROWSER_HEADERS = {"cookie", "authorization"}

AUTH_HINT = "Run `ytm-stats auth` to refresh browser.json from a signed-in music.youtube.com session."


class ClientError(Exception):
    pass


class AuthError(ClientError):
    pass


def client_from_headers(headers: object, source: str) -> YTMusic:
    if not isinstance(headers, dict) or not BROWSER_HEADERS <= {key.lower() for key in headers}:
        raise AuthError(f"{source} is missing browser session headers (cookie, authorization).")
    try:
        client = YTMusic(headers)
    except YTMusicUserError as exc:
        raise AuthError(f"{source} is not usable: {exc}") from exc
    if client.auth_type != AuthType.BROWSER:
        raise AuthError(f"{source} does not contain browser session headers.")
    return client


def load_client(auth_path: Path) -> YTMusic:
    if not auth_path.is_file():
        raise AuthError(f"Auth file not found: {auth_path}")
    try:
        headers = json.loads(auth_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise AuthError(f"Auth file is not valid JSON: {auth_path}") from exc
    return client_from_headers(headers, f"Auth file {auth_path}")


def parse_browser_headers(headers_raw: str) -> tuple[dict[str, Any], YTMusic]:
    if not headers_raw.strip():
        raise AuthError("No request headers received.")
    try:
        parsed_json = ytmusicapi.setup(filepath=None, headers_raw=headers_raw)
    except YTMusicError as exc:
        raise AuthError(f"Could not parse browser headers: {exc}") from exc
    headers = json.loads(parsed_json)
    client = client_from_headers(headers, "Pasted input")
    return headers, client


def write_auth_headers(auth_path: Path, headers: dict[str, Any]) -> None:
    auth_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(headers, ensure_ascii=True, indent=4, sort_keys=True)
    fd, tmp_name = tempfile.mkstemp(dir=auth_path.parent, prefix=".browser-", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, auth_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def fetch_history(client: YTMusic) -> History:
    try:
        return client.get_history()
    except YTMusicServerError as exc:
        # Signed-out sessions return HTTP 200 with a "Sign in" message and no notifier title,
        # so ytmusicapi raises with error arg None.
        if (exc.args and exc.args[0] is None) or any(code in str(exc) for code in ("HTTP 401", "HTTP 403")):
            raise AuthError(
                "YouTube Music treated the request as signed out; the session headers have likely expired."
            ) from exc
        raise ClientError(f"YouTube Music returned an error: {exc}") from exc
    except KeyError as exc:
        raise ClientError("Unexpected history layout from YouTube Music; try upgrading ytmusicapi.") from exc
    except requests.RequestException as exc:
        raise ClientError(f"Could not reach YouTube Music: {exc}") from exc
    except ValueError as exc:
        raise ClientError("YouTube Music returned a non-JSON response (proxy, captive portal, or outage?).") from exc
