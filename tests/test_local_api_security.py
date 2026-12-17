"""Table-driven tests: both loopback servers refuse cross-site and rebinding requests."""
from pathlib import Path
import urllib.error
import urllib.request

import pytest

from vaultpilot.config import AppConfig, save_config
from vaultpilot.gui.server import start_local_server
from vaultpilot.supervisor import start_supervisor_bridge

_JSON = {"Content-Type": "application/json"}


def _status(url: str, headers: dict[str, str], body: bytes | None) -> int:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return int(resp.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ({}, 200),
        ({"Origin": "https://evil.example"}, 403),
        ({"Host": "attacker-rebind.example:80"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"X-VaultPilot-Token": "wrong-token"}, 403),
        ({"Content-Type": "text/plain"}, 415),
    ],
)
def test_gui_api_accepts_only_same_origin_json(tmp_path: Path, extra: dict[str, str], expected: int) -> None:
    cfg_path = tmp_path / "config.yaml"
    save_config(AppConfig(work_dir=str(tmp_path / "work")), cfg_path)
    server, url, api = start_local_server(config_path=cfg_path)
    token_header = {"X-VaultPilot-Token": str(getattr(api, "api_token", ""))}
    try:
        headers = {**_JSON, **token_header, **extra}
        assert _status(f"{url}/api/search_archive", headers, b'{"params": ["", 5]}') == expected
        if expected == 403 and "X-VaultPilot-Token" not in extra:
            assert _status(f"{url}/", extra, None) == 403
        # Missing API token on /api/* is always refused
        assert _status(f"{url}/api/search_archive", _JSON, b'{"params": ["", 5]}') == 403
    finally:
        server.shutdown()


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ({}, 200),
        ({"Origin": "https://evil.example"}, 403),
        ({"Host": "attacker-rebind.example:80"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"Content-Type": "text/plain"}, 415),
    ],
)
def test_bridge_refuses_browser_and_foreign_host_requests(tmp_path: Path, extra: dict[str, str], expected: int) -> None:
    cfg_path = tmp_path / "config.yaml"
    save_config(AppConfig(work_dir=str(tmp_path / "work")), cfg_path)
    server, url = start_supervisor_bridge(config_path=cfg_path, host="127.0.0.1", port=0)
    try:
        assert _status(f"{url}/control", {**_JSON, **extra}, b'{"action": "pause"}') == expected
        if expected == 403:
            assert _status(f"{url}/status", extra, None) == 403
    finally:
        server.shutdown()
