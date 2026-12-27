import json
from pathlib import Path
from typing import Any

import requests
from ytmusicapi import YTMusic
from ytmusicapi.auth.types import AuthType
from ytmusicapi.exceptions import YTMusicServerError, YTMusicUserError

History = list[dict[str, Any]]

BROWSER_HEADERS = {"cookie", "authorization"}

AUTH_HINT = (
    "Run `ytmusicapi browser` and paste the request headers from a signed-in "
    "music.youtube.com session to generate a fresh browser.json."
)


class ClientError(Exception):
    pass


class AuthError(ClientError):
    pass


def load_client(auth_path: Path) -> YTMusic:
    if not auth_path.is_file():
        raise AuthError(f"Auth file not found: {auth_path}")
    try:
        headers = json.loads(auth_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise AuthError(f"Auth file is not valid JSON: {auth_path}") from exc
    if not isinstance(headers, dict) or not BROWSER_HEADERS <= {key.lower() for key in headers}:
        raise AuthError(f"Auth file {auth_path} is missing browser session headers (cookie, authorization).")
    try:
        client = YTMusic(headers)
    except YTMusicUserError as exc:
        raise AuthError(f"Auth file {auth_path} is not usable: {exc}") from exc
    if client.auth_type != AuthType.BROWSER:
        raise AuthError(f"Auth file {auth_path} does not contain browser session headers.")
    return client


def fetch_history(client: YTMusic) -> History:
    try:
        return client.get_history()
    except YTMusicServerError as exc:
        # A signed-out session gets HTTP 200 with a "Sign in" message that has no notifier title, so the error arg is None.
        if (exc.args and exc.args[0] is None) or any(code in str(exc) for code in ("HTTP 401", "HTTP 403")):
            raise AuthError("YouTube Music treated the request as signed out; the session headers have likely expired.") from exc
        raise ClientError(f"YouTube Music returned an error: {exc}") from exc
    except KeyError as exc:
        raise ClientError("Unexpected history layout from YouTube Music; try upgrading ytmusicapi.") from exc
    except requests.RequestException as exc:
        raise ClientError(f"Could not reach YouTube Music: {exc}") from exc
    except ValueError as exc:
        raise ClientError("YouTube Music returned a non-JSON response (proxy, captive portal, or outage?).") from exc
