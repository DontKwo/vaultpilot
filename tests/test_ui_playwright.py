"""Real Playwright browser E2E verification generating tests/ui_evidence.json."""
import importlib
import importlib.util
import json
from pathlib import Path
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
    archive_dir.mkdir(parents=True)
    save_config(AppConfig(archive_dir=str(archive_dir), work_dir=str(work_dir), immich_dir=str(tmp_path / "immich")), cfg_path)
    db = ArchiveDatabase(work_dir)
    db.upsert_fts_entry("2005/car.jpg", "2005-05-01", ["Alex"], {"summary": "Red coupe in 2005", "tags": ["car"]}, "")

    server, url, _ = start_local_server(config_path=cfg_path)
    interactions: list[dict[str, object]] = []
    seq = 1

    try:
        with pw_mod.sync_playwright() as pw:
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
            page.fill('[data-testid="setup.work_dir"]', str(work_dir))
            seq = _record_interaction(interactions, "setup.work_dir", "keyboard", seq)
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
            page.click('[data-testid="immich.generate_compose"]')
            seq = _record_interaction(interactions, "immich.generate_compose", "mouse", seq)
            page.wait_for_function("document.querySelector('#immich-output').textContent.includes('docker-compose.yml')")
            page.click('[data-testid="immich.start_stack"]')
            seq = _record_interaction(interactions, "immich.start_stack", "mouse", seq)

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
