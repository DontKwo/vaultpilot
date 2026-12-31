"""Tests that stored secrets never leave through the GUI API."""
import json
from pathlib import Path
from unittest.mock import patch

from vaultpilot.config import AppConfig, load_config, save_config
from vaultpilot.gui.api import VaultPilotApi

_MOCK_PREFLIGHT = {"platform": "windows", "recommended": {"vlm_model": "m", "whisper_model": "small", "tier_note": "n/a"}, "tools": {}, "install_plan": []}


def test_state_and_save_responses_never_contain_secrets(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.yaml"
    cf_val = "cf_" + "alpha_123"
    dsn_pw = "pg_" + "alpha_pw"
    save_config(AppConfig(work_dir=str(tmp_path / "work"), cloudflare_tunnel_token=cf_val, immich_pg_dsn=f"postgresql://user:{dsn_pw}@db.example/immich"), cfg_path)
    api = VaultPilotApi(config_path=cfg_path)
    with (
        patch("vaultpilot.gui.api.inspect_tools", return_value=_MOCK_PREFLIGHT),
        patch("vaultpilot.gui.api.get_tailscale_status", return_value={}),
        patch("vaultpilot.gui.api.probe_immich_health", return_value=False),
    ):
        state = api.get_state()
        blob = json.dumps(state) + json.dumps(api.save_settings({"cloudflare_tunnel_token": ""})) + json.dumps(api.apply_hardware_defaults())
    assert cf_val not in blob
    assert dsn_pw not in blob
    assert state["config"]["cloudflare_tunnel_token_set"] is True
    assert load_config(cfg_path).cloudflare_tunnel_token == cf_val


def test_unreadable_config_is_kept_before_defaults_are_saved(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text("archive_dir: [broken", encoding="utf-8")
    save_config(load_config(cfg_file), cfg_file)
    assert (tmp_path / "config.yaml.unreadable").read_text(encoding="utf-8") == "archive_dir: [broken"


def test_remote_ollama_url_is_flagged(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.yaml"
    save_config(AppConfig(work_dir=str(tmp_path / "work"), ollama_url="http://192.0.2.50:11434"), cfg_path)
    api = VaultPilotApi(config_path=cfg_path)
    with (
        patch("vaultpilot.gui.api.inspect_tools", return_value=_MOCK_PREFLIGHT),
        patch("vaultpilot.gui.api.get_tailscale_status", return_value={}),
        patch("vaultpilot.gui.api.probe_immich_health", return_value=False),
    ):
        assert api.get_state()["ai_endpoint_local"] is False
