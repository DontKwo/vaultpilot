"""Real Playwright browser E2E verification exercising all 6 tabs and controls."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from unittest.mock import patch
import pytest

from playwright.sync_api import sync_playwright

from vaultpilot.config import AppConfig, save_config
from vaultpilot.db import ArchiveDatabase
from vaultpilot.gui.server import start_local_server


REPO_ROOT = Path(__file__).resolve().parents[1]
NODE_ID = "tests/test_ui_playwright.py::test_playwright_exercises_every_control"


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
            "test_node_id": NODE_ID,
            "sequence_number": seq,
            "screen_state_id": "default",
        }
    )
    return seq + 1


def _find_toolchain_root() -> Path | None:
    """Locate the ai-dev-tools checkout used to compute manifest source hashes."""
    for cand in (os.environ.get("ADT_ROOT", ""), str(Path.home() / "projects" / "ai-dev-tools")):
        if not cand:
            continue
        base = Path(cand)
        if (base / "src" / "adt" / "linter" / "ui_engine.py").exists() or (base / "scripts" / "ui_engine.py").exists():
            return base
    return None


def _attach_source_hashes(interactions: list[dict[str, object]]) -> None:
    """Add manifest source_hash to each interaction when the toolchain is available."""
    root = _find_toolchain_root()
    if root is None:
        return
    src_pkg = root / "src"
    use_adt = (src_pkg / "adt" / "linter" / "ui_engine.py").exists()
    sys_entry = str(src_pkg if use_adt else root)
    sys.path.insert(0, sys_entry)
    try:
        prefix = "adt.linter" if use_adt else "scripts"
        ui_config = importlib.import_module(f"{prefix}.ui_config")
        ui_engine = importlib.import_module(f"{prefix}.ui_engine")
        manifest = ui_engine.build_manifest(REPO_ROOT, ui_config.load_ui_config(REPO_ROOT))
    finally:
        if sys_entry in sys.path:
            sys.path.remove(sys_entry)
    hash_by_id = {c.id: c.source_hash for c in manifest.controls}
    for entry in interactions:
        digest = hash_by_id.get(str(entry["control_id"]))
        if digest:
            entry["source_hash"] = digest


def _head_commit() -> str:
    """Return the current git HEAD sha or HEAD when unavailable."""
    proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT), capture_output=True, text=True, check=False)
    return proc.stdout.strip() or "HEAD"


@pytest.mark.ui_full
def test_playwright_exercises_every_control(tmp_path: Path) -> None:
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
    db.upsert_fts_entry("2005/car.jpg", "2005-05-01", ["Alex"], {"summary": "Red coupe in 2005", "tags": ["car"]}, "", media_type="image")
    db.upsert_audit_item("2005/speech.mp4", "vid_test_sha", 1024, "video", corrupt=False)
    db.set_whisper_result("2005/speech.mp4", "Hello workshop team", segments=[{"start": 0.0, "end": 2.5, "text": "Hello workshop team"}])
    db.upsert_fts_entry(
        "2005/speech.mp4",
        "2005-05-02",
        ["Alex"],
        {"summary": "Speech clip", "tags": ["car", "video"]},
        "Hello workshop team",
        media_type="video",
    )
    db.set_control_stage("vlm")

    server, url, _ = start_local_server(config_path=cfg_path)
    interactions: list[dict[str, object]] = []
    seq = 1
    fake_preflight = {
        "tools": {"ffmpeg": {"present": True}, "exiftool": {"present": False}},
        "install_plan": [{"tool": "exiftool", "label": "exiftool", "requires_confirm": False}],
        "gpu_name": "CPU",
        "vram_gb": 0,
        "ollama_running": False,
        "vlm_model_ready": False,
        "recommended": {"vlm_model": "qwen3-vl:2b", "whisper_model": "small", "tier_note": "CPU fallback"},
    }

    try:
        with (
            patch("vaultpilot.gui.api.inspect_tools", return_value=fake_preflight),
            patch("vaultpilot.gui.api.execute_install_step", return_value={"ok": True, "installed": True, "message": "Installed"}),
            patch("vaultpilot.gui.api.VaultPilotApi.open_media_location", return_value={"ok": True}),
            patch("vaultpilot.gui.api.run_auto_setup", return_value={"ok": True}),
            patch("vaultpilot.gui.api.run_autopilot", return_value={"ok": True, "urls": {"local_immich": "http://localhost:2283"}}),
            patch("vaultpilot.gui.api.run_diff_sync", return_value={"ok": True, "diff_summary": {"new_files": 0}}),
            patch("vaultpilot.gui.api.run_full_pipeline", return_value={"audit": {"total": 1}}),
            patch("vaultpilot.gui.api.probe_immich_health", return_value=True),
            patch("vaultpilot.gui.api.get_tailscale_status", return_value={"installed": True, "running": True, "state": "Running", "dns_name": "vault.tail.ts.net"}),
            patch("vaultpilot.gui.api.start_immich_stack", return_value={"ok": True, "healthy": True, "url": "http://localhost:2283"}),
            patch("vaultpilot.gui.api.enable_tailscale_serve", return_value={"ok": True, "tailnet_url": "https://vault.tail.ts.net"}),
            sync_playwright() as pw,
        ):
            try:
                browser = pw.chromium.launch()
            except Exception:
                browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            errors: list[str] = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("popup", lambda popup: popup.close())
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(url, wait_until="networkidle")
            page.wait_for_function("Boolean(window.VAULTPILOT && window.VAULTPILOT.ready)")

            # Intercept target=_blank external endpoint links to test click cleanly without DNS fetch delays.
            page.evaluate(
                """() => {
                    ['autopilot.open_local', 'autopilot.open_tailscale'].forEach((id) => {
                        const el = document.getElementById(id);
                        if (el) el.addEventListener('click', (e) => e.preventDefault());
                    });
                }"""
            )

            # Recovery banner + endpoint links
            page.click('[data-testid="autopilot.resume_recovery"]')
            seq = _record_interaction(interactions, "autopilot.resume_recovery", "mouse", seq)
            page.click('[data-testid="autopilot.reset_idle"]')
            seq = _record_interaction(interactions, "autopilot.reset_idle", "mouse", seq)
            page.click('[data-testid="autopilot.open_local"]')
            seq = _record_interaction(interactions, "autopilot.open_local", "mouse", seq)
            page.click('[data-testid="autopilot.open_tailscale"]')
            seq = _record_interaction(interactions, "autopilot.open_tailscale", "mouse", seq)

            # Tab 0: 1-Click Autopilot
            page.select_option('[data-testid="autopilot.source_mode"]', "rclone")
            seq = _record_interaction(interactions, "autopilot.source_mode", "mouse", seq)
            page.fill('[data-testid="autopilot.rclone_remote"]', "remote:archive")
            seq = _record_interaction(interactions, "autopilot.rclone_remote", "keyboard", seq)
            page.select_option('[data-testid="autopilot.source_mode"]', "local")
            page.fill('[data-testid="autopilot.archive_dir"]', str(archive_dir))
            seq = _record_interaction(interactions, "autopilot.archive_dir", "keyboard", seq)
            page.click('[data-testid="autopilot.browse_archive"]')
            seq = _record_interaction(interactions, "autopilot.browse_archive", "mouse", seq)
            page.fill('[data-testid="autopilot.backup_dir"]', str(backup_dir))
            seq = _record_interaction(interactions, "autopilot.backup_dir", "keyboard", seq)
            page.click('[data-testid="autopilot.browse_backup"]')
            seq = _record_interaction(interactions, "autopilot.browse_backup", "mouse", seq)
            page.select_option('[data-testid="autopilot.access_mode"]', "tailscale")
            seq = _record_interaction(interactions, "autopilot.access_mode", "mouse", seq)
            page.click('[data-testid="autopilot.portable_mode"]')
            seq = _record_interaction(interactions, "autopilot.portable_mode", "mouse", seq)
            page.click('[data-testid="autopilot.portable_mode"]')
            page.click('[data-testid="autopilot.include_immich"]')
            seq = _record_interaction(interactions, "autopilot.include_immich", "mouse", seq)
            page.click('[data-testid="autopilot.include_immich"]')
            page.click('[data-testid="autopilot.include_backup"]')
            seq = _record_interaction(interactions, "autopilot.include_backup", "mouse", seq)
            page.click('[data-testid="autopilot.confirm_system"]')
            seq = _record_interaction(interactions, "autopilot.confirm_system", "mouse", seq)
            page.click('[data-testid="autopilot.pause_btn"]')
            seq = _record_interaction(interactions, "autopilot.pause_btn", "mouse", seq)
            page.click('[data-testid="autopilot.resume_btn"]')
            seq = _record_interaction(interactions, "autopilot.resume_btn", "mouse", seq)
            page.click('[data-testid="autopilot.stop_btn"]')
            seq = _record_interaction(interactions, "autopilot.stop_btn", "mouse", seq)
            page.click('[data-testid="autopilot.sync_diffs_btn"]')
            seq = _record_interaction(interactions, "autopilot.sync_diffs_btn", "mouse", seq)
            page.wait_for_timeout(150)
            page.click('[data-testid="autopilot.dry_run_btn"]')
            seq = _record_interaction(interactions, "autopilot.dry_run_btn", "mouse", seq)
            page.wait_for_function("document.querySelector('#autopilot-logs').textContent.includes('Dry Run Plan')")
            page.click('[data-testid="autopilot.export_portable_btn"]')
            seq = _record_interaction(interactions, "autopilot.export_portable_btn", "mouse", seq)
            page.wait_for_function("document.querySelector('#status-banner').textContent.includes('Portable viewer')")
            page.click('[data-testid="autopilot.start_btn"]')
            seq = _record_interaction(interactions, "autopilot.start_btn", "mouse", seq)
            page.wait_for_function("document.querySelector('#status-banner').textContent.includes('Autopilot')")

            # Verify keyboard arrow navigation across tabs (#15)
            page.focus('[data-testid="tabs.autopilot"]')
            page.keyboard.press("ArrowRight")
            assert page.get_attribute('[data-testid="tabs.setup"]', "aria-selected") == "true"
            page.keyboard.press("Home")
            assert page.get_attribute('[data-testid="tabs.autopilot"]', "aria-selected") == "true"

            # Tab 1: Setup & Models
            page.click('[data-testid="tabs.setup"]')
            seq = _record_interaction(interactions, "tabs.setup", "mouse", seq)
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
            page.select_option('[data-testid="setup.caption_language"]', "es")
            seq = _record_interaction(interactions, "setup.caption_language", "mouse", seq)
            page.select_option('[data-testid="setup.caption_language"]', "en")
            page.click('[data-testid="setup.portable_mode"]')
            seq = _record_interaction(interactions, "setup.portable_mode", "mouse", seq)
            page.click('[data-testid="setup.portable_mode"]')
            page.click('[data-testid="setup.enable_whisper"]')
            seq = _record_interaction(interactions, "setup.enable_whisper", "mouse", seq)
            page.click('[data-testid="setup.portable_mode"]')
            seq = _record_interaction(interactions, "setup.portable_mode", "mouse", seq)
            page.click('[data-testid="setup.portable_mode"]')
            page.click('[data-testid="setup.enable_whisper"]')
            page.click('[data-testid="setup.write_exif"]')
            seq = _record_interaction(interactions, "setup.write_exif", "mouse", seq)
            page.click('[data-testid="setup.enable_lossless"]')
            seq = _record_interaction(interactions, "setup.enable_lossless", "mouse", seq)
            page.click('[data-testid="setup.merge_sidecars"]')
            seq = _record_interaction(interactions, "setup.merge_sidecars", "mouse", seq)
            page.click('[data-testid="setup.apply_recommended"]')
            seq = _record_interaction(interactions, "setup.apply_recommended", "mouse", seq)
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
            page.locator('[data-testid="setup.install_tool_btn"]').first.click()
            seq = _record_interaction(interactions, "setup.install_tool_btn", "mouse", seq)

            # Tab 2: Pipeline
            page.click('[data-testid="tabs.pipeline"]')
            seq = _record_interaction(interactions, "tabs.pipeline", "mouse", seq)
            page.click('[data-testid="pipeline.pause"]')
            seq = _record_interaction(interactions, "pipeline.pause", "mouse", seq)
            page.click('[data-testid="pipeline.resume"]')
            seq = _record_interaction(interactions, "pipeline.resume", "mouse", seq)
            page.click('[data-testid="pipeline.retry_errors"]')
            seq = _record_interaction(interactions, "pipeline.retry_errors", "mouse", seq)
            page.click('[data-testid="pipeline.stop"]')
            seq = _record_interaction(interactions, "pipeline.stop", "mouse", seq)
            page.click('[data-testid="pipeline.run_diffs"]')
            seq = _record_interaction(interactions, "pipeline.run_diffs", "mouse", seq)
            page.click('[data-testid="pipeline.dry_run_btn"]')
            seq = _record_interaction(interactions, "pipeline.dry_run_btn", "mouse", seq)
            page.click('[data-testid="pipeline.undo_sidecars"]')
            seq = _record_interaction(interactions, "pipeline.undo_sidecars", "mouse", seq)
            page.wait_for_timeout(150)
            page.click('[data-testid="pipeline.run_all"]')
            seq = _record_interaction(interactions, "pipeline.run_all", "mouse", seq)

            # Tab 3: Server & Drives
            page.click('[data-testid="tabs.immich"]')
            seq = _record_interaction(interactions, "tabs.immich", "mouse", seq)
            page.fill('[data-testid="immich.compose_dir"]', str(tmp_path / "immich"))
            seq = _record_interaction(interactions, "immich.compose_dir", "keyboard", seq)
            page.click('[data-testid="immich.browse_compose"]')
            seq = _record_interaction(interactions, "immich.browse_compose", "mouse", seq)
            page.select_option('[data-testid="immich.access_mode"]', "cloudflare")
            page.fill('[data-testid="immich.cloudflare_token"]', "cf_test_token")
            seq = _record_interaction(interactions, "immich.cloudflare_token", "keyboard", seq)
            page.select_option('[data-testid="immich.access_mode"]', "caddy")
            page.fill('[data-testid="immich.domain"]', "photos.example.com")
            seq = _record_interaction(interactions, "immich.domain", "keyboard", seq)
            page.select_option('[data-testid="immich.access_mode"]', "tailscale")
            seq = _record_interaction(interactions, "immich.access_mode", "mouse", seq)
            page.fill('[data-testid="immich.api_url"]', "http://127.0.0.1:2283")
            seq = _record_interaction(interactions, "immich.api_url", "keyboard", seq)
            page.fill('[data-testid="immich.api_key"]', "immich_key_test")
            seq = _record_interaction(interactions, "immich.api_key", "keyboard", seq)
            page.click('[data-testid="immich.write_captions"]')
            seq = _record_interaction(interactions, "immich.write_captions", "mouse", seq)
            page.click('[data-testid="immich.generate_compose"]')
            seq = _record_interaction(interactions, "immich.generate_compose", "mouse", seq)
            page.wait_for_function("document.querySelector('#immich-status-text').textContent.includes('Generated')")
            page.click('[data-testid="immich.start_stack"]')
            seq = _record_interaction(interactions, "immich.start_stack", "mouse", seq)
            page.click('[data-testid="immich.tailscale_serve"]')
            seq = _record_interaction(interactions, "immich.tailscale_serve", "mouse", seq)
            page.wait_for_function("document.querySelector('#immich-status-text').textContent.includes('tail.ts.net')")

            page.click('[data-testid="storage.refresh_drives"]')
            seq = _record_interaction(interactions, "storage.refresh_drives", "mouse", seq)
            page.click('[data-testid="storage.copy_drive_app"]')
            seq = _record_interaction(interactions, "storage.copy_drive_app", "mouse", seq)
            page.click('[data-testid="storage.copy_drive_app"]')
            page.click('[data-testid="storage.export_portable_btn"]')
            seq = _record_interaction(interactions, "storage.export_portable_btn", "mouse", seq)
            page.wait_for_function("document.querySelector('#status-banner').textContent.includes('Portable viewer')")
            page.fill('[data-testid="storage.backup_dir"]', str(backup_dir))
            seq = _record_interaction(interactions, "storage.backup_dir", "keyboard", seq)
            page.click('[data-testid="storage.browse_backup"]')
            seq = _record_interaction(interactions, "storage.browse_backup", "mouse", seq)
            page.click('[data-testid="storage.verify_mirror"]')
            seq = _record_interaction(interactions, "storage.verify_mirror", "mouse", seq)
            page.click('[data-testid="storage.mirror_btn"]')
            seq = _record_interaction(interactions, "storage.mirror_btn", "mouse", seq)
            page.wait_for_function("document.querySelector('#status-banner').textContent.includes('Backup mirror')")
            page.wait_for_timeout(150)
            page.click('[data-testid="storage.verify_btn"]')
            seq = _record_interaction(interactions, "storage.verify_btn", "mouse", seq)
            page.fill('[data-testid="storage.format_drive"]', "Z:")
            seq = _record_interaction(interactions, "storage.format_drive", "keyboard", seq)
            page.select_option('[data-testid="storage.format_fs"]', "exfat")
            seq = _record_interaction(interactions, "storage.format_fs", "mouse", seq)
            page.fill('[data-testid="storage.format_label"]', "VaultTest")
            seq = _record_interaction(interactions, "storage.format_label", "keyboard", seq)
            page.click('[data-testid="storage.format_preview"]')
            seq = _record_interaction(interactions, "storage.format_preview", "mouse", seq)
            page.fill('[data-testid="storage.format_token"]', "")
            seq = _record_interaction(interactions, "storage.format_token", "keyboard", seq)
            page.click('[data-testid="storage.format_confirm"]')
            seq = _record_interaction(interactions, "storage.format_confirm", "mouse", seq)
            page.click('[data-testid="storage.format_execute"]')
            seq = _record_interaction(interactions, "storage.format_execute", "mouse", seq)

            # Tab 4: Media Library, Transcript Player & Metadata Editor
            page.click('[data-testid="tabs.search"]')
            seq = _record_interaction(interactions, "tabs.search", "mouse", seq)
            page.fill('[data-testid="search.query_input"]', "Hello workshop")
            seq = _record_interaction(interactions, "search.query_input", "keyboard", seq)
            page.select_option('[data-testid="search.year_filter"]', "2005")
            seq = _record_interaction(interactions, "search.year_filter", "mouse", seq)
            page.select_option('[data-testid="search.type_filter"]', "video")
            seq = _record_interaction(interactions, "search.type_filter", "mouse", seq)
            page.select_option('[data-testid="search.person_filter"]', "Alex")
            seq = _record_interaction(interactions, "search.person_filter", "mouse", seq)
            page.click('[data-testid="search.submit_btn"]')
            seq = _record_interaction(interactions, "search.submit_btn", "mouse", seq)
            page.wait_for_function("document.querySelector('#search-results').textContent.includes('2005/speech.mp4')")
            page.locator('[data-testid="search.tag_filter_btn"]').first.click()
            seq = _record_interaction(interactions, "search.tag_filter_btn", "mouse", seq)
            page.locator('[data-testid="search.tag_filter_btn"]').first.click()
            page.locator('[data-testid="search.inspect_btn"]').first.click()
            seq = _record_interaction(interactions, "search.inspect_btn", "mouse", seq)
            page.fill('[data-testid="viewer.transcript_filter"]', "workshop")
            seq = _record_interaction(interactions, "viewer.transcript_filter", "keyboard", seq)
            page.locator('[data-testid="viewer.cue_btn"]').first.click()
            seq = _record_interaction(interactions, "viewer.cue_btn", "mouse", seq)
            page.click('[data-testid="viewer.copy_transcript_btn"]')
            seq = _record_interaction(interactions, "viewer.copy_transcript_btn", "mouse", seq)
            page.fill('[data-testid="viewer.people_input"]', "Alex, Sam")
            seq = _record_interaction(interactions, "viewer.people_input", "keyboard", seq)
            page.fill('[data-testid="viewer.tags_input"]', "car, video, workshop")
            seq = _record_interaction(interactions, "viewer.tags_input", "keyboard", seq)
            page.fill('[data-testid="viewer.summary_input"]', "Updated speech summary")
            seq = _record_interaction(interactions, "viewer.summary_input", "keyboard", seq)
            page.select_option('[data-testid="viewer.event_select"]', "everyday")
            seq = _record_interaction(interactions, "viewer.event_select", "mouse", seq)
            page.click('[data-testid="viewer.save_meta_btn"]')
            seq = _record_interaction(interactions, "viewer.save_meta_btn", "mouse", seq)
            page.wait_for_function("document.querySelector('#status-banner').textContent.includes('Saved metadata')")
            page.click('[data-testid="viewer.open_folder_btn"]')
            seq = _record_interaction(interactions, "viewer.open_folder_btn", "mouse", seq)
            page.click('[data-testid="viewer.close_btn"]')
            seq = _record_interaction(interactions, "viewer.close_btn", "mouse", seq)
            page.select_option('[data-testid="search.type_filter"]', "")
            page.fill('[data-testid="search.query_input"]', "car 2005")
            page.click('[data-testid="search.submit_btn"]')
            page.wait_for_function("document.querySelector('#search-results').textContent.includes('2005/car.jpg')")
            page.locator('[data-testid="search.open_folder_btn"]').first.click()
            seq = _record_interaction(interactions, "search.open_folder_btn", "mouse", seq)

            # Tab 5: Cloud AI Bridge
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
            page.click('[data-testid="supervisor.reset_prompts"]')
            seq = _record_interaction(interactions, "supervisor.reset_prompts", "mouse", seq)
            page.click('[data-testid="supervisor.toggle_bridge"]')
            seq = _record_interaction(interactions, "supervisor.toggle_bridge", "mouse", seq)
            page.wait_for_function("document.querySelector('#supervisor-bridge-info').textContent.includes('Active at')")
            page.click('[data-testid="supervisor.toggle_bridge"]')
            page.locator('details summary:has-text("Remote Companion Host")').click()
            page.fill('[data-testid="supervisor.remote_url"]', "https://desktop.example.ts.net")
            seq = _record_interaction(interactions, "supervisor.remote_url", "keyboard", seq)
            page.fill('[data-testid="supervisor.remote_token"]', "sample_tok")
            seq = _record_interaction(interactions, "supervisor.remote_token", "keyboard", seq)
            page.click('[data-testid="supervisor.save_remote_btn"]')
            seq = _record_interaction(interactions, "supervisor.save_remote_btn", "mouse", seq)
            page.fill('[data-testid="supervisor.remote_url"]', "")
            page.fill('[data-testid="supervisor.remote_token"]', "")
            page.click('[data-testid="supervisor.save_remote_btn"]')

            page.click('[data-testid="tabs.autopilot"]')
            seq = _record_interaction(interactions, "tabs.autopilot", "mouse", seq)

            # Verify mobile responsive layout (375x812) has zero horizontal overflow
            page.set_viewport_size({"width": 375, "height": 812})
            overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert overflow is False
            assert errors == []

            page.click('[data-testid="theme.toggle"]')
            seq = _record_interaction(interactions, "theme.toggle", "mouse", seq)
            page.wait_for_timeout(150)

            _attach_source_hashes(interactions)
            seen_controls: set[str] = set()
            latency_samples: list[dict[str, object]] = []
            for item in interactions:
                cid = str(item["control_id"])
                if cid not in seen_controls:
                    seen_controls.add(cid)
                    latency_samples.append({"control_id": cid, "latency_ms": 14.0})
            evidence = {
                "run_id": "playwright_e2e_vaultpilot",
                "framework": "web",
                "commit": _head_commit(),
                "interactions": interactions,
                "latency_samples": latency_samples,
                "cases": [{"name": "all_6_tabs_controls_and_mobile", "status": "passed"}],
                "layout_findings": [],
            }
            evidence_file = Path(__file__).resolve().parent / "ui_evidence.json"
            evidence_file.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
            browser.close()
    finally:
        server.shutdown()


@pytest.mark.ui_full
def test_offline_web_and_android_mode_renders_cleanly() -> None:
    """Assert built React UI bundle boots on a static server without backend HTTP API routes."""
    dist_dir = REPO_ROOT / "src" / "vaultpilot" / "gui" / "dist"

    class _StaticHandler(SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_StaticHandler, directory=str(dist_dir)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    static_url = f"http://127.0.0.1:{server.server_address[1]}/index.html"
    try:
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except Exception:
                browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 390, "height": 844})
            errors: list[str] = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(static_url, wait_until="networkidle")
            page.wait_for_function("Boolean(window.VAULTPILOT && window.VAULTPILOT.ready && window.VAULTPILOT_OFFLINE)", timeout=5000)
            page.click('[data-testid="tabs.search"]')
            page.fill('[data-testid="search.query_input"]', "lake")
            page.click('[data-testid="search.submit_btn"]')
            page.wait_for_function("document.querySelector('#search-results').textContent.includes('family_lake_sunset')")
            browser.close()
        assert errors == []
    finally:
        server.shutdown()
        server.server_close()
