"""End-to-end pipeline orchestrator shared across CLI and desktop GUI."""
from pathlib import Path
from typing import Any, Callable

from vaultpilot.ai_ops import run_rclone_pull, run_stage3_whisper, run_stage4_vlm
from vaultpilot.config import AppConfig
from vaultpilot.db import ArchiveDatabase
from vaultpilot.immich import fetch_people_from_immich_docker
from vaultpilot.media_ops import run_stage0_audit, run_stage1_dates, run_stage2_dupes, run_stage5_xmp_and_fts


def run_full_pipeline(
    cfg: AppConfig,
    stages: list[str] | None = None,
    write_exif: bool = False,
    on_event: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    # Execute configured pipeline stages sequentially with checkpointing and pause/stop safety.
    if not cfg.archive_dir:
        raise ValueError("archive_dir is required before running pipeline.")
    archive_dir = Path(cfg.archive_dir)
    work_dir = cfg.resolved_work_dir()
    db = ArchiveDatabase(work_dir)
    db.set_control_flags(paused=0, stop_requested=0)
    selected = set(stages or ["rclone", "audit", "dates", "dupes", "whisper", "vlm", "xmp"])
    summary: dict[str, Any] = {}

    def emit(msg: str) -> None:
        if on_event:
            on_event(msg)

    try:
        if "rclone" in selected and cfg.source_mode == "rclone" and cfg.rclone_remote:
            db.set_control_stage("rclone")
            emit("Pulling archive via rclone...")
            summary["rclone"] = run_rclone_pull(cfg.rclone_remote, archive_dir, on_progress=emit)

        if "audit" in selected and not db.get_control().get("stop_requested"):
            db.set_control_stage("audit")
            emit("Running Stage 0 audit & SHA-256 manifest...")
            summary["audit"] = run_stage0_audit(archive_dir, db, work_dir)

        if "dates" in selected and not db.get_control().get("stop_requested"):
            db.set_control_stage("dates")
            emit("Running Stage 1 date normalizer...")
            summary["dates"] = run_stage1_dates(archive_dir, db, write_exif=write_exif)

        if "dupes" in selected and not db.get_control().get("stop_requested"):
            db.set_control_stage("dupes")
            emit("Running Stage 2 perceptual duplicate audit...")
            summary["dupes"] = run_stage2_dupes(archive_dir, db, work_dir)

        if "whisper" in selected and cfg.enable_whisper and not db.get_control().get("stop_requested"):
            db.set_control_stage("whisper")
            emit("Running Stage 3 Whisper video transcription...")
            summary["whisper"] = run_stage3_whisper(cfg, archive_dir, db)

        if "vlm" in selected and not db.get_control().get("stop_requested"):
            db.set_control_stage("vlm")
            emit("Fetching Immich named faces and running Stage 4 local VLM...")
            people_map = fetch_people_from_immich_docker()
            summary["vlm"] = run_stage4_vlm(cfg, archive_dir, db, people_map=people_map)

        if "xmp" in selected and not db.get_control().get("stop_requested"):
            db.set_control_stage("xmp")
            emit("Writing Stage 5 XMP sidecars and updating FTS5 search index...")
            summary["xmp"] = run_stage5_xmp_and_fts(archive_dir, db)

        db.set_control_stage("idle")
        emit("Pipeline finished.")
        return summary
    except Exception:
        db.set_control_stage("error")
        raise
