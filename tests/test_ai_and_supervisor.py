"""Tests for preflight recommendations, frozen pip guard, Ollama JSON fallback, and HTTP airgap bridge."""
import json
from pathlib import Path
from unittest.mock import patch
import urllib.error
import urllib.parse
import urllib.request
from PIL import Image

from vaultpilot.ai_ops import ensure_ollama_model, parse_vlm_json_object, run_stage4_vlm
from vaultpilot.config import AppConfig, save_config
from vaultpilot.db import ArchiveDatabase
from vaultpilot.media_ops import run_stage0_audit, run_stage1_dates
from vaultpilot.preflight import _whisper_install_cmd, build_install_plan, execute_install_step, recommend_models, run_auto_setup
from vaultpilot.storage import mirror_archive_backup
from vaultpilot.supervisor import apply_control_action, get_sanitized_status, start_supervisor_bridge


def test_model_recommendations_by_vram() -> None:
    assert recommend_models(8.0)["vlm_model"] == "qwen3-vl:4b"
    assert recommend_models(16.0)["vlm_model"] == "qwen3-vl:8b"
    assert recommend_models(4.0)["vlm_model"] == "qwen2.5vl:3b"
    assert recommend_models(0.0)["vlm_model"] == "qwen3-vl:2b"


def test_frozen_binary_never_invokes_self_pip_and_install_guard() -> None:
    tools = {"docker": {"present": False, "path": ""}, "ffmpeg": {"present": True, "path": "/usr/bin/ffmpeg"}}
    plan = build_install_plan(tools, os_name="windows", include_whisper=False)
    assert len(plan) == 1
    assert plan[0]["requires_confirm"] is True
    blocked = execute_install_step(plan[0], confirmed=False)
    assert blocked["ok"] is False

    with patch("sys.frozen", True, create=True), patch("sys.executable", "VaultPilot.exe"):
        cmd = _whisper_install_cmd()
        if cmd:
            assert cmd[0] != "VaultPilot.exe"


def test_parse_vlm_json_fenced_and_circuit_breaker(tmp_path: Path) -> None:
    fenced = '```json\n{"summary": "Car in yard", "tags": ["car"]}\n```'
    assert parse_vlm_json_object(fenced)["summary"] == "Car in yard"

    archive = tmp_path / "MediaArchive"
    work = tmp_path / "work"
    archive.mkdir(parents=True)
    for i in range(3):
        Image.new("RGB", (32, 32), color=(i * 40, 80, 120)).save(archive / f"p_{i}.jpg", format="JPEG")
    cfg = AppConfig(archive_dir=str(archive), work_dir=str(work))
    db = ArchiveDatabase(work)
    run_stage0_audit(archive, db, work)

    with (
        patch("vaultpilot.ai_ops.ensure_ollama_model", return_value={"ok": False, "message": "Ollama offline"}),
        patch("vaultpilot.ai_ops.call_ollama_vlm", side_effect=ConnectionRefusedError("offline")),
    ):
        res = run_stage4_vlm(cfg, archive, db)
        assert res["ok"] is False
        assert res["captioned"] == 0


def test_supervisor_strictly_redacts_paths_names_and_text(tmp_path: Path) -> None:
    archive = tmp_path / "MediaArchive"
    work = tmp_path / "work"
    (archive / "2004").mkdir(parents=True)
    photo = archive / "2004" / "PrivatePhotoName_2004.jpg"
    Image.new("RGB", (48, 48), color=(30, 120, 200)).save(photo, format="JPEG")

    cfg = AppConfig(archive_dir=str(archive), work_dir=str(work))
    save_config(cfg, tmp_path / "config.yaml")
    db = ArchiveDatabase(work)
    run_stage0_audit(archive, db, work)
    run_stage1_dates(archive, db, write_exif=False)

    fake_vlm = {
        "summary": "Sam and Alex in the blue truck",
        "detailed_description": "Sunny yard with SecretStreetAddress sign",
        "ocr_text": ["PrivatePlate999"],
        "tags": ["truck", "yard"],
        "setting": "outdoor",
        "event_type": "everyday",
    }
    with (
        patch("vaultpilot.ai_ops.ensure_ollama_model", return_value={"ok": True, "already_present": True}),
        patch("vaultpilot.ai_ops.call_ollama_vlm", return_value=fake_vlm),
    ):
        res = run_stage4_vlm(cfg, archive, db, people_map={"2004/PrivatePhotoName_2004.jpg": ["Sam", "Alex"]})
    assert res["captioned"] == 1

    telemetry = get_sanitized_status(cfg)
    serialized = json.dumps(telemetry)
    assert "PrivatePhotoName" not in serialized
    assert "Sam" not in serialized
    assert "Alex" not in serialized
    assert "PrivatePlate999" not in serialized
    assert "SecretStreetAddress" not in serialized
    assert telemetry["counts"]["captioned"] == 1
    assert telemetry["privacy_boundary"] == "sanitized_telemetry_only"


def test_supervisor_control_and_http_bridge_security(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.yaml"
    work = tmp_path / "work"
    archive = tmp_path / "archive"
    archive.mkdir()
    cfg = AppConfig(archive_dir=str(archive), work_dir=str(work))
    save_config(cfg, cfg_path)

    assert apply_control_action(cfg, "pause")["paused"] == 1
    assert apply_control_action(cfg, "resume")["paused"] == 0
    assert apply_control_action(cfg, "stop")["stop_requested"] == 1
    assert "cleared_errors" in apply_control_action(cfg, "retry_errors")

    srv, url = start_supervisor_bridge(config_path=cfg_path, host="127.0.0.1", port=0)
    try:
        with urllib.request.urlopen(f"{url}/health", timeout=5) as resp:
            assert json.loads(resp.read().decode("utf-8"))["privacy_boundary"] == "sanitized_telemetry_only"
        with urllib.request.urlopen(f"{url}/status", timeout=5) as resp:
            assert "counts" in json.loads(resp.read().decode("utf-8"))

        bad_req = urllib.request.Request(
            f"{url}/prompts",
            data=b"{bad json",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(bad_req, timeout=5)
            raise AssertionError("Expected 400 JSON error")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400

        try:
            urllib.request.urlopen(f"{url}/search", timeout=5)
            raise AssertionError("Expected 403 error on non-supervisor route")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
    finally:
        srv.shutdown()


def test_auto_setup_reports_action_required_and_redacted_mirror(tmp_path: Path) -> None:
    cfg = AppConfig(archive_dir=str(tmp_path / "src"), work_dir=str(tmp_path / "work"), enable_whisper=False)
    mock_report = {
        "platform": "windows",
        "gpu_name": "NVIDIA GeForce RTX 3060 Ti",
        "vram_gb": 8.0,
        "recommended": recommend_models(8.0),
        "tools": {"docker": {"present": False, "path": ""}, "ollama": {"present": True, "path": "ollama"}},
        "optional_tools": {"jpegtran": False},
        "docker_running": False,
        "tailscale_status": {"installed": True, "running": False, "auth_url": "https://login.tailscale.com/a/example"},
        "ollama_running": True,
        "ollama_models": ["qwen3-vl:4b"],
        "vlm_model_ready": True,
        "install_plan": [{"tool": "docker", "label": "Docker", "cmd": ["winget", "install"], "requires_confirm": True}],
    }
    with (
        patch("vaultpilot.preflight.inspect_tools", return_value=mock_report),
        patch("vaultpilot.preflight.ensure_ollama_running", return_value={"ok": True, "running": True, "models": ["qwen3-vl:4b"]}),
        patch("vaultpilot.preflight.ensure_ollama_model", return_value={"ok": True, "already_present": True}),
    ):
        res = run_auto_setup(cfg, confirmed_system=False)
    assert res["ok"] is False
    joined_actions = " ".join(res["action_required"])
    assert "--yes-system" in joined_actions
    ts_items = [item for item in res["action_required"] if item.startswith("Sign in to Tailscale: ")]
    assert ts_items and urllib.parse.urlparse(ts_items[0].split(": ", 1)[1]).hostname == "login.tailscale.com"

    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    (src / "secret_family_clip.mp4").write_bytes(b"abc123")
    mir = mirror_archive_backup(src, dst, verify_hashes=True, redacted=True)
    assert mir["ok"] is True
    assert mir["mismatches"] == []
    assert mir["mismatch_count"] == 0


def test_stage4_people_diff_only_requeues_updated_item(tmp_path: Path) -> None:
    archive = tmp_path / "MediaArchive"
    work = tmp_path / "work"
    (archive / "2010").mkdir(parents=True)
    unchanged = archive / "2010" / "tree.jpg"
    updated = archive / "2010" / "family.jpg"
    Image.new("RGB", (32, 32), color=(10, 120, 40)).save(unchanged, format="JPEG")
    Image.new("RGB", (32, 32), color=(120, 60, 40)).save(updated, format="JPEG")

    cfg = AppConfig(archive_dir=str(archive), work_dir=str(work), enable_whisper=False)
    db = ArchiveDatabase(work)
    run_stage0_audit(archive, db, work)
    run_stage1_dates(archive, db, write_exif=False)

    fake_vlm = {"summary": "Initial scene", "detailed_description": "Outdoor shot", "tags": ["outdoor"], "ocr_text": []}
    with (
        patch("vaultpilot.ai_ops.ensure_ollama_model", return_value={"ok": True, "already_present": True}),
        patch("vaultpilot.ai_ops.call_ollama_vlm", return_value=fake_vlm),
    ):
        first = run_stage4_vlm(cfg, archive, db)
    assert first["captioned"] == 2

    named_vlm = {"summary": "Alex and Sam smiling", "detailed_description": "Portrait outdoors", "tags": ["portrait"], "ocr_text": []}
    with (
        patch("vaultpilot.ai_ops.ensure_ollama_model", return_value={"ok": True, "already_present": True}),
        patch("vaultpilot.ai_ops.call_ollama_vlm", return_value=named_vlm),
    ):
        diff_run = run_stage4_vlm(cfg, archive, db, people_map={"2010/family.jpg": ["Alex", "Sam"]})
    assert diff_run["people_diffs"] == 1
    assert diff_run["captioned"] == 1
    assert "Alex" in str(db.get_item("2010/family.jpg")["vlm_json"])
    assert "Initial scene" in str(db.get_item("2010/tree.jpg")["vlm_json"])
