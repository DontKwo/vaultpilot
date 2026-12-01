"""Tests for CLI subcommands, HTTP GUI bridge, and --self-test verification."""
import json
from pathlib import Path
import urllib.request

from vaultpilot.cli import main as cli_main
from vaultpilot.config import AppConfig, save_config
from vaultpilot.gui.server import run_self_test, start_local_server


def test_http_gui_bridge_serves_index_and_api(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.yaml"
    save_config(AppConfig(work_dir=str(tmp_path / "work")), cfg_path)
    server, url, _ = start_local_server(config_path=cfg_path)
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            html = resp.read().decode("utf-8")
        assert "VaultPilot" in html

        req = urllib.request.Request(
            f"{url}/api/get_state",
            data=json.dumps({"params": []}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            state = json.loads(resp.read().decode("utf-8"))
        assert "preflight" in state
        assert state["telemetry"]["privacy_boundary"] == "sanitized_telemetry_only"
    finally:
        server.shutdown()


def test_self_test_writes_report(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.yaml"
    out_file = tmp_path / "selftest_result.json"
    save_config(AppConfig(work_dir=str(tmp_path / "work")), cfg_path)
    code = run_self_test(config_path=cfg_path, out_path=out_file)
    assert code == 0
    report = json.loads(out_file.read_text(encoding="utf-8"))
    assert report["ready"] is True
    assert report["findings"] == []


def test_cli_supervisor_and_setup_json(tmp_path: Path, capsys) -> None:
    cfg_path = tmp_path / "config.yaml"
    save_config(AppConfig(work_dir=str(tmp_path / "work")), cfg_path)
    assert cli_main(["--config", str(cfg_path), "setup"]) == 0
    setup_out = json.loads(capsys.readouterr().out)
    assert "tools" in setup_out

    assert cli_main(["--config", str(cfg_path), "supervisor", "status"]) == 0
    sup_out = json.loads(capsys.readouterr().out)
    assert sup_out["privacy_boundary"] == "sanitized_telemetry_only"
