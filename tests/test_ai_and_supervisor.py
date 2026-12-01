"""Tests for preflight recommendations, Ollama auto-pull, HTTP airgap bridge, and redaction."""
import json
from pathlib import Path
from unittest.mock import patch
import urllib.error
import urllib.request
from PIL import Image

from vaultpilot.ai_ops import ensure_ollama_model, run_stage4_vlm
from vaultpilot.config import AppConfig, save_config
from vaultpilot.db import ArchiveDatabase
from vaultpilot.media_ops import run_stage0_audit, run_stage1_dates
from vaultpilot.preflight import build_install_plan, execute_install_step, recommend_models, run_auto_setup
from vaultpilot.supervisor import apply_control_action, get_sanitized_status, start_supervisor_bridge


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


def test_ollama_model_auto_pull_and_auto_setup(tmp_path: Path) -> None:
    class _FakeResp:
        def __init__(self, data: dict[str, object]) -> None:
            self._data = data

        def __enter__(self) -> "_FakeResp":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(self._data).encode("utf-8")

    with patch("vaultpilot.ai_ops.ensure_ollama_running", return_value={"ok": True, "running": True, "models": []}):
        with patch("urllib.request.urlopen", return_value=_FakeResp({"status": "success"})) as mock_open:
            pull_res = ensure_ollama_model("http://localhost:11434", "qwen3-vl:4b")
            assert pull_res["ok"] is True
            assert pull_res["pulled"] is True
            assert mock_open.called

    cfg = AppConfig(work_dir=str(tmp_path / "work"), enable_whisper=False)
    fake_report = {
        "platform": "linux",
        "gpu_name": "RTX 3060 Ti",
        "vram_gb": 8.0,
        "recommended": {"vlm_model": "qwen3-vl:4b"},
        "tools": {},
        "ollama_running": True,
        "ollama_models": ["qwen3-vl:4b"],
        "vlm_model_ready": True,
        "install_plan": [],
    }
    with (
        patch("vaultpilot.preflight.inspect_tools", return_value=fake_report),
        patch("vaultpilot.preflight.ensure_ollama_running", return_value={"ok": True, "running": True, "models": ["qwen3-vl:4b"]}),
        patch("vaultpilot.preflight.ensure_ollama_model", return_value={"ok": True, "pulled": False, "already_present": True}),
    ):
        setup_res = run_auto_setup(cfg, confirmed_system=False)
        assert setup_res["ok"] is True


def test_supervisor_http_bridge_blocks_media_routes(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.yaml"
    work = tmp_path / "work"
    archive = tmp_path / "archive"
    archive.mkdir()
    save_config(AppConfig(archive_dir=str(archive), work_dir=str(work)), cfg_path)
    srv, url = start_supervisor_bridge(config_path=cfg_path, host="127.0.0.1", port=0)
    try:
        with urllib.request.urlopen(f"{url}/health", timeout=5) as resp:
            assert json.loads(resp.read().decode("utf-8"))["privacy_boundary"] == "sanitized_telemetry_only"
        with urllib.request.urlopen(f"{url}/status", timeout=5) as resp:
            assert "counts" in json.loads(resp.read().decode("utf-8"))
        try:
            urllib.request.urlopen(f"{url}/search", timeout=5)
            raise AssertionError("Expected 403 error on non-supervisor route")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
    finally:
        srv.shutdown()
