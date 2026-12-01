"""Desktop PyWebView JS bridge and shared application controller for VaultPilot."""
from dataclasses import asdict
from pathlib import Path
import threading
from typing import Any

from vaultpilot.config import AppConfig, load_config, load_prompts, save_config, save_prompts
from vaultpilot.db import ArchiveDatabase
from vaultpilot.immich import generate_immich_files, start_immich_stack
from vaultpilot.orchestrator import run_full_pipeline
from vaultpilot.preflight import execute_install_step, inspect_tools
from vaultpilot.supervisor import apply_control_action, get_sanitized_status


class VaultPilotApi:
    """Thread-safe controller exposed to PyWebView JS and tests."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._config_path = config_path
        self._lock = threading.Lock()
        self._logs: list[str] = []
        self._worker: threading.Thread | None = None

    def get_state(self) -> dict[str, Any]:
        # Return combined configuration, prompt templates, preflight status, and sanitized metrics.
        cfg = load_config(self._config_path)
        preflight = inspect_tools(source_mode=cfg.source_mode, include_whisper=cfg.enable_whisper)
        prompts = load_prompts(cfg)
        telemetry = get_sanitized_status(cfg)
        with self._lock:
            logs = list(self._logs[-80:])
            running = self._worker is not None and self._worker.is_alive()
        return {
            "config": asdict(cfg),
            "preflight": preflight,
            "prompts": prompts,
            "telemetry": telemetry,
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

    def save_prompt_templates(self, system_prompt: str, user_prompt: str, version: str = "1") -> dict[str, Any]:
        # Validate and save local AI prompt templates.
        cfg = load_config(self._config_path)
        path = save_prompts(cfg, system_prompt=system_prompt, user_prompt=user_prompt, version=version)
        return {"ok": True, "prompts_file": str(path)}

    def install_tool(self, tool_name: str, confirmed_system: bool = False) -> dict[str, Any]:
        # Execute a single preflight dependency install step with explicit system confirmation.
        cfg = load_config(self._config_path)
        info = inspect_tools(source_mode=cfg.source_mode, include_whisper=cfg.enable_whisper)
        for step in info["install_plan"]:
            if step["tool"] == tool_name:
                return execute_install_step(step, confirmed=confirmed_system)
        return {"ok": False, "message": f"No pending install step for {tool_name}"}

    def setup_immich(self, start_now: bool = False) -> dict[str, Any]:
        # Generate Immich Docker Compose (:ro) and optionally launch containers.
        cfg = load_config(self._config_path)
        if not cfg.archive_dir:
            return {"ok": False, "message": "Set archive folder path first."}
        preflight = inspect_tools(source_mode=cfg.source_mode, include_whisper=False)
        use_nvidia = "NVIDIA" in str(preflight.get("gpu_name", "")).upper()
        files = generate_immich_files(cfg.resolved_immich_dir(), Path(cfg.archive_dir), use_nvidia=use_nvidia)
        if not start_now:
            return {"ok": True, "files": files}
        started = start_immich_stack(cfg.resolved_immich_dir())
        return {"ok": bool(started.get("ok")), "files": files, "stack": started}

    def start_pipeline(self, stages: list[str] | None = None, write_exif: bool = False) -> dict[str, Any]:
        # Start pipeline orchestrator in a background daemon thread.
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return {"ok": False, "message": "Pipeline is already running."}
            self._logs.clear()

        cfg = load_config(self._config_path)
        if not cfg.archive_dir:
            return {"ok": False, "message": "Set target archive directory before starting."}

        def _append_log(line: str) -> None:
            with self._lock:
                self._logs.append(line)
                if len(self._logs) > 400:
                    self._logs = self._logs[-250:]

        def _worker_fn() -> None:
            try:
                run_full_pipeline(cfg, stages=stages, write_exif=write_exif, on_event=_append_log)
            except Exception as exc:
                _append_log(f"Pipeline stopped with error: {exc}")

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
