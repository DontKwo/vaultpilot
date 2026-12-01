"""Sanitized supervisor interface isolating cloud AI agents from user media content."""
import logging
from pathlib import Path
import shutil
import subprocess
from typing import Any

from vaultpilot.config import AppConfig, load_prompts, save_prompts
from vaultpilot.db import ArchiveDatabase

_LOGGER = logging.getLogger(__name__)


def _read_gpu_vram_telemetry() -> dict[str, Any]:
    # Query nvidia-smi for numeric GPU memory stats only.
    if not shutil.which("nvidia-smi"):
        return {"gpu_present": False, "vram_used_mb": 0, "vram_total_mb": 0}
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        line = res.stdout.strip().splitlines()[0] if res.stdout.strip() else ""
        if "," in line:
            used_s, total_s = [p.strip() for p in line.split(",", 1)]
            return {"gpu_present": True, "vram_used_mb": int(used_s), "vram_total_mb": int(total_s)}
    except Exception as exc:
        _LOGGER.debug("GPU VRAM probe skipped: %s", exc)
    return {"gpu_present": False, "vram_used_mb": 0, "vram_total_mb": 0}


def get_sanitized_status(cfg: AppConfig) -> dict[str, Any]:
    # Return redacted pipeline telemetry containing zero file paths, names, OCR, or transcripts.
    db = ArchiveDatabase(cfg.resolved_work_dir())
    metrics = db.get_sanitized_metrics()
    prompts = load_prompts(cfg)
    counts = metrics.get("counts", {})
    total = int(counts.get("total", 0) or 0)
    captioned = int(counts.get("captioned", 0) or 0)
    remaining = max(0, total - captioned)
    avg_ms = float(metrics.get("avg_vlm_ms", 0.0) or 0.0)
    eta_sec = int((remaining * avg_ms) / 1000.0) if avg_ms > 0 else 0
    return {
        "privacy_boundary": "sanitized_telemetry_only",
        "stage": metrics.get("stage", "idle"),
        "paused": bool(metrics.get("paused", False)),
        "active_model": cfg.vlm_model,
        "whisper_model": cfg.whisper_model if cfg.enable_whisper else "disabled",
        "prompt_version": prompts.get("version", "1"),
        "counts": counts,
        "error_histogram": metrics.get("error_histogram", {}),
        "avg_vlm_ms": avg_ms,
        "estimated_remaining_sec": eta_sec,
        "vram": _read_gpu_vram_telemetry(),
    }


def apply_prompt_update(cfg: AppConfig, system_prompt: str, user_prompt: str, version: str) -> dict[str, Any]:
    # Validate and apply new prompt templates for local AI runs without touching media files.
    target = save_prompts(cfg, system_prompt=system_prompt, user_prompt=user_prompt, version=version)
    return {"updated": True, "version": version, "prompts_file": str(target)}


def apply_control_action(cfg: AppConfig, action: str) -> dict[str, Any]:
    # Set safe pipeline control flags (pause, resume, stop, reset_idle).
    valid = {"pause", "resume", "stop", "reset_idle"}
    if action not in valid:
        raise ValueError(f"Unsupported control action: {action}")
    db = ArchiveDatabase(cfg.resolved_work_dir())
    if action == "pause":
        db.set_control_flags(paused=1, stop_requested=0)
    elif action == "resume":
        db.set_control_flags(paused=0, stop_requested=0)
    elif action == "stop":
        db.set_control_flags(paused=0, stop_requested=1)
    elif action == "reset_idle":
        db.reset_control_idle()
    return db.get_control()
