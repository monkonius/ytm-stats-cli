import json
import stat

import pytest

from ytm_stats.client import AuthError, parse_browser_headers, write_auth_headers

VALID_HEADERS = "\n".join(
    [
        "cookie: __Secure-3PAPISID=abc123; SID=def456",
        "authorization: SAPISIDHASH 1700000000_0123456789abcdef",
        "x-goog-authuser: 0",
    ]
)


def test_parse_browser_headers_accepts_valid_headers():
    headers, client = parse_browser_headers(VALID_HEADERS)
    assert headers["x-goog-authuser"] == "0"
    assert "cookie" in headers
    assert "authorization" in headers
    assert client.sapisid == "abc123"


def test_parse_browser_headers_rejects_empty_and_missing_authorization():
    with pytest.raises(AuthError, match="No request headers received."):
        parse_browser_headers("   \n  ")

    missing_auth = "\n".join(
        [
            "cookie: __Secure-3PAPISID=abc123",
            "x-goog-authuser: 0",
        ]
    )
    with pytest.raises(AuthError, match="Pasted input is missing browser session headers"):
        parse_browser_headers(missing_auth)


def test_write_auth_headers_writes_json_with_0600_mode(tmp_path):
    auth_path = tmp_path / "nested" / "browser.json"
    headers = {"cookie": "c=1", "authorization": "SAPISIDHASH 1_a"}
    write_auth_headers(auth_path, headers)

    assert json.loads(auth_path.read_text(encoding="utf-8")) == headers
    assert stat.S_IMODE(auth_path.stat().st_mode) == 0o600
