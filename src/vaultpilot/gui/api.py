"""Desktop PyWebView JS bridge and shared application controller for VaultPilot."""
from dataclasses import asdict
from http.server import ThreadingHTTPServer
from pathlib import Path
import threading
from typing import Any

import webview

from vaultpilot.config import load_config, load_prompts, save_config, save_prompts
from vaultpilot.db import ArchiveDatabase
from vaultpilot.immich import enable_tailscale_serve, generate_immich_files, get_tailscale_status, start_immich_stack
from vaultpilot.orchestrator import run_full_pipeline
from vaultpilot.preflight import execute_install_step, inspect_tools, run_auto_setup
from vaultpilot.storage import build_format_plan, evaluate_drive_health, execute_format_volume, mirror_archive_backup
from vaultpilot.supervisor import apply_control_action, get_sanitized_status, start_supervisor_bridge


class VaultPilotApi:
    """Thread-safe controller exposed to PyWebView JS and tests."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._config_path = config_path
        self._lock = threading.Lock()
        self._logs: list[str] = []
        self._worker: threading.Thread | None = None
        self._bridge_server: ThreadingHTTPServer | None = None
        self._bridge_url: str = ""

    def _append_log(self, line: str) -> None:
        with self._lock:
            self._logs.append(line)
            if len(self._logs) > 400:
                self._logs = self._logs[-250:]

    def get_state(self) -> dict[str, Any]:
        # Return configuration, prompts, preflight, drive health, Tailscale, and sanitized metrics.
        cfg = load_config(self._config_path)
        preflight = inspect_tools(
            source_mode=cfg.source_mode,
            include_whisper=cfg.enable_whisper,
            include_tailscale=cfg.immich_access_mode == "tailscale",
            ollama_url=cfg.ollama_url,
            target_vlm=cfg.vlm_model,
        )
        prompts = load_prompts(cfg)
        telemetry = get_sanitized_status(cfg)
        with self._lock:
            logs = list(self._logs[-80:])
            running = self._worker is not None and self._worker.is_alive()
            bridge_url = self._bridge_url
        return {
            "config": asdict(cfg),
            "preflight": preflight,
            "prompts": prompts,
            "telemetry": telemetry,
            "tailscale": get_tailscale_status(),
            "bridge_url": bridge_url,
            "running": running,
            "logs": logs,
        }

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        # Persist user configuration changes to YAML.
        cfg = load_config(self._config_path)
        for key, value in payload.items():
            if hasattr(cfg, key):
                setattr(cfg, key, value)
        saved_to = save_config(cfg, self._config_path)
        return {"ok": True, "config_path": str(saved_to), "config": asdict(cfg)}

    def browse_folder(self, initial_dir: str = "") -> dict[str, Any]:
        # Open native folder picker inside PyWebView, falling back gracefully in headless browsers.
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
        return {"ok": True, "prompts_file": str(path)}

    def install_tool(self, tool_name: str, confirmed_system: bool = False) -> dict[str, Any]:
        # Execute a single preflight dependency install step with explicit system confirmation.
        cfg = load_config(self._config_path)
        info = inspect_tools(
            source_mode=cfg.source_mode,
            include_whisper=cfg.enable_whisper,
            include_tailscale=cfg.immich_access_mode == "tailscale",
            ollama_url=cfg.ollama_url,
            target_vlm=cfg.vlm_model,
        )
        for step in info["install_plan"]:
            if step["tool"] == tool_name:
                return execute_install_step(step, confirmed=confirmed_system)
        return {"ok": False, "message": f"No pending install step for {tool_name}"}

    def auto_setup_all(self, confirmed_system: bool = False) -> dict[str, Any]:
        # Install all missing dependencies and pull Ollama + Whisper models synchronously.
        cfg = load_config(self._config_path)
        return run_auto_setup(cfg, confirmed_system=confirmed_system, on_progress=self._append_log)

    def start_auto_setup(self, confirmed_system: bool = False) -> dict[str, Any]:
        # Run full tool installation and model downloads in a background worker thread.
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return {"ok": False, "message": "Another background task is already running."}
            self._logs.clear()

        cfg = load_config(self._config_path)

        def _worker_fn() -> None:
            try:
                res = run_auto_setup(cfg, confirmed_system=confirmed_system, on_progress=self._append_log)
                self._append_log(f"Auto-setup finished (ok={res.get('ok')}).")
            except Exception as exc:
                self._append_log(f"Auto-setup stopped with error: {exc}")

        worker = threading.Thread(target=_worker_fn, daemon=True)
        with self._lock:
            self._worker = worker
        worker.start()
        return {"ok": True, "started": True}

    def setup_immich(self, start_now: bool = False) -> dict[str, Any]:
        # Generate Immich Docker Compose (:ro) with configured access mode and optionally start containers.
        cfg = load_config(self._config_path)
        if not cfg.archive_dir:
            return {"ok": False, "message": "Set archive folder path first."}
        preflight = inspect_tools(source_mode=cfg.source_mode, include_whisper=False)
        use_nvidia = "NVIDIA" in str(preflight.get("gpu_name", "")).upper()
        files = generate_immich_files(
            cfg.resolved_immich_dir(),
            Path(cfg.archive_dir),
            use_nvidia=use_nvidia,
            access_mode=cfg.immich_access_mode,
            domain=cfg.immich_domain,
        )
        if not start_now:
            return {"ok": True, "files": files}
        started = start_immich_stack(cfg.resolved_immich_dir())
        return {"ok": bool(started.get("ok")), "files": files, "stack": started}

    def enable_tailscale(self) -> dict[str, Any]:
        # Publish local Immich instance over encrypted Tailscale Serve HTTPS URL.
        return enable_tailscale_serve(2283)

    def inspect_storage(self, path_str: str = "") -> dict[str, Any]:
        # Return mounted volumes, filesystem types, free space, and drive health warnings.
        cfg = load_config(self._config_path)
        target = path_str or cfg.archive_dir or "."
        return evaluate_drive_health(target)

    def format_drive(
        self,
        drive_target: str,
        filesystem: str,
        label: str,
        confirm_token: str = "",
        execute: bool = False,
    ) -> dict[str, Any]:
        # Return guarded format preview or execute formatting strictly upon exact confirmation token.
        if not execute:
            return build_format_plan(drive_target, filesystem=filesystem, label=label)
        return execute_format_volume(drive_target, filesystem, label, confirm_token, confirmed=True)

    def mirror_backup(self, backup_dir: str, verify_hashes: bool = False) -> dict[str, Any]:
        # Copy enriched archive and XMP sidecars cleanly to backup drive.
        cfg = load_config(self._config_path)
        if not cfg.archive_dir or not backup_dir:
            return {"ok": False, "message": "Both archive folder and backup folder are required."}
        return mirror_archive_backup(Path(cfg.archive_dir), Path(backup_dir), verify_hashes=verify_hashes)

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

    def start_pipeline(self, stages: list[str] | None = None, write_exif: bool = False) -> dict[str, Any]:
        # Start pipeline orchestrator in a background daemon thread.
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return {"ok": False, "message": "Pipeline is already running."}
            self._logs.clear()

        cfg = load_config(self._config_path)
        if not cfg.archive_dir:
            return {"ok": False, "message": "Set target archive directory before starting."}

        def _worker_fn() -> None:
            try:
                run_full_pipeline(cfg, stages=stages, write_exif=write_exif, on_event=self._append_log)
            except Exception as exc:
                self._append_log(f"Pipeline stopped with error: {exc}")

        worker = threading.Thread(target=_worker_fn, daemon=True)
        with self._lock:
            self._worker = worker
        worker.start()
        return {"ok": True}

    def control_pipeline(self, action: str) -> dict[str, Any]:
        # Pause, resume, or stop active pipeline stages.
        cfg = load_config(self._config_path)
        return {"ok": True, "control": apply_control_action(cfg, action)}

    def search_archive(self, query: str, limit: int = 40) -> dict[str, Any]:
        # Query local SQLite FTS5 index for instant matching items.
        cfg = load_config(self._config_path)
        db = ArchiveDatabase(cfg.resolved_work_dir())
        results = db.search_fts(query, limit=limit)
        return {"ok": True, "count": len(results), "results": results}
