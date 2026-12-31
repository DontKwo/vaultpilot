"""Tests that control flags can be written while a stage is running."""
from pathlib import Path
import time
from PIL import Image

from vaultpilot.db import ArchiveDatabase
from vaultpilot.media_ops import run_stage0_audit


def test_stop_request_lands_during_audit(tmp_path: Path) -> None:
    archive = tmp_path / "archive"
    work = tmp_path / "work"
    archive.mkdir()
    for idx in range(260):
        Image.new("RGB", (8, 8), color=(idx % 255, 10, 10)).save(archive / f"img_{idx:04d}.jpg", format="JPEG")
    db = ArchiveDatabase(work)
    controller = ArchiveDatabase(work)
    started = time.monotonic()
    result = run_stage0_audit(archive, db, work, on_progress=lambda _msg: controller.set_control_flags(paused=0, stop_requested=1))
    assert time.monotonic() - started < 25
    assert result["total"] == 250
    assert controller.get_control()["stop_requested"] == 1
