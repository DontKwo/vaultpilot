"""Tests for preflight recommendations, Ollama VLM pipeline mocking, and privacy redaction."""
import json
from pathlib import Path
from unittest.mock import patch
from PIL import Image

from vaultpilot.ai_ops import run_stage4_vlm
from vaultpilot.config import AppConfig, save_config
from vaultpilot.db import ArchiveDatabase
from vaultpilot.media_ops import run_stage0_audit, run_stage1_dates
from vaultpilot.preflight import build_install_plan, execute_install_step, recommend_models
from vaultpilot.supervisor import apply_control_action, get_sanitized_status


def test_model_recommendations_by_vram() -> None:
    assert recommend_models(8.0)["vlm_model"] == "qwen3-vl:4b"
    assert recommend_models(16.0)["vlm_model"] == "qwen3-vl:8b"
    assert recommend_models(4.0)["vlm_model"] == "qwen2.5vl:3b"
    assert recommend_models(0.0)["vlm_model"] == "qwen3-vl:2b"


def test_privileged_install_requires_confirmation() -> None:
    tools = {"docker": {"present": False, "path": ""}, "ffmpeg": {"present": True, "path": "/usr/bin/ffmpeg"}}
    plan = build_install_plan(tools, os_name="windows", include_whisper=False)
    assert len(plan) == 1
    assert plan[0]["requires_confirm"] is True
    blocked = execute_install_step(plan[0], confirmed=False)
    assert blocked["ok"] is False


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
    with patch("vaultpilot.ai_ops.call_ollama_vlm", return_value=fake_vlm):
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


def test_supervisor_control_pause_resume_stop(tmp_path: Path) -> None:
    cfg = AppConfig(work_dir=str(tmp_path / "work"))
    assert apply_control_action(cfg, "pause")["paused"] == 1
    assert apply_control_action(cfg, "resume")["paused"] == 0
    assert apply_control_action(cfg, "stop")["stop_requested"] == 1
