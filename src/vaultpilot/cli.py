"""Unified CLI, one-command Autopilot, and desktop launcher entrypoint for VaultPilot."""
import argparse
import json
from pathlib import Path
import sys
import time
from typing import Any

from vaultpilot import __version__
from vaultpilot.config import CAPTION_LANGUAGE_PRESETS, AppConfig, load_config, load_prompts, reset_prompts, save_config, save_prompts

run_full_pipeline: Any = None


def _load_orchestrator_fn(name: str) -> Any:
    import importlib  # noqa: 13

    return getattr(importlib.import_module("vaultpilot.orchestrator"), name)


def _cmd_autopilot(cfg: AppConfig, args: argparse.Namespace, cfg_path: Path | None) -> int:
    from vaultpilot.orchestrator import preview_pipeline_dry_run, run_autopilot  # noqa: 13
    from vaultpilot.preflight import apply_recommended_models  # noqa: 13

    # Execute complete VaultPilot workflow from setup and Immich to enrichment and backup in one command.
    if args.archive:
        cfg.archive_dir = args.archive
    if args.source:
        cfg.source_mode = args.source
    if args.rclone_remote:
        cfg.rclone_remote = args.rclone_remote
    if args.backup:
        cfg.backup_dir = args.backup
    if args.mode:
        cfg.immich_access_mode = args.mode
    if args.domain:
        cfg.immich_domain = args.domain
    if args.cloudflare_token:
        cfg.cloudflare_tunnel_token = args.cloudflare_token
    if args.write_exif:
        cfg.write_exif_dates = True
    if args.auto_models:
        apply_recommended_models(cfg)
    if args.dry_run:
        preview = preview_pipeline_dry_run(cfg)
        print(json.dumps(preview, indent=2))
        return 0 if preview.get("ok") else 1
    save_config(cfg, cfg_path)
    result = run_autopilot(
        cfg,
        confirmed_system=bool(args.yes_system),
        include_immich=bool(getattr(args, "include_immich", False) and not bool(args.skip_immich)),
        include_backup=bool(cfg.backup_dir and not args.skip_backup),
        verify_backup=bool(args.verify_backup),
        apply_hardware_defaults=False,
        redacted=bool(args.redacted),
        on_event=print,
    )
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


def _cmd_configure(cfg: AppConfig, args: argparse.Namespace, cfg_path: Path | None) -> int:
    from vaultpilot.preflight import apply_recommended_models  # noqa: 13

    # Persist archive, backup, and server settings to config.yaml without inspecting archive contents.
    if args.archive:
        cfg.archive_dir = args.archive
    if args.source:
        cfg.source_mode = args.source
    if args.rclone_remote:
        cfg.rclone_remote = args.rclone_remote
    if args.backup:
        cfg.backup_dir = args.backup
    if args.work_dir:
        cfg.work_dir = args.work_dir
    if args.immich_dir:
        cfg.immich_dir = args.immich_dir
    if args.mode:
        cfg.immich_access_mode = args.mode
    if args.domain:
        cfg.immich_domain = args.domain
    if args.cloudflare_token:
        cfg.cloudflare_tunnel_token = args.cloudflare_token
    if args.write_exif:
        cfg.write_exif_dates = True
    if args.auto_models:
        apply_recommended_models(cfg)
    if getattr(args, "language", ""):
        cfg.caption_language = args.language
    if getattr(args, "merge_sidecars", False):
        cfg.merge_existing_sidecars = True
    if getattr(args, "immich_url", ""):
        cfg.immich_url = args.immich_url
    if getattr(args, "immich_api_key", ""):
        cfg.immich_api_key = args.immich_api_key
    if getattr(args, "write_immich_captions", False):
        cfg.write_immich_captions = True
    if getattr(args, "allowed_hosts", ""):
        cfg.allowed_hosts = args.allowed_hosts
    saved = save_config(cfg, cfg_path)
    print(
        json.dumps(
            {
                "ok": True,
                "config_file": str(saved),
                "source_mode": cfg.source_mode,
                "immich_access_mode": cfg.immich_access_mode,
                "vlm_model": cfg.vlm_model,
                "whisper_model": cfg.whisper_model,
                "write_exif_dates": cfg.write_exif_dates,
            },
            indent=2,
        )
    )
    return 0


def _cmd_setup(cfg: AppConfig, args: argparse.Namespace, cfg_path: Path | None) -> int:
    from vaultpilot.preflight import apply_recommended_models, execute_install_step, inspect_tools, run_auto_setup  # noqa: 13

    # Inspect environment, apply hardware recommendations, install tools, and pull models.
    if args.apply_recommended:
        apply_recommended_models(cfg)
        save_config(cfg, cfg_path)
    if args.auto:
        result = run_auto_setup(cfg, confirmed_system=bool(args.yes_system), on_progress=print)
        print(json.dumps(result, indent=2))
        return 0 if result.get("ok") else 1
    report = inspect_tools(
        source_mode=cfg.source_mode,
        include_whisper=cfg.enable_whisper,
        include_tailscale=cfg.immich_access_mode == "tailscale",
        ollama_url=cfg.ollama_url,
        target_vlm=cfg.vlm_model,
    )
    if args.install_missing:
        results = []
        seen: set[tuple[str, ...]] = set()
        for step in report["install_plan"]:
            key = tuple(step["cmd"])
            if key in seen:
                continue
            seen.add(key)
            results.append(execute_install_step(step, confirmed=bool(args.yes_system)))
        report["install_results"] = results
    print(json.dumps(report, indent=2))
    return 0


def _cmd_run(cfg: AppConfig, args: argparse.Namespace, cfg_path: Path | None) -> int:
    from vaultpilot.orchestrator import preview_pipeline_dry_run  # noqa: 13

    # Execute CLI pipeline stages against configured or provided archive directory.
    if args.archive:
        cfg.archive_dir = args.archive
    if args.source:
        cfg.source_mode = args.source
    if args.rclone_remote:
        cfg.rclone_remote = args.rclone_remote
    if getattr(args, "language", ""):
        cfg.caption_language = args.language
    if getattr(args, "merge_sidecars", False):
        cfg.merge_existing_sidecars = True
    if getattr(args, "write_immich_captions", False):
        cfg.write_immich_captions = True
    if getattr(args, "dry_run", False):
        preview = preview_pipeline_dry_run(cfg)
        print(json.dumps(preview, indent=2))
        return 0 if preview.get("ok") else 1
    save_config(cfg, cfg_path)
    stages = args.stages.split(",") if args.stages else None
    run_fn = run_full_pipeline if run_full_pipeline is not None else _load_orchestrator_fn("run_full_pipeline")
    result = run_fn(cfg, stages=stages, write_exif=bool(args.write_exif), on_event=print)
    print(json.dumps(result, indent=2))
    has_failure = result.get("ok") is False or any(
        isinstance(stage_out, dict) and stage_out.get("ok") is False for stage_out in result.values()
    )
    return 1 if has_failure else 0


def _cmd_sync_diffs(cfg: AppConfig, args: argparse.Namespace, cfg_path: Path | None) -> int:
    from vaultpilot.orchestrator import run_diff_sync  # noqa: 13

    # Run incremental diff sync for new files, renames, EXIF edits, and newly named Immich people.
    if args.archive:
        cfg.archive_dir = args.archive
    if args.source:
        cfg.source_mode = args.source
    if args.rclone_remote:
        cfg.rclone_remote = args.rclone_remote
    if args.backup:
        cfg.backup_dir = args.backup
    if args.write_exif:
        cfg.write_exif_dates = True
    save_config(cfg, cfg_path)
    result = run_diff_sync(
        cfg,
        include_backup=bool(cfg.backup_dir and not args.skip_backup),
        verify_backup=bool(args.verify_backup),
        retry_errors=bool(args.retry_errors),
        redacted=bool(args.redacted),
        on_event=print,
    )
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


def _cmd_search(cfg: AppConfig, args: argparse.Namespace) -> int:
    from vaultpilot.db import ArchiveDatabase  # noqa: 13

    # Query SQLite FTS5 archive_index.db cleanly from CLI.
    db = ArchiveDatabase(cfg.resolved_work_dir())
    hits = db.search_fts(args.query, limit=args.limit, year=args.year, media_type=args.media_type)
    print(json.dumps(hits, indent=2))
    return 0


def _cmd_immich(cfg: AppConfig, args: argparse.Namespace) -> int:
    from vaultpilot.immich import enable_tailscale_serve, generate_immich_files, get_tailscale_status, start_immich_stack  # noqa: 13
    from vaultpilot.preflight import inspect_tools  # noqa: 13

    # Generate Immich compose, start containers, or publish over private Tailnet HTTPS.
    if args.action == "tailscale-up":
        ts = enable_tailscale_serve(2283)
        print(json.dumps({"tailscale": ts, "status": get_tailscale_status()}, indent=2))
        return 0 if ts.get("ok") else 1
    archive = Path(args.archive or cfg.archive_dir)
    if not str(archive):
        print(json.dumps({"ok": False, "message": "Provide --archive or configure archive_dir first."}))
        return 1
    mode = args.mode or cfg.immich_access_mode
    domain = args.domain or cfg.immich_domain
    token = args.cloudflare_token or cfg.cloudflare_tunnel_token
    info = inspect_tools(source_mode=cfg.source_mode, include_whisper=False)
    use_nvidia = "NVIDIA" in str(info.get("gpu_name", "")).upper()
    files = generate_immich_files(
        cfg.resolved_immich_dir(),
        archive,
        use_nvidia=None if use_nvidia else False,
        access_mode=mode,
        domain=domain,
        cloudflare_token=token,
    )
    if args.action == "up":
        stack = start_immich_stack(cfg.resolved_immich_dir())
        print(json.dumps({"files": files, "stack": stack}, indent=2))
        return 0 if stack.get("ok") else 1
    print(json.dumps({"files": files}, indent=2))
    return 0


def _cmd_storage(cfg: AppConfig, args: argparse.Namespace) -> int:
    from vaultpilot.storage import (  # noqa: 13
        build_format_plan,
        evaluate_drive_health,
        execute_format_volume,
        mirror_archive_backup,
        verify_archive_backup,
    )

    # Inspect drive filesystems, build/execute guarded format, or mirror backup copies.
    if args.st_cmd == "drives":
        target = args.path or cfg.archive_dir or "."
        print(json.dumps(evaluate_drive_health(target, immich_dir=str(cfg.resolved_immich_dir())), indent=2))
        return 0
    if args.st_cmd == "format":
        protected = (cfg.archive_dir, str(cfg.resolved_work_dir()), cfg.backup_dir, str(cfg.resolved_immich_dir()))
        if not args.execute:
            print(json.dumps(build_format_plan(args.drive, filesystem=args.fs, label=args.label, protected_paths=protected), indent=2))
            return 0
        res = execute_format_volume(args.drive, args.fs, args.label, args.confirm_token, confirmed=True, protected_paths=protected)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.st_cmd == "mirror":
        src = Path(args.source or cfg.archive_dir)
        dst = Path(args.dest or cfg.backup_dir)
        res = mirror_archive_backup(src, dst, verify_hashes=bool(args.verify), on_progress=print, redacted=bool(args.redacted))
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if args.st_cmd == "verify":
        src = Path(args.source or cfg.archive_dir)
        dst = Path(args.dest or cfg.backup_dir)
        res = verify_archive_backup(src, dst, on_progress=print, redacted=bool(args.redacted))
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    return 1


def _cmd_sidecars(cfg: AppConfig, args: argparse.Namespace) -> int:
    from vaultpilot.db import ArchiveDatabase  # noqa: 13
    from vaultpilot.media_ops import remove_own_sidecars  # noqa: 13

    # Remove only VaultPilot-created XMP sidecars and tracked SRT transcripts cleanly.
    if args.sc_cmd == "remove":
        archive_raw = args.archive or cfg.archive_dir
        if not archive_raw:
            print(json.dumps({"ok": False, "message": "Provide --archive or configure archive_dir first."}))
            return 1
        db = ArchiveDatabase(cfg.resolved_work_dir())
        res = remove_own_sidecars(Path(archive_raw), db, dry_run=bool(args.dry_run), on_progress=print)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    return 1


def _cmd_portable(cfg: AppConfig, args: argparse.Namespace, cfg_path: Path | None) -> int:
    from vaultpilot.portable import prepare_portable_drive_bundle  # noqa: 13

    # Export portable config, self-contained HTML library viewer, and double-click drive launchers.
    if args.archive:
        cfg.archive_dir = args.archive
    cfg.portable_mode = True
    save_config(cfg, cfg_path)
    res = prepare_portable_drive_bundle(
        cfg,
        copy_app_binaries=bool(args.copy_app),
        redacted=bool(args.redacted),
    )
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


def _cmd_supervisor(cfg: AppConfig, args: argparse.Namespace, cfg_path: Path | None) -> int:
    from vaultpilot.supervisor import apply_control_action, get_sanitized_status, start_supervisor_bridge  # noqa: 13

    # Sanitized cloud-AI supervisor subcommand and isolated HTTP bridge.
    if args.sup_cmd == "status":
        print(json.dumps(get_sanitized_status(cfg), indent=2))
        return 0
    if args.sup_cmd == "prompts":
        if args.reset:
            data = reset_prompts(cfg)
            print(json.dumps({"reset": True, **data}, indent=2))
            return 0
        if args.set_system is not None or args.set_user is not None:
            current = load_prompts(cfg)
            sys_p = args.set_system if args.set_system is not None else current["system_prompt"]
            usr_p = args.set_user if args.set_user is not None else current["user_prompt"]
            path = save_prompts(cfg, system_prompt=sys_p, user_prompt=usr_p, version=str(args.version))
            print(json.dumps({"updated": True, "prompts_file": path.name}, indent=2))
            return 0
        print(json.dumps(load_prompts(cfg), indent=2))
        return 0
    if args.sup_cmd == "control":
        state = apply_control_action(cfg, args.action)
        print(json.dumps(state, indent=2))
        return 0
    if args.sup_cmd == "serve":
        srv, url = start_supervisor_bridge(
            config_path=cfg_path,
            host=args.host,
            port=args.port,
            allow_lan=bool(args.allow_lan),
        )
        print(f"VaultPilot sanitized supervisor bridge serving at {url}")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            srv.shutdown()
        return 0
    return 1


def build_parser() -> argparse.ArgumentParser:
    # Build CLI argument parser supporting Autopilot, GUI, setup, storage, Immich, and supervisor bridge.
    parser = argparse.ArgumentParser(prog="vaultpilot", description="VaultPilot local media archive AI orchestrator")
    parser.add_argument("--config", type=str, default=None, help="Path to config.yaml override")
    parser.add_argument("--archive", type=str, default=None, help="Open or run directly against this folder or external drive")
    parser.add_argument("--version", action="version", version=f"vaultpilot {__version__}")
    parser.add_argument("--self-test", action="store_true", help="Run GUI/API self-test and exit")
    parser.add_argument("--screenshot", type=str, default=None, help="Capture GUI screenshot to PNG path")
    parser.add_argument("--headless", action="store_true", help="Serve web dashboard over HTTP without PyWebView")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Bind host for --headless (use 0.0.0.0 in Docker)")
    parser.add_argument("--port", type=int, default=0, help="Port for --headless (0 picks a free port)")

    sub = parser.add_subparsers(dest="command")

    p_auto = sub.add_parser("autopilot", help="Run complete end-to-end setup, Immich, Tailscale, AI enrichment, and backup in one command")
    p_auto.add_argument("--archive", type=str, default="")
    p_auto.add_argument("--source", choices=["local", "rclone"], default="")
    p_auto.add_argument("--rclone-remote", type=str, default="")
    p_auto.add_argument("--backup", type=str, default="")
    p_auto.add_argument("--verify-backup", action="store_true")
    p_auto.add_argument("--mode", choices=["tailscale", "local", "cloudflare", "caddy"], default="")
    p_auto.add_argument("--domain", type=str, default="")
    p_auto.add_argument("--cloudflare-token", type=str, default="")
    p_auto.add_argument("--write-exif", action="store_true")
    p_auto.add_argument("--yes-system", action="store_true")
    p_auto.add_argument("--include-immich", action="store_true", help="Also generate and start optional Docker Immich containers")
    p_auto.add_argument("--skip-immich", action="store_true")
    p_auto.add_argument("--skip-backup", action="store_true")
    p_auto.add_argument("--auto-models", action="store_true", help="Apply hardware VRAM model sizing automatically")
    p_auto.add_argument("--dry-run", action="store_true", help="Preview estimated changes without writing files")
    p_auto.add_argument("--redacted", action="store_true", help="Suppress mismatch filename lists from JSON output for agent safety")

    p_cfg = sub.add_parser("configure", help="Write VaultPilot config settings without scanning media files")
    p_cfg.add_argument("--archive", type=str, default="")
    p_cfg.add_argument("--source", choices=["local", "rclone"], default="")
    p_cfg.add_argument("--rclone-remote", type=str, default="")
    p_cfg.add_argument("--backup", type=str, default="")
    p_cfg.add_argument("--work-dir", type=str, default="")
    p_cfg.add_argument("--immich-dir", type=str, default="")
    p_cfg.add_argument("--mode", choices=["tailscale", "local", "cloudflare", "caddy"], default="")
    p_cfg.add_argument("--domain", type=str, default="")
    p_cfg.add_argument("--cloudflare-token", type=str, default="")
    p_cfg.add_argument("--write-exif", action="store_true")
    p_cfg.add_argument("--auto-models", action="store_true")
    p_cfg.add_argument("--language", choices=sorted(CAPTION_LANGUAGE_PRESETS), default="")
    p_cfg.add_argument("--merge-sidecars", action="store_true")
    p_cfg.add_argument("--immich-url", type=str, default="")
    p_cfg.add_argument("--immich-api-key", type=str, default="")
    p_cfg.add_argument("--write-immich-captions", action="store_true")
    p_cfg.add_argument("--allowed-hosts", type=str, default="")

    p_setup = sub.add_parser("setup", help="Inspect tools, install prerequisites, and pull models")
    p_setup.add_argument("--install-missing", action="store_true")
    p_setup.add_argument("--auto", action="store_true", help="Install all missing prerequisites and pull AI models")
    p_setup.add_argument("--yes-system", action="store_true")
    p_setup.add_argument("--apply-recommended", action="store_true")

    p_run = sub.add_parser("run", help="Run full or partial enrichment pipeline")
    p_run.add_argument("--archive", type=str, default="")
    p_run.add_argument("--source", choices=["local", "rclone"], default="")
    p_run.add_argument("--rclone-remote", type=str, default="")
    p_run.add_argument("--stages", type=str, default="")
    p_run.add_argument("--write-exif", action="store_true")
    p_run.add_argument("--dry-run", action="store_true", help="Preview files and sidecars without touching the archive")
    p_run.add_argument("--language", choices=sorted(CAPTION_LANGUAGE_PRESETS), default="")
    p_run.add_argument("--merge-sidecars", action="store_true")
    p_run.add_argument("--write-immich-captions", action="store_true")

    p_diff = sub.add_parser("sync-diffs", help="Sync only new, renamed, modified, or face-tagged items cleanly")
    p_diff.add_argument("--archive", type=str, default="")
    p_diff.add_argument("--source", choices=["local", "rclone"], default="")
    p_diff.add_argument("--rclone-remote", type=str, default="")
    p_diff.add_argument("--backup", type=str, default="")
    p_diff.add_argument("--verify-backup", action="store_true")
    p_diff.add_argument("--skip-backup", action="store_true")
    p_diff.add_argument("--write-exif", action="store_true")
    p_diff.add_argument("--retry-errors", action="store_true")
    p_diff.add_argument("--redacted", action="store_true")

    p_search = sub.add_parser("search", help="Search local archive FTS5 index")
    p_search.add_argument("query", type=str)
    p_search.add_argument("--year", type=str, default="")
    p_search.add_argument("--media-type", choices=["", "image", "video"], default="")
    p_search.add_argument("--limit", type=int, default=30)

    p_immich = sub.add_parser("immich", help="Generate compose, start Immich, or publish via Tailscale")
    p_immich.add_argument("action", choices=["generate", "up", "tailscale-up"])
    p_immich.add_argument("--archive", type=str, default="")
    p_immich.add_argument("--mode", choices=["tailscale", "local", "cloudflare", "caddy"], default="")
    p_immich.add_argument("--domain", type=str, default="")
    p_immich.add_argument("--cloudflare-token", type=str, default="")

    p_store = sub.add_parser("storage", help="Drive filesystem inspection, formatting, and backup sync")
    st_sub = p_store.add_subparsers(dest="st_cmd", required=True)
    st_dr = st_sub.add_parser("drives", help="List volumes and evaluate target drive health")
    st_dr.add_argument("--path", type=str, default="")
    st_fmt = st_sub.add_parser("format", help="Preview or run guarded drive format")
    st_fmt.add_argument("--drive", required=True, type=str)
    st_fmt.add_argument("--fs", choices=["exfat", "ntfs", "ext4", "apfs"], default="exfat")
    st_fmt.add_argument("--label", default="VaultArchive", type=str)
    st_fmt.add_argument("--confirm-token", default="", type=str)
    st_fmt.add_argument("--execute", action="store_true")
    st_mir = st_sub.add_parser("mirror", help="Mirror primary archive to backup drive")
    st_mir.add_argument("--source", default="", type=str)
    st_mir.add_argument("--dest", default="", type=str)
    st_mir.add_argument("--verify", action="store_true")
    st_mir.add_argument("--redacted", action="store_true", help="Omit filename mismatch lists from stdout")
    st_ver = st_sub.add_parser("verify", help="Verify backup folder matches archive using SHA-256")
    st_ver.add_argument("--source", default="", type=str)
    st_ver.add_argument("--dest", default="", type=str)
    st_ver.add_argument("--redacted", action="store_true", help="Omit filename mismatch lists from stdout")

    p_sc_root = sub.add_parser("sidecars", help="Inspect or undo VaultPilot-created sidecars")
    sc_sub = p_sc_root.add_subparsers(dest="sc_cmd", required=True)
    sc_rem = sc_sub.add_parser("remove", help="Remove only VaultPilot-written XMP sidecars and tracked SRT files")
    sc_rem.add_argument("--archive", type=str, default="")
    sc_rem.add_argument("--dry-run", action="store_true")

    p_port = sub.add_parser("portable", help="Make a folder or external drive self-contained with offline viewer and launchers")
    p_port.add_argument("--archive", type=str, default="")
    p_port.add_argument("--copy-app", action="store_true", help="Copy desktop binary folder into <archive>/.vaultpilot/bin")
    p_port.add_argument("--redacted", action="store_true", help="Omit absolute paths from stdout JSON")

    p_sup = sub.add_parser("supervisor", help="Sanitized telemetry, prompts, and airgap HTTP bridge")
    sup_sub = p_sup.add_subparsers(dest="sup_cmd", required=True)
    sup_sub.add_parser("status", help="Show sanitized counts, VRAM, stage, and error histogram")
    p_sp = sup_sub.add_parser("prompts", help="Show, reset, or update local VLM prompts")
    p_sp.add_argument("--show", action="store_true")
    p_sp.add_argument("--reset", action="store_true")
    p_sp.add_argument("--set-system", type=str, default=None)
    p_sp.add_argument("--set-user", type=str, default=None)
    p_sp.add_argument("--version", type=str, default="2")
    p_sc = sup_sub.add_parser("control", help="Pause, resume, stop, retry errors, or reset idle state")
    p_sc.add_argument("--action", choices=["pause", "resume", "stop", "reset_idle", "retry_errors"], required=True)
    p_ss = sup_sub.add_parser("serve", help="Run sanitized HTTP airgap bridge server")
    p_ss.add_argument("--host", type=str, default="127.0.0.1")
    p_ss.add_argument("--port", type=int, default=8765)
    p_ss.add_argument("--allow-lan", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    # Dispatch Autopilot, GUI, headless web dashboard, self-test, or CLI subcommand.
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg_path = Path(args.config) if args.config else None
    if args.archive and cfg_path is None and not args.command:
        drive_cfg = Path(args.archive).resolve() / ".vaultpilot" / "config.yaml"
        cfg_obj = load_config(drive_cfg) if drive_cfg.is_file() else load_config(None)
        cfg_obj.archive_dir = str(Path(args.archive).resolve())
        cfg_obj.portable_mode = True
        cfg_path = drive_cfg
        save_config(cfg_obj, cfg_path)

    if args.self_test or args.screenshot or args.headless or not args.command:
        from vaultpilot.gui.server import capture_screenshot, launch_desktop_gui, run_self_test, start_local_server  # noqa: 13

        if args.self_test:
            return run_self_test(config_path=cfg_path)
        if args.screenshot:
            return capture_screenshot(Path(args.screenshot), config_path=cfg_path)
        if args.headless:
            _, url, _ = start_local_server(config_path=cfg_path, port=args.port, host=args.host)
            print(f"VaultPilot web dashboard serving at {url}", flush=True)
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                return 0
        return launch_desktop_gui(config_path=cfg_path)

    cfg = load_config(cfg_path)
    if args.command == "autopilot":
        return _cmd_autopilot(cfg, args, cfg_path)
    if args.command == "configure":
        return _cmd_configure(cfg, args, cfg_path)
    if args.command == "setup":
        return _cmd_setup(cfg, args, cfg_path)
    if args.command == "run":
        return _cmd_run(cfg, args, cfg_path)
    if args.command == "sync-diffs":
        return _cmd_sync_diffs(cfg, args, cfg_path)
    if args.command == "search":
        return _cmd_search(cfg, args)
    if args.command == "immich":
        return _cmd_immich(cfg, args)
    if args.command == "storage":
        return _cmd_storage(cfg, args)
    if args.command == "sidecars":
        return _cmd_sidecars(cfg, args)
    if args.command == "portable":
        return _cmd_portable(cfg, args, cfg_path)
    if args.command == "supervisor":
        return _cmd_supervisor(cfg, args, cfg_path)
    return 1


if __name__ == "__main__":
    sys.exit(main())
