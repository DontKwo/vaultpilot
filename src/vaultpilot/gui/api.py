"""Desktop PyWebView JS bridge and shared non-blocking application controller for VaultPilot."""
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from http.server import ThreadingHTTPServer
import importlib
import importlib.util
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any
import urllib.parse

from vaultpilot.config import (
    AppConfig,
    apply_config_updates,
    default_config_path,
    load_config,
    load_prompts,
    reset_prompts,
    save_config,
    save_prompts,
    unreadable_copy_path,
)
from vaultpilot.db import ArchiveDatabase
from vaultpilot.immich import (
    enable_tailscale_serve,
    generate_immich_files,
    get_tailscale_status,
    probe_immich_health,
    start_immich_stack,
)
from vaultpilot.media_ops import classify_media_type, probe_media_metadata, remove_own_sidecars, write_item_xmp_sidecar
from vaultpilot.orchestrator import preview_pipeline_dry_run, run_autopilot, run_diff_sync, run_full_pipeline
from vaultpilot.portable import prepare_portable_drive_bundle
from vaultpilot.preflight import (
    apply_recommended_models,
    execute_install_step,
    inspect_tools,
    run_auto_setup,
)
from vaultpilot.storage import (
    build_format_plan,
    evaluate_drive_health,
    execute_format_volume,
    mirror_archive_backup,
    verify_archive_backup,
)
from vaultpilot.supervisor import (
    apply_control_action,
    get_sanitized_status,
    start_supervisor_bridge,
)

_PROBE_TTL_SEC = 15.0
_SECRET_FIELDS = ("cloudflare_tunnel_token", "immich_pg_dsn", "immich_api_key")


def _public_config(cfg: AppConfig) -> dict[str, Any]:
    # Return config for the UI with secret values blanked and a <name>_set flag for each.
    config_dict = asdict(cfg)
    for secret_key in _SECRET_FIELDS:
        config_dict[f"{secret_key}_set"] = bool(config_dict.get(secret_key))
        config_dict[secret_key] = ""
    return config_dict


def _is_loopback_url(url: str) -> bool:
    # Report whether a URL points at this machine.
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


class VaultPilotApi:
    """Thread-safe controller exposed to PyWebView JS and tests."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._config_path = config_path
        self._lock = threading.RLock()
        self._logs: dict[str, list[str]] = {"autopilot": [], "setup": [], "pipeline": [], "storage": []}
        self._worker: threading.Thread | None = None
        self._active_job: str = ""
        self._last_job_result: dict[str, Any] = {}
        self._bridge_server: ThreadingHTTPServer | None = None
        self._bridge_url: str = ""
        self._probe_lock = threading.Lock()
        self._probe_cache: dict[str, Any] = {}
        self._probe_key: tuple[str, ...] = ()
        self._probe_at: float = 0.0
        self._probe_thread: threading.Thread | None = None

    def _inspect_cfg_tools(self, cfg: AppConfig) -> dict[str, Any]:
        # Run tool, Ollama, Docker, and GPU preflight for cfg.
        return inspect_tools(
            source_mode=cfg.source_mode,
            include_whisper=cfg.enable_whisper,
            include_tailscale=cfg.immich_access_mode == "tailscale",
            ollama_url=cfg.ollama_url,
            target_vlm=cfg.vlm_model,
        )

    def _run_probe(self, cfg: AppConfig) -> dict[str, Any]:
        # Collect slow environment facts concurrently so initial dashboard state never stalls.
        with ThreadPoolExecutor(max_workers=3) as pool:
            fut_preflight = pool.submit(self._inspect_cfg_tools, cfg)
            fut_tailscale = pool.submit(get_tailscale_status)
            fut_immich = pool.submit(probe_immich_health, "http://127.0.0.1:2283", 0.4)
            return {
                "preflight": fut_preflight.result(),
                "tailscale": fut_tailscale.result(),
                "immich_healthy": fut_immich.result(),
            }

    def _publish_probe(self, probe_data: dict[str, Any], key: tuple[str, ...]) -> dict[str, Any]:
        # Publish environment snapshot under _probe_lock and return a shallow copy.
        with self._probe_lock:
            self._probe_cache = probe_data
            self._probe_key = key
            self._probe_at = time.monotonic()
            return dict(probe_data)

    def _store_probe(self, cfg: AppConfig, key: tuple[str, ...]) -> None:
        # Run the probe outside the lock, then publish it.
        self._publish_probe(self._run_probe(cfg), key)

    def _invalidate_probe(self) -> None:
        # Drop cached environment facts so the next get_state probes again.
        with self._probe_lock:
            self._probe_cache = {}

    def _environment(self, cfg: AppConfig) -> dict[str, Any]:
        # Return cached environment facts; probe outside lock when empty, refresh in a thread when stale.
        key = (cfg.source_mode, str(cfg.enable_whisper), cfg.immich_access_mode, cfg.ollama_url, cfg.vlm_model)
        with self._probe_lock:
            if self._probe_cache and key == self._probe_key:
                snapshot = dict(self._probe_cache)
                stale = time.monotonic() - self._probe_at > _PROBE_TTL_SEC
                busy = self._probe_thread is not None and self._probe_thread.is_alive()
                if stale and not busy:
                    self._probe_thread = threading.Thread(target=self._store_probe, args=(cfg, key), daemon=True)
                    self._probe_thread.start()
                return snapshot
        return self._publish_probe(self._run_probe(cfg), key)

    def _append_log(self, channel: str, line: str) -> None:
        with self._lock:
            buf = self._logs.setdefault(channel, [])
            buf.append(line)
            if len(buf) > 400:
                self._logs[channel] = buf[-250:]

    def _launch_worker(self, channel: str, target_fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return {"ok": False, "message": f"Another background task ({self._active_job}) is already running."}
            self._logs[channel] = []
            self._active_job = channel
            self._last_job_result = {}

        def _runner() -> None:
            try:
                res = target_fn()
                with self._lock:
                    self._last_job_result = {"channel": channel, **res}
                self._append_log(channel, f"Completed ({channel}).")
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    self._last_job_result = {"channel": channel, "ok": False, "message": str(exc)}
                self._append_log(channel, f"Stopped with error: {exc}")
            finally:
                with self._lock:
                    self._active_job = ""
                    self._worker = None
                self._invalidate_probe()

        worker = threading.Thread(target=_runner, daemon=True)
        with self._lock:
            self._worker = worker
        worker.start()
        return {"ok": True, "started": True, "channel": channel}

    def get_state(self) -> dict[str, Any]:
        # Return configuration, prompts, preflight, Immich/Tailscale health, logs, and recovery status.
        cfg = load_config(self._config_path)
        cfg_target = self._config_path or default_config_path()
        unreadable = unreadable_copy_path(cfg_target)
        env = self._environment(cfg)
        prompts = load_prompts(cfg)
        telemetry = get_sanitized_status(cfg)
        facets = ArchiveDatabase(cfg.resolved_work_dir()).get_search_facets()
        with self._lock:
            logs_snap = {k: list(v[-80:]) for k, v in self._logs.items()}
            running = self._worker is not None and self._worker.is_alive()
            active_job = self._active_job
            last_result = dict(self._last_job_result)
            bridge_url = self._bridge_url
        crash_recovery = (not running) and telemetry.get("stage", "idle") not in {"idle"}
        portable_viewer = bool(cfg.archive_dir and (Path(cfg.archive_dir) / "VaultPilot_Library.html").is_file())
        return {
            "config": _public_config(cfg),
            "ai_endpoint_local": _is_loopback_url(cfg.ollama_url),
            "config_warning": str(unreadable) if unreadable.is_file() else "",
            "preflight": env["preflight"],
            "prompts": prompts,
            "telemetry": telemetry,
            "facets": facets,
            "tailscale": env["tailscale"],
            "immich_healthy": env["immich_healthy"],
            "portable_viewer_exists": portable_viewer,
            "bridge_url": bridge_url,
            "running": running,
            "active_job": active_job,
            "crash_recovery": crash_recovery,
            "last_job_result": last_result,
            "logs_by_channel": logs_snap,
            "logs": logs_snap.get("pipeline") or logs_snap.get("autopilot") or logs_snap.get("setup") or [],
        }

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        # Validate and persist user configuration changes to YAML.
        cfg = load_config(self._config_path)
        updates = {setting_key: setting_val for setting_key, setting_val in payload.items() if not (setting_key in _SECRET_FIELDS and not str(setting_val).strip())}
        apply_config_updates(cfg, updates)
        saved_to = save_config(cfg, self._config_path)
        return {"ok": True, "config_path": str(saved_to), "config": _public_config(cfg)}

    def apply_hardware_defaults(self) -> dict[str, Any]:
        # Apply VRAM-matched Ollama and Whisper model recommendations onto saved config.
        cfg = load_config(self._config_path)
        apply_recommended_models(cfg)
        save_config(cfg, self._config_path)
        return {"ok": True, "config": _public_config(cfg)}

    def browse_folder(self, initial_dir: str = "") -> dict[str, Any]:
        # Open native folder picker when PyWebView window exists, falling back cleanly in headless/Tauri mode.
        if importlib.util.find_spec("webview") is None:
            return {"ok": False, "headless": True, "message": "Enter folder path directly in headless mode."}
        webview = importlib.import_module("webview")
        if not webview.windows:
            return {"ok": False, "headless": True, "message": "Enter folder path directly in headless mode."}
        dialog_mode = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
        start_dir = initial_dir if initial_dir and Path(initial_dir).is_dir() else str(Path.home())
        picked = webview.windows[0].create_file_dialog(dialog_mode, directory=start_dir)
        if not picked:
            return {"ok": False, "cancelled": True}
        return {"ok": True, "path": str(picked[0])}

    def save_prompt_templates(self, system_prompt: str, user_prompt: str, version: str = "1") -> dict[str, Any]:
        # Validate and save local AI prompt templates.
        cfg = load_config(self._config_path)
        path = save_prompts(cfg, system_prompt=system_prompt, user_prompt=user_prompt, version=version)
        return {"ok": True, "prompts_file": path.name}

    def reset_prompt_templates(self) -> dict[str, Any]:
        # Restore local VLM prompt templates back to defaults.
        cfg = load_config(self._config_path)
        data = reset_prompts(cfg)
        return {"ok": True, **data}

    def install_tool(self, tool_name: str, confirmed_system: bool = False) -> dict[str, Any]:
        # Execute a preflight dependency install step in a background thread so UI stays responsive.
        try:
            cfg = load_config(self._config_path)
            info = self._inspect_cfg_tools(cfg)
            for step in info["install_plan"]:
                if step["tool"] == tool_name:
                    if step.get("requires_confirm") and not confirmed_system:
                        return {"ok": False, "message": "Enable system-level installs checkbox first."}

                    def _run(selected_step: dict[str, Any] = step) -> dict[str, Any]:
                        self._append_log("setup", f"Installing {selected_step['label']}...")
                        return execute_install_step(selected_step, confirmed=confirmed_system)

                    return self._launch_worker("setup", _run)
            return {"ok": False, "message": f"No pending install step for {tool_name}"}
        finally:
            self._invalidate_probe()

    def auto_setup_all(self, confirmed_system: bool = False) -> dict[str, Any]:
        # Synchronous helper preserved for CLI/direct Python verification.
        try:
            cfg = load_config(self._config_path)
            return run_auto_setup(cfg, confirmed_system=confirmed_system, on_progress=lambda m: self._append_log("setup", m))
        finally:
            self._invalidate_probe()

    def start_auto_setup(self, confirmed_system: bool = False) -> dict[str, Any]:
        # Run full tool installation and model downloads in a background worker thread.
        cfg = load_config(self._config_path)
        return self._launch_worker(
            "setup",
            lambda: run_auto_setup(cfg, confirmed_system=confirmed_system, on_progress=lambda m: self._append_log("setup", m)),
        )

    def start_autopilot(
        self,
        payload: dict[str, Any] | None = None,
        confirmed_system: bool = False,
        include_immich: bool = False,
        include_backup: bool = False,
        verify_backup: bool = True,
    ) -> dict[str, Any]:
        # Save latest UI inputs and launch complete end-to-end Autopilot in a background worker.
        cfg = load_config(self._config_path)
        if payload:
            apply_config_updates(cfg, payload)
            save_config(cfg, self._config_path)
        if not cfg.archive_dir:
            return {"ok": False, "message": "Select an Archive Folder first before running Autopilot."}
        return self._launch_worker(
            "autopilot",
            lambda: run_autopilot(
                cfg,
                confirmed_system=confirmed_system,
                include_immich=include_immich,
                include_backup=include_backup,
                verify_backup=verify_backup,
                on_event=lambda m: self._append_log("autopilot", m),
            ),
        )

    def setup_immich(self, start_now: bool = False) -> dict[str, Any]:
        # Generate Immich compose immediately or start containers asynchronously without UI freeze.
        try:
            cfg = load_config(self._config_path)
            if not cfg.archive_dir:
                return {"ok": False, "message": "Set archive folder path first."}
            preflight = inspect_tools(source_mode=cfg.source_mode, include_whisper=False)
            use_nvidia = "NVIDIA" in str(preflight.get("gpu_name", "")).upper()
            files = generate_immich_files(
                cfg.resolved_immich_dir(),
                Path(cfg.archive_dir),
                use_nvidia=None if use_nvidia else False,
                access_mode=cfg.immich_access_mode,
                domain=cfg.immich_domain,
                cloudflare_token=cfg.cloudflare_tunnel_token,
            )
            if not start_now:
                return {"ok": True, "files": files}

            def _start() -> dict[str, Any]:
                self._append_log("storage", "Starting Immich Docker containers (:ro archive mount)...")
                stack = start_immich_stack(cfg.resolved_immich_dir())
                return {"ok": bool(stack.get("ok")), "files": files, "stack": stack}

            return self._launch_worker("storage", _start)
        finally:
            self._invalidate_probe()

    def enable_tailscale(self) -> dict[str, Any]:
        # Publish local Immich instance over encrypted Tailscale Serve HTTPS URL.
        try:
            return enable_tailscale_serve(2283)
        finally:
            self._invalidate_probe()

    def inspect_storage(self, path_str: str = "") -> dict[str, Any]:
        # Return mounted volumes, filesystem types, free space, and Immich/media drive health warnings.
        cfg = load_config(self._config_path)
        target = path_str or cfg.archive_dir or "."
        return evaluate_drive_health(target, immich_dir=str(cfg.resolved_immich_dir()))

    def format_drive(
        self,
        drive_target: str,
        filesystem: str,
        label: str,
        confirm_token: str = "",
        execute: bool = False,
    ) -> dict[str, Any]:
        # Return guarded format preview or execute formatting strictly upon exact confirmation token.
        cfg = load_config(self._config_path)
        protected = (cfg.archive_dir, str(cfg.resolved_work_dir()), cfg.backup_dir, str(cfg.resolved_immich_dir()))
        if not execute:
            return build_format_plan(drive_target, filesystem=filesystem, label=label, protected_paths=protected)
        return execute_format_volume(drive_target, filesystem, label, confirm_token, confirmed=True, protected_paths=protected)

    def mirror_backup(self, backup_dir: str, verify_hashes: bool = False) -> dict[str, Any]:
        # Mirror enriched archive cleanly to backup drive inside non-blocking worker thread.
        cfg = load_config(self._config_path)
        if not cfg.archive_dir or not backup_dir:
            return {"ok": False, "message": "Both archive folder and backup folder are required."}
        return self._launch_worker(
            "storage",
            lambda: mirror_archive_backup(
                Path(cfg.archive_dir),
                Path(backup_dir),
                verify_hashes=verify_hashes,
                on_progress=lambda m: self._append_log("storage", m),
            ),
        )

    def verify_backup(self, backup_dir: str, redacted: bool = False) -> dict[str, Any]:
        # Verify backup drive matches archive SHA-256 hashes inside non-blocking worker thread.
        cfg = load_config(self._config_path)
        if not cfg.archive_dir or not backup_dir:
            return {"ok": False, "message": "Both archive folder and backup folder are required."}
        return self._launch_worker(
            "storage",
            lambda: verify_archive_backup(
                Path(cfg.archive_dir),
                Path(backup_dir),
                on_progress=lambda m: self._append_log("storage", m),
                redacted=redacted,
            ),
        )

    def preview_dry_run(self, payload: dict[str, Any] | None = None, channel: str = "autopilot") -> dict[str, Any]:
        # Compute read-only dry-run estimate without modifying archive files or sidecars.
        cfg = load_config(self._config_path)
        if payload:
            filtered = {k: v for k, v in payload.items() if not (k in _SECRET_FIELDS and not str(v).strip())}
            apply_config_updates(cfg, filtered)
        if not cfg.archive_dir:
            return {"ok": False, "message": "Select an Archive Folder first before previewing."}
        plan = preview_pipeline_dry_run(cfg)
        est = plan.get("estimated_by_stage", {})
        target_ch = channel if channel in {"autopilot", "pipeline"} else "autopilot"
        self._append_log(
            target_ch,
            f"Dry Run Plan: files={plan.get('files_to_scan', 0)}, vlm={est.get('vlm', 0)}, "
            f"create_xmp={plan.get('sidecars_to_create', 0)}, merge_xmp={plan.get('sidecars_to_merge', 0)}",
        )
        return plan

    def remove_sidecars(self, dry_run: bool = False) -> dict[str, Any]:
        # Remove only VaultPilot-created XMP sidecars and tracked SRT subtitles cleanly.
        cfg = load_config(self._config_path)
        if not cfg.archive_dir:
            return {"ok": False, "message": "Set target archive directory first."}
        db = ArchiveDatabase(cfg.resolved_work_dir())
        return remove_own_sidecars(
            Path(cfg.archive_dir),
            db,
            dry_run=dry_run,
            on_progress=lambda m: self._append_log("pipeline", m),
        )

    def toggle_supervisor_bridge(self, port: int = 8765) -> dict[str, Any]:
        # Start or stop local-only HTTP airgap bridge exposing zero media or user file paths.
        with self._lock:
            if self._bridge_server is not None:
                self._bridge_server.shutdown()
                self._bridge_server = None
                self._bridge_url = ""
                return {"ok": True, "running": False, "bridge_url": ""}
        srv, url = start_supervisor_bridge(config_path=self._config_path, host="127.0.0.1", port=port)
        with self._lock:
            self._bridge_server = srv
            self._bridge_url = url
        return {"ok": True, "running": True, "bridge_url": url}

    def start_pipeline(self, stages: list[str] | None = None, write_exif: bool | None = None) -> dict[str, Any]:
        # Start pipeline orchestrator in a background daemon thread.
        cfg = load_config(self._config_path)
        if not cfg.archive_dir:
            return {"ok": False, "message": "Set target archive directory before starting."}
        exif_flag = cfg.write_exif_dates if write_exif is None else bool(write_exif)
        return self._launch_worker(
            "pipeline",
            lambda: run_full_pipeline(
                cfg,
                stages=stages,
                write_exif=exif_flag,
                on_event=lambda m: self._append_log("pipeline", m),
            ),
        )

    def start_diff_sync(self, channel: str = "pipeline", include_backup: bool = False, verify_backup: bool = True) -> dict[str, Any]:
        # Run incremental diff sync in background so only new/changed/renamed/face-tagged items run.
        cfg = load_config(self._config_path)
        if not cfg.archive_dir:
            return {"ok": False, "message": "Set target archive directory before starting diff sync."}
        target_ch = channel if channel in {"autopilot", "pipeline"} else "pipeline"
        return self._launch_worker(
            target_ch,
            lambda: run_diff_sync(
                cfg,
                include_backup=bool(include_backup and cfg.backup_dir),
                verify_backup=verify_backup,
                on_event=lambda m: self._append_log(target_ch, m),
            ),
        )

    def control_pipeline(self, action: str) -> dict[str, Any]:
        # Pause, resume, stop, retry failed items, or reset idle control flags.
        cfg = load_config(self._config_path)
        return {"ok": True, "control": apply_control_action(cfg, action)}

    def search_archive(
        self,
        query: str,
        limit: int = 40,
        year: str = "",
        media_type: str = "",
        person: str = "",
        tag: str = "",
    ) -> dict[str, Any]:
        # Query local SQLite FTS5 index with year, type, person, and tag filters plus updated facets.
        cfg = load_config(self._config_path)
        db = ArchiveDatabase(cfg.resolved_work_dir())
        results = db.search_fts(query, limit=limit, year=year, media_type=media_type, person=person, tag=tag)
        return {"ok": True, "count": len(results), "results": results, "facets": db.get_search_facets()}

    def get_media_detail(self, rel_path: str) -> dict[str, Any]:
        # Return full metadata, people, tags, technical stats, sidecars, and timestamped video transcript cues.
        cfg = load_config(self._config_path)
        db = ArchiveDatabase(cfg.resolved_work_dir())
        detail = db.get_item_detail(rel_path)
        if detail is None:
            return {"ok": False, "message": "Item not found in archive index."}
        sidecars: dict[str, bool] = {"xmp": False, "srt": False, "vtt": False}
        if cfg.archive_dir:
            root = Path(cfg.archive_dir).resolve()
            candidate = (root / rel_path).resolve()
            if candidate.is_relative_to(root) and candidate.is_file():
                if not detail.get("media_meta"):
                    probed = probe_media_metadata(candidate, classify_media_type(candidate))
                    if probed:
                        detail["media_meta"] = probed
                        db.set_media_meta(rel_path, probed)
                sidecars = {
                    "xmp": Path(f"{candidate}.xmp").is_file() or candidate.with_suffix(".xmp").is_file(),
                    "srt": Path(f"{candidate}.srt").is_file(),
                    "vtt": Path(f"{candidate}.vtt").is_file(),
                }
        detail["sidecars"] = sidecars
        return {"ok": True, "item": detail}

    def update_item_metadata(self, rel_path: str, payload: dict[str, Any]) -> dict[str, Any]:
        # Save user edits to people names, tags, summary, or event type and rewrite the item XMP sidecar.
        cfg = load_config(self._config_path)
        db = ArchiveDatabase(cfg.resolved_work_dir())
        updated = db.update_item_user_metadata(
            rel_path,
            people=payload.get("people") if isinstance(payload.get("people"), list) else None,
            tags=payload.get("tags") if isinstance(payload.get("tags"), list) else None,
            summary=str(payload["summary"]) if "summary" in payload else None,
            detailed_description=str(payload["detailed_description"]) if "detailed_description" in payload else None,
            event_type=str(payload["event_type"]) if "event_type" in payload else None,
        )
        if cfg.archive_dir:
            root = Path(cfg.archive_dir).resolve()
            candidate = (root / rel_path).resolve()
            if candidate.is_relative_to(root) and candidate.is_file():
                write_item_xmp_sidecar(
                    candidate,
                    rel_path,
                    str(updated.get("date_iso") or ""),
                    list(updated.get("people") or []),
                    dict(updated.get("vlm") or {}),
                    str(updated.get("transcript_text") or ""),
                    db.work_dir / "sidecar_backups",
                    merge_foreign=cfg.merge_existing_sidecars,
                )
                db.set_xmp_done(rel_path)
        return {"ok": True, "item": updated, "facets": db.get_search_facets()}

    def prepare_portable_drive(self, copy_binaries: bool = False) -> dict[str, Any]:
        # Generate self-contained offline viewer HTML, portable config, and drive launchers inside archive_dir.
        cfg = load_config(self._config_path)
        if not cfg.archive_dir:
            return {"ok": False, "message": "Select an Archive Folder first before creating a portable drive bundle."}
        try:
            res = prepare_portable_drive_bundle(cfg, copy_app_binaries=bool(copy_binaries))
            self._append_log("storage", f"Prepared portable drive viewer ({res.get('indexed_items', 0)} items).")
            return res
        except ValueError as exc:
            return {"ok": False, "message": str(exc)}

    def open_media_location(self, rel_path: str) -> dict[str, Any]:
        # Reveal a searched local archive item inside OS Explorer/Finder cleanly.
        cfg = load_config(self._config_path)
        if not cfg.archive_dir:
            return {"ok": False, "message": "Archive folder not configured."}
        root = Path(cfg.archive_dir).resolve()
        target = (root / rel_path).resolve()
        if not target.is_relative_to(root) or not target.exists():
            return {"ok": False, "message": "File is missing from archive."}
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", str(target)], creationflags=subprocess.CREATE_NO_WINDOW)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target.parent)])
        return {"ok": True}
