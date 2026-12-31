"""Tests for 1-command CLI autopilot, HTTP GUI bridge security, and --self-test verification."""
import json
from pathlib import Path
from unittest.mock import patch
import urllib.error
import urllib.request

import pytest

from vaultpilot.cli import main as cli_main
from vaultpilot.config import AppConfig, save_config
from vaultpilot.gui.server import run_self_test, start_local_server


def test_http_gui_bridge_serves_index_and_handles_errors(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.yaml"
    save_config(AppConfig(work_dir=str(tmp_path / "work")), cfg_path)
    server, url, api = start_local_server(config_path=cfg_path)
    token = str(getattr(api, "api_token", ""))
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            html = resp.read().decode("utf-8")
        assert "VaultPilot" in html
        assert f'content="{token}"' in html

        req = urllib.request.Request(
            f"{url}/api/get_state",
            data=json.dumps({"params": []}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-VaultPilot-Token": token},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            state = json.loads(resp.read().decode("utf-8"))
        assert "preflight" in state
        assert state["telemetry"]["privacy_boundary"] == "sanitized_telemetry_only"

        bad_req = urllib.request.Request(
            f"{url}/api/save_settings",
            data=json.dumps({"params": [{"ollama_url": "ftp://invalid"}]}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-VaultPilot-Token": token},
            method="POST",
        )
        try:
            urllib.request.urlopen(bad_req, timeout=10)
            raise AssertionError("Expected 400 on validation failure")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
            err_json = json.loads(exc.read().decode("utf-8"))
            assert err_json["ok"] is False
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


def test_cli_autopilot_one_command_and_supervisor_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cfg_path = tmp_path / "config.yaml"
    archive = tmp_path / "archive"
    archive.mkdir()
    save_config(AppConfig(archive_dir=str(archive), work_dir=str(tmp_path / "work"), enable_whisper=False), cfg_path)

    with (
        patch("vaultpilot.orchestrator.run_auto_setup", return_value={"ok": True, "install_results": []}),
        patch("vaultpilot.orchestrator.run_full_pipeline", return_value={"audit": {"total": 0}}),
    ):
        code = cli_main(["--config", str(cfg_path), "autopilot", "--archive", str(archive), "--skip-immich"])
    assert code == 0
    _ = capsys.readouterr()

    assert cli_main(["--config", str(cfg_path), "setup"]) == 0
    setup_out = json.loads(capsys.readouterr().out)
    assert "tools" in setup_out
    assert "docker_running" in setup_out

    assert cli_main(["--config", str(cfg_path), "configure", "--archive", str(archive), "--mode", "tailscale"]) == 0
    cfg_out = json.loads(capsys.readouterr().out)
    assert cfg_out["ok"] is True
    assert cfg_out["immich_access_mode"] == "tailscale"

    with patch("vaultpilot.orchestrator.run_full_pipeline", return_value={"audit": {"new_files": 2, "cached": 10}, "vlm": {"captioned": 2, "people_diffs": 1, "ok": True}, "xmp": {"xmp_written": 3}}):
        assert cli_main(["--config", str(cfg_path), "sync-diffs", "--archive", str(archive), "--redacted", "--skip-backup"]) == 0
    raw_diff_out = capsys.readouterr().out
    diff_out = json.loads(raw_diff_out[raw_diff_out.index("{") :])
    assert diff_out["diff_summary"]["new_files"] == 2
    assert diff_out["diff_summary"]["unchanged_skipped"] == 10
    assert diff_out["diff_summary"]["people_diffs"] == 1

    assert cli_main(["--config", str(cfg_path), "supervisor", "status"]) == 0
    sup_out = json.loads(capsys.readouterr().out)
    assert sup_out["privacy_boundary"] == "sanitized_telemetry_only"
