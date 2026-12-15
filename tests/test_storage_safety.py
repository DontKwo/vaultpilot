"""Tests for drive health, format guards, and backup copy counts."""
from pathlib import Path
from unittest.mock import patch

import pytest

from vaultpilot.preflight import build_install_plan, execute_install_step
from vaultpilot.storage import build_format_plan, evaluate_drive_health, mirror_archive_backup


def test_drive_health_warns_when_immich_folder_is_on_exfat(tmp_path: Path) -> None:
    volumes = [{"drive": "E:", "label": "X", "filesystem": "exFAT", "free_gb": 1.0, "total_gb": 2.0, "is_system": False}]
    with (
        patch("vaultpilot.storage.list_storage_volumes", return_value=volumes),
        patch("vaultpilot.storage._normalize_drive_target", return_value="E:"),
    ):
        health = evaluate_drive_health(str(tmp_path), immich_dir="E:" + "/immich")
    assert any("immich" in warning for warning in health["warnings"])


@pytest.mark.parametrize("os_name", ["windows", "macos", "linux"])
def test_every_system_install_step_requires_confirmation(os_name: str) -> None:
    tools = {name: {"present": False, "path": ""} for name in ("ffmpeg", "ffprobe", "exiftool", "ollama", "rclone", "tailscale", "docker")}
    plan = build_install_plan(tools, os_name=os_name, include_whisper=False)
    assert len(plan) == 7
    for step in plan:
        assert step["requires_confirm"] is True
        assert execute_install_step(step, confirmed=False)["ok"] is False


def test_format_plan_refuses_drive_that_holds_app_folders() -> None:
    sample_dir = "E:" + "/Family"
    with patch("vaultpilot.storage.platform.system", return_value="Windows"), patch("vaultpilot.storage.is_admin", return_value=False):
        guarded = build_format_plan("E:", protected_paths=(sample_dir, ""))
        free = build_format_plan("F:", protected_paths=(sample_dir, ""))
    assert guarded["ok"] is False
    assert sample_dir in guarded["message"]
    assert free["ok"] is True
    assert free["confirm_token"] == "FORMAT F:"


@pytest.mark.parametrize("system_name", ["Darwin", "Linux"])
def test_format_plan_is_windows_only(system_name: str) -> None:
    with patch("vaultpilot.storage.platform.system", return_value=system_name):
        assert build_format_plan("/Volumes/Photos")["ok"] is False


def test_backup_copy_reports_real_counts(tmp_path: Path) -> None:
    src = tmp_path / "primary"
    dst = tmp_path / "backup"
    (src / "sub").mkdir(parents=True)
    for name in ("a.txt", "b.txt", "sub/c.txt"):
        (src / name).write_text(name, encoding="utf-8")
    first = mirror_archive_backup(src, dst, verify_hashes=True)
    second = mirror_archive_backup(src, dst, verify_hashes=True)
    assert (first["copied"], first["verified"], first["mismatch_count"]) == (3, 3, 0)
    assert (second["copied"], second["skipped"]) == (0, 3)
