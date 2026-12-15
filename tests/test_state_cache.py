"""Tests for the cached environment probe behind get_state."""
from pathlib import Path
from unittest.mock import patch

from vaultpilot.config import AppConfig, save_config
from vaultpilot.gui.api import VaultPilotApi

_FAKE_PREFLIGHT = {"platform": "windows", "recommended": {"vlm_model": "qwen3-vl:4b", "whisper_model": "small", "tier_note": "n/a"}, "tools": {}, "install_plan": []}


def test_get_state_probes_environment_once_until_settings_change(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.yaml"
    save_config(AppConfig(work_dir=str(tmp_path / "work")), cfg_path)
    api = VaultPilotApi(config_path=cfg_path)
    with (
        patch("vaultpilot.gui.api.inspect_tools", return_value=_FAKE_PREFLIGHT) as probe,
        patch("vaultpilot.gui.api.get_tailscale_status", return_value={}),
        patch("vaultpilot.gui.api.probe_immich_health", return_value=False),
    ):
        for _ in range(5):
            state = api.get_state()
        assert probe.call_count == 1
        assert state["preflight"]["platform"] == "windows"
        api.save_settings({"vlm_model": "qwen3-vl:8b"})
        api.get_state()
        assert probe.call_count == 2
