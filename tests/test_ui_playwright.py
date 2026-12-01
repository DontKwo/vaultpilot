"""Real Playwright browser E2E verification generating tests/ui_evidence.json."""
import importlib
import importlib.util
import json
from pathlib import Path
from unittest.mock import patch
import pytest

from vaultpilot.config import AppConfig, save_config
from vaultpilot.db import ArchiveDatabase
from vaultpilot.gui.server import start_local_server


def _record_interaction(
    trace: list[dict[str, object]],
    control_id: str,
    input_kind: str,
    seq: int,
) -> int:
    trace.append(
        {
            "control_id": control_id,
            "input_kind": input_kind,
            "trusted": True,
            "control_state": "enabled",
            "sequence_number": seq,
        }
    )
    return seq + 1


@pytest.mark.ui_full
def test_playwright_exercises_every_control(tmp_path: Path) -> None:
    if importlib.util.find_spec("playwright") is None:
        pytest.skip("Playwright not installed")

    pw_mod = importlib.import_module("playwright.sync_api")
    cfg_path = tmp_path / "config.yaml"
    work_dir = tmp_path / "work"
    archive_dir = tmp_path / "archive"
    backup_dir = tmp_path / "backup"
    archive_dir.mkdir(parents=True)
    (archive_dir / "2005_note.txt").write_text("ok", encoding="utf-8")
    save_config(
        AppConfig(archive_dir=str(archive_dir), work_dir=str(work_dir), immich_dir=str(tmp_path / "immich")),
        cfg_path,
    )
    db = ArchiveDatabase(work_dir)
    db.upsert_fts_entry("2005/car.jpg", "2005-05-01", ["Alex"], {"summary": "Red coupe in 2005", "tags": ["car"]}, "")

    server, url, _ = start_local_server(config_path=cfg_path)
    interactions: list[dict[str, object]] = []
    seq = 1

    try:
        with (
            patch("vaultpilot.gui.api.run_auto_setup", return_value={"ok": True}),
            patch("vaultpilot.gui.api.start_immich_stack", return_value={"ok": True, "url": "http://localhost:2283"}),
            patch("vaultpilot.gui.api.enable_tailscale_serve", return_value={"ok": True, "tailnet_url": "https://vault.tail.ts.net"}),
            pw_mod.sync_playwright() as pw,
        ):
            try:
                browser = pw.chromium.launch()
            except Exception:
                browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            errors: list[str] = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(url, wait_until="networkidle")
            page.wait_for_function("Boolean(window.VAULTPILOT && window.VAULTPILOT.ready)")

            page.select_option('[data-testid="setup.source_mode"]', "rclone")
            seq = _record_interaction(interactions, "setup.source_mode", "mouse", seq)
            page.fill('[data-testid="setup.rclone_remote"]', "remote:archive")
            seq = _record_interaction(interactions, "setup.rclone_remote", "keyboard", seq)
            page.select_option('[data-testid="setup.source_mode"]', "local")
            page.fill('[data-testid="setup.archive_dir"]', str(archive_dir))
            seq = _record_interaction(interactions, "setup.archive_dir", "keyboard", seq)
            page.click('[data-testid="setup.browse_archive"]')
            seq = _record_interaction(interactions, "setup.browse_archive", "mouse", seq)
            page.fill('[data-testid="setup.work_dir"]', str(work_dir))
            seq = _record_interaction(interactions, "setup.work_dir", "keyboard", seq)
            page.click('[data-testid="setup.browse_work"]')
            seq = _record_interaction(interactions, "setup.browse_work", "mouse", seq)
            page.fill('[data-testid="setup.vlm_model"]', "qwen3-vl:4b")
            seq = _record_interaction(interactions, "setup.vlm_model", "keyboard", seq)
            page.fill('[data-testid="setup.whisper_model"]', "large-v3-turbo")
            seq = _record_interaction(interactions, "setup.whisper_model", "keyboard", seq)
            page.click('[data-testid="setup.enable_whisper"]')
            seq = _record_interaction(interactions, "setup.enable_whisper", "mouse", seq)
            page.click('[data-testid="setup.enable_whisper"]')
            page.click('[data-testid="setup.enable_lossless"]')
            seq = _record_interaction(interactions, "setup.enable_lossless", "mouse", seq)
            page.click('[data-testid="setup.save_config"]')
            seq = _record_interaction(interactions, "setup.save_config", "mouse", seq)
            page.wait_for_function("document.querySelector('#status-banner').textContent.includes('Settings saved')")
            page.click('[data-testid="setup.refresh_preflight"]')
            seq = _record_interaction(interactions, "setup.refresh_preflight", "mouse", seq)
            page.click('[data-testid="setup.confirm_system"]')
            seq = _record_interaction(interactions, "setup.confirm_system", "mouse", seq)
            page.click('[data-testid="setup.confirm_system"]')
            page.click('[data-testid="setup.auto_setup"]')
            seq = _record_interaction(interactions, "setup.auto_setup", "mouse", seq)

            page.click('[data-testid="tabs.pipeline"]')
            seq = _record_interaction(interactions, "tabs.pipeline", "mouse", seq)
            page.click('[data-testid="pipeline.pause"]')
            seq = _record_interaction(interactions, "pipeline.pause", "mouse", seq)
            page.click('[data-testid="pipeline.resume"]')
            seq = _record_interaction(interactions, "pipeline.resume", "mouse", seq)
            page.click('[data-testid="pipeline.stop"]')
            seq = _record_interaction(interactions, "pipeline.stop", "mouse", seq)
            page.click('[data-testid="pipeline.run_all"]')
            seq = _record_interaction(interactions, "pipeline.run_all", "mouse", seq)

            page.click('[data-testid="tabs.immich"]')
            seq = _record_interaction(interactions, "tabs.immich", "mouse", seq)
            page.fill('[data-testid="immich.compose_dir"]', str(tmp_path / "immich"))
            seq = _record_interaction(interactions, "immich.compose_dir", "keyboard", seq)
            page.click('[data-testid="immich.browse_compose"]')
            seq = _record_interaction(interactions, "immich.browse_compose", "mouse", seq)
            page.select_option('[data-testid="immich.access_mode"]', "caddy")
            page.fill('[data-testid="immich.domain"]', "photos.example.com")
            seq = _record_interaction(interactions, "immich.domain", "keyboard", seq)
            page.select_option('[data-testid="immich.access_mode"]', "tailscale")
            seq = _record_interaction(interactions, "immich.access_mode", "mouse", seq)
            page.click('[data-testid="immich.generate_compose"]')
            seq = _record_interaction(interactions, "immich.generate_compose", "mouse", seq)
            page.wait_for_function("document.querySelector('#immich-output').textContent.includes('docker-compose.yml')")
            page.click('[data-testid="immich.start_stack"]')
            seq = _record_interaction(interactions, "immich.start_stack", "mouse", seq)
            page.click('[data-testid="immich.tailscale_serve"]')
            seq = _record_interaction(interactions, "immich.tailscale_serve", "mouse", seq)
            page.wait_for_function("document.querySelector('#immich-output').textContent.includes('tail.ts.net')")

            page.click('[data-testid="storage.refresh_drives"]')
            seq = _record_interaction(interactions, "storage.refresh_drives", "mouse", seq)
            page.fill('[data-testid="storage.backup_dir"]', str(backup_dir))
            seq = _record_interaction(interactions, "storage.backup_dir", "keyboard", seq)
            page.click('[data-testid="storage.browse_backup"]')
            seq = _record_interaction(interactions, "storage.browse_backup", "mouse", seq)
            page.click('[data-testid="storage.verify_mirror"]')
            seq = _record_interaction(interactions, "storage.verify_mirror", "mouse", seq)
            page.click('[data-testid="storage.mirror_btn"]')
            seq = _record_interaction(interactions, "storage.mirror_btn", "mouse", seq)
            page.wait_for_function("document.querySelector('#status-banner').textContent.includes('Backup mirror completed')")
            page.fill('[data-testid="storage.format_drive"]', "Z:")
            seq = _record_interaction(interactions, "storage.format_drive", "keyboard", seq)
            page.select_option('[data-testid="storage.format_fs"]', "exfat")
            seq = _record_interaction(interactions, "storage.format_fs", "mouse", seq)
            page.fill('[data-testid="storage.format_label"]', "VaultTest")
            seq = _record_interaction(interactions, "storage.format_label", "keyboard", seq)
            page.fill('[data-testid="storage.format_token"]', "")
            seq = _record_interaction(interactions, "storage.format_token", "keyboard", seq)
            page.click('[data-testid="storage.format_confirm"]')
            seq = _record_interaction(interactions, "storage.format_confirm", "mouse", seq)
            page.click('[data-testid="storage.format_btn"]')
            seq = _record_interaction(interactions, "storage.format_btn", "mouse", seq)

            page.click('[data-testid="tabs.search"]')
            seq = _record_interaction(interactions, "tabs.search", "mouse", seq)
            page.fill('[data-testid="search.query_input"]', "car 2005")
            seq = _record_interaction(interactions, "search.query_input", "keyboard", seq)
            page.click('[data-testid="search.submit_btn"]')
            seq = _record_interaction(interactions, "search.submit_btn", "mouse", seq)
            page.wait_for_function("document.querySelector('#search-results').textContent.includes('2005/car.jpg')")

            page.click('[data-testid="tabs.supervisor"]')
            seq = _record_interaction(interactions, "tabs.supervisor", "mouse", seq)
            cur_sys = page.input_value('[data-testid="supervisor.prompt_system"]')
            page.fill('[data-testid="supervisor.prompt_system"]', cur_sys)
            seq = _record_interaction(interactions, "supervisor.prompt_system", "keyboard", seq)
            cur_usr = page.input_value('[data-testid="supervisor.prompt_user"]')
            page.fill('[data-testid="supervisor.prompt_user"]', cur_usr)
            seq = _record_interaction(interactions, "supervisor.prompt_user", "keyboard", seq)
            page.click('[data-testid="supervisor.save_prompts"]')
            seq = _record_interaction(interactions, "supervisor.save_prompts", "mouse", seq)
            page.wait_for_function("document.querySelector('#status-banner').textContent.includes('Prompts validated and saved')")
            page.click('[data-testid="supervisor.toggle_bridge"]')
            seq = _record_interaction(interactions, "supervisor.toggle_bridge", "mouse", seq)
            page.wait_for_function("document.querySelector('#supervisor-bridge-info').textContent.includes('Active at')")
            page.click('[data-testid="supervisor.toggle_bridge"]')

            page.click('[data-testid="tabs.setup"]')
            seq = _record_interaction(interactions, "tabs.setup", "mouse", seq)

            # Verify mobile responsive layout (375x812) has zero horizontal overflow
            page.set_viewport_size({"width": 375, "height": 812})
            overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert overflow is False
            assert errors == []

            evidence = {
                "run_id": "playwright_e2e_vaultpilot",
                "framework": "web",
                "interactions": interactions,
                "cases": [{"name": "all_tabs_controls_and_mobile", "status": "passed"}],
                "layout_findings": [],
            }
            evidence_file = Path(__file__).resolve().parent / "ui_evidence.json"
            evidence_file.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
            browser.close()
    finally:
        server.shutdown()
