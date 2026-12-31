"""End-to-end pipeline and one-command Autopilot orchestrator shared by CLI and desktop GUI."""
import json
import logging
import os
from pathlib import Path
from typing import Any, Callable

from vaultpilot.ai_ops import run_rclone_pull, run_stage3_whisper, run_stage4_vlm
from vaultpilot.config import AppConfig
from vaultpilot.db import ArchiveDatabase
from vaultpilot.immich import (
    enable_tailscale_serve,
    fetch_people_from_immich_docker,
    generate_immich_files,
    get_tailscale_status,
    start_immich_stack,
    sync_captions_to_immich_api,
)
from vaultpilot.media_ops import (
    classify_media_type,
    is_own_sidecar,
    run_stage0_audit,
    run_stage1_dates,
    run_stage2_dupes,
    run_stage5_xmp_and_fts,
)
from vaultpilot.portable import prepare_portable_drive_bundle
from vaultpilot.preflight import apply_recommended_models, inspect_tools, run_auto_setup
from vaultpilot.storage import evaluate_drive_health, mirror_archive_backup


def preview_pipeline_dry_run(cfg: AppConfig) -> dict[str, Any]:
    # Estimate files, sidecar writes, foreign skips/merges, and per-stage counts without modifying the archive.
    if not cfg.archive_dir:
        raise ValueError("archive_dir is required before dry run.")
    archive_dir = Path(cfg.archive_dir)
    if not archive_dir.is_dir():
        return {"ok": False, "dry_run": True, "message": "Archive folder does not exist."}

    pipeline_db_path = cfg.resolved_work_dir() / "pipeline.db"
    existing_index: dict[str, dict[str, Any]] = {}
    if pipeline_db_path.is_file():
        existing_index = ArchiveDatabase(cfg.resolved_work_dir()).get_audit_index()

    files_to_scan = 0
    images_count = 0
    videos_count = 0
    sidecars_to_create = 0
    foreign_sidecars_skipped = 0
    foreign_sidecars_to_merge = 0
    unchanged_cached = 0

    for root, _, files in os.walk(archive_dir):
        for fname in sorted(files):
            full = Path(root) / fname
            media_type = classify_media_type(full)
            if media_type == "other":
                continue
            files_to_scan += 1
            if media_type == "image":
                images_count += 1
            else:
                videos_count += 1
            rel = full.relative_to(archive_dir).as_posix()
            cached = existing_index.get(rel)
            try:
                st = full.stat()
                if cached and cached["size_bytes"] == st.st_size and cached["mtime_ns"] == st.st_mtime_ns:
                    unchanged_cached += 1
            except OSError as exc:
                logging.getLogger(__name__).debug("Dry-run stat skipped for %s: %s", rel, exc)
            sidecar_path = Path(f"{full}.xmp")
            base_sidecar = full.with_suffix(".xmp")
            has_foreign = (sidecar_path.is_file() and not is_own_sidecar(sidecar_path)) or (
                base_sidecar.is_file() and not is_own_sidecar(base_sidecar)
            )
            if has_foreign:
                if cfg.merge_existing_sidecars:
                    foreign_sidecars_to_merge += 1
                else:
                    foreign_sidecars_skipped += 1
            else:
                sidecars_to_create += 1

    new_or_changed = max(0, files_to_scan - unchanged_cached)
    estimated_by_stage = {
        "audit": new_or_changed,
        "dates": new_or_changed,
        "dupes": images_count,
        "whisper": videos_count if cfg.enable_whisper else 0,
        "vlm": new_or_changed,
        "xmp": sidecars_to_create + foreign_sidecars_to_merge,
    }
    return {
        "ok": True,
        "dry_run": True,
        "files_to_scan": files_to_scan,
        "sidecars_to_create": sidecars_to_create,
        "sidecars_skipped_foreign": foreign_sidecars_skipped,
        "sidecars_to_merge": foreign_sidecars_to_merge,
        "estimated_by_stage": estimated_by_stage,
    }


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
            summary["audit"] = run_stage0_audit(
                archive_dir,
                db,
                work_dir,
                enable_lossless_jpeg=cfg.enable_lossless_jpeg,
                on_progress=emit,
            )

        if "dates" in selected and not db.get_control().get("stop_requested"):
            db.set_control_stage("dates")
            emit("Running Stage 1 date normalizer...")
            summary["dates"] = run_stage1_dates(archive_dir, db, write_exif=write_exif, on_progress=emit)

        if "dupes" in selected and not db.get_control().get("stop_requested"):
            db.set_control_stage("dupes")
            emit("Running Stage 2 perceptual duplicate audit...")
            summary["dupes"] = run_stage2_dupes(archive_dir, db, work_dir, on_progress=emit)

        if "whisper" in selected and cfg.enable_whisper and not db.get_control().get("stop_requested"):
            db.set_control_stage("whisper")
            emit("Running Stage 3 Whisper video transcription...")
            summary["whisper"] = run_stage3_whisper(cfg, archive_dir, db, on_progress=emit)

        if "vlm" in selected and not db.get_control().get("stop_requested"):
            db.set_control_stage("vlm")
            emit("Fetching Immich named faces and running Stage 4 local VLM...")
            people_map = fetch_people_from_immich_docker(immich_pg_dsn=cfg.immich_pg_dsn)
            summary["vlm"] = run_stage4_vlm(cfg, archive_dir, db, people_map=people_map, on_progress=emit)

        if "xmp" in selected and not db.get_control().get("stop_requested"):
            db.set_control_stage("xmp")
            emit("Writing Stage 5 XMP sidecars and updating FTS5 search index...")
            summary["xmp"] = run_stage5_xmp_and_fts(
                archive_dir,
                db,
                merge_foreign=cfg.merge_existing_sidecars,
                on_progress=emit,
            )
            if cfg.write_immich_captions and cfg.immich_api_key.strip():
                exportable = db.list_exportable_items(force_all=True)
                api_items = []
                for row in exportable:
                    vlm_raw = json.loads(str(row.get("vlm_json") or "{}"))
                    desc = "\n".join(
                        p for p in (str(vlm_raw.get("summary", "")).strip(), str(vlm_raw.get("detailed_description", "")).strip()) if p
                    )
                    if desc:
                        api_items.append({"rel_path": str(row["rel_path"]), "description": desc})
                summary["immich_api"] = sync_captions_to_immich_api(
                    cfg.immich_url,
                    cfg.immich_api_key,
                    api_items,
                    on_progress=emit,
                )
            if cfg.portable_mode and archive_dir.is_dir():
                emit("Updating self-contained portable drive viewer and launchers...")
                summary["portable"] = prepare_portable_drive_bundle(cfg, redacted=True)

        db.set_control_stage("idle")
        all_ok = all(not (isinstance(stage_out, dict) and stage_out.get("ok") is False) for stage_out in summary.values())
        summary["ok"] = all_ok
        emit("Pipeline finished.")
        return summary
    except Exception:
        db.set_control_stage("error")
        raise


def run_diff_sync(
    cfg: AppConfig,
    include_backup: bool = False,
    verify_backup: bool = True,
    write_exif: bool | None = None,
    retry_errors: bool = False,
    redacted: bool = False,
    on_event: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    # Pull cloud diffs, process only new/changed/renamed/face-tagged items, and incrementally mirror backup.
    if not cfg.archive_dir:
        raise ValueError("archive_dir is required before running diff sync.")

    def emit(msg: str) -> None:
        if on_event:
            on_event(msg)

    db = ArchiveDatabase(cfg.resolved_work_dir())
    cleared = db.clear_retryable_errors() if retry_errors else 0
    if cleared:
        emit(f"Cleared {cleared} retryable item error flag(s) before diff run.")

    exif_flag = cfg.write_exif_dates if write_exif is None else bool(write_exif)
    emit("Running incremental diff sync (only new, renamed, metadata-changed, or face-tagged items)...")
    pipeline_res = run_full_pipeline(cfg, write_exif=exif_flag, on_event=emit)
    audit = pipeline_res.get("audit", {})
    vlm = pipeline_res.get("vlm", {})
    xmp = pipeline_res.get("xmp", {})
    whisper = pipeline_res.get("whisper", {})
    ok = not (isinstance(vlm, dict) and vlm.get("ok") is False)

    backup_res: dict[str, Any] = {}
    if include_backup and cfg.backup_dir:
        emit("Running incremental backup mirror for changed files...")
        backup_res = mirror_archive_backup(
            Path(cfg.archive_dir),
            Path(cfg.backup_dir),
            verify_hashes=verify_backup,
            on_progress=emit,
            redacted=redacted,
        )
        if not backup_res.get("ok"):
            ok = False

    diff_summary = {
        "new_files": int(audit.get("new_files", 0)),
        "modified_files": int(audit.get("modified_files", 0)),
        "renamed_moved": int(audit.get("renamed_moved", 0)),
        "deleted_pruned": int(audit.get("deleted_pruned", 0)),
        "unchanged_skipped": int(audit.get("cached", 0)),
        "whisper_transcribed": int(whisper.get("transcribed", 0)),
        "people_diffs": int(vlm.get("people_diffs", 0)),
        "vlm_captioned": int(vlm.get("captioned", 0)),
        "xmp_written": int(xmp.get("xmp_written", 0)),
    }
    return {"ok": ok, "diff_summary": diff_summary, "pipeline": pipeline_res, "backup": backup_res}


def run_autopilot(
    cfg: AppConfig,
    confirmed_system: bool = False,
    include_immich: bool = True,
    include_backup: bool = False,
    verify_backup: bool = True,
    apply_hardware_defaults: bool = False,
    redacted: bool = False,
    on_event: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    # Run the entire VaultPilot workflow end-to-end from setup and Immich to enrichment and backup.
    if not cfg.archive_dir:
        raise ValueError("archive_dir is required before running Autopilot.")

    def emit(msg: str) -> None:
        if on_event:
            on_event(msg)

    if apply_hardware_defaults:
        apply_recommended_models(cfg)

    report: dict[str, Any] = {"ok": True, "urls": {}, "action_required": []}

    emit("Step 1/5: Inspecting drive health and available capacity...")
    storage_health = evaluate_drive_health(cfg.archive_dir, immich_dir=str(cfg.resolved_immich_dir()))
    report["storage"] = storage_health
    for warn in storage_health.get("warnings", []):
        emit(f"Storage warning: {warn}")

    emit("Step 2/5: Installing prerequisites, starting Ollama, and preparing AI models...")
    setup_res = run_auto_setup(cfg, confirmed_system=confirmed_system, on_progress=emit)
    report["setup"] = setup_res
    if not setup_res.get("ok"):
        report["ok"] = False
    for action in setup_res.get("action_required", []):
        report["action_required"].append(action)

    if include_immich:
        emit("Step 3/5: Generating Immich compose (:ro mount) and starting local containers...")
        info = inspect_tools(source_mode=cfg.source_mode, include_whisper=False)
        use_nvidia = "NVIDIA" in str(info.get("gpu_name", "")).upper()
        files = generate_immich_files(
            cfg.resolved_immich_dir(),
            Path(cfg.archive_dir),
            use_nvidia=None if use_nvidia else False,
            access_mode=cfg.immich_access_mode,
            domain=cfg.immich_domain,
            cloudflare_token=cfg.cloudflare_tunnel_token,
        )
        stack = start_immich_stack(cfg.resolved_immich_dir())
        report["immich"] = {"files": files, "stack": stack}
        if not stack.get("ok"):
            report["ok"] = False
        if stack.get("url"):
            report["urls"]["local_immich"] = str(stack["url"])
        if cfg.immich_access_mode == "tailscale":
            ts = enable_tailscale_serve(2283)
            report["tailscale"] = {"serve": ts, "status": get_tailscale_status()}
            if ts.get("tailnet_url"):
                report["urls"]["tailscale"] = str(ts["tailnet_url"])

    emit("Step 4/5: Running sequential local AI enrichment pipeline...")
    pipeline_res = run_full_pipeline(cfg, write_exif=cfg.write_exif_dates, on_event=emit)
    report["pipeline"] = pipeline_res
    if isinstance(pipeline_res.get("vlm"), dict) and pipeline_res["vlm"].get("ok") is False:
        report["ok"] = False

    if include_backup and cfg.backup_dir:
        emit("Step 5/5: Mirroring enriched archive to backup drive...")
        report["backup"] = mirror_archive_backup(
            Path(cfg.archive_dir),
            Path(cfg.backup_dir),
            verify_hashes=verify_backup,
            on_progress=emit,
            redacted=redacted,
        )
        if not report["backup"].get("ok"):
            report["ok"] = False

    emit("Autopilot workflow complete.")
    return report
