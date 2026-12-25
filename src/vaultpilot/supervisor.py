"""Sanitized supervisor interface and HTTP bridge isolating cloud AI agents from user media."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import subprocess
import threading
from typing import Any

from vaultpilot.config import AppConfig, load_config, load_prompts, reset_prompts, save_prompts
from vaultpilot.db import ArchiveDatabase
from vaultpilot.tools import build_tool_env, no_window_popen_kwargs, resolve_tool

_LOGGER = logging.getLogger(__name__)
_MAX_BODY_BYTES = 1_048_576
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _bridge_request_allowed(headers: Any, port: int, allow_lan: bool) -> bool:
    # Refuse browser-originated requests; refuse non-loopback Host names unless LAN mode is on.
    if headers.get("Origin") is not None or headers.get("Sec-Fetch-Site") is not None:
        return False
    if allow_lan:
        return True
    return str(headers.get("Host", "")).lower() in {f"127.0.0.1:{port}", f"localhost:{port}"}


def _read_gpu_vram_telemetry() -> dict[str, Any]:
    # Query nvidia-smi for numeric GPU memory stats only.
    nvidia_smi = resolve_tool("nvidia-smi")
    if not nvidia_smi:
        return {"gpu_present": False, "vram_used_mb": 0, "vram_total_mb": 0}
    try:
        res = subprocess.run(
            [nvidia_smi, "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            env=build_tool_env(),
            **no_window_popen_kwargs(),
        )
        line = res.stdout.strip().splitlines()[0] if res.stdout.strip() else ""
        if "," in line:
            used_s, total_s = [p.strip() for p in line.split(",", 1)]
            return {"gpu_present": True, "vram_used_mb": int(used_s), "vram_total_mb": int(total_s)}
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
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
    # Validate and apply new prompt templates for local AI runs returning filename only.
    target = save_prompts(cfg, system_prompt=system_prompt, user_prompt=user_prompt, version=version)
    return {"updated": True, "version": version, "prompts_file": target.name}


def apply_control_action(cfg: AppConfig, action: str) -> dict[str, Any]:
    # Set safe pipeline control flags (pause, resume, stop, reset_idle, retry_errors).
    valid = {"pause", "resume", "stop", "reset_idle", "retry_errors"}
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
    elif action == "retry_errors":
        cleared = db.clear_retryable_errors()
        ctrl = db.get_control()
        ctrl["cleared_errors"] = cleared
        return ctrl
    return db.get_control()


def start_supervisor_bridge(
    config_path: Path | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
    allow_lan: bool = False,
) -> tuple[ThreadingHTTPServer, str]:
    # Start a restricted HTTP bridge exposing only sanitized counts, prompts, and control flags.
    if host not in _LOOPBACK_HOSTS and not allow_lan:
        raise ValueError("Supervisor bridge must bind to loopback (127.0.0.1) unless allow_lan=True.")

    class _BridgeHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: dict[str, Any], close: bool = False) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            if close:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            try:
                self.wfile.write(body)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError) as exc:
                _LOGGER.debug("Supervisor bridge client closed early: %s", exc)

        def _send_post_error(self, code: int, payload: dict[str, Any]) -> None:
            # Drain short unread POST payload before 4xx so Windows TCP clients do not hit RST.
            try:
                raw_len = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raw_len = 0
            if 0 < raw_len <= _MAX_BODY_BYTES:
                try:
                    self.rfile.read(raw_len)
                except OSError as exc:
                    _LOGGER.debug("Supervisor socket drain interrupted: %s", exc)
            self._send_json(code, payload, close=True)

        def do_GET(self) -> None:  # noqa: N802
            if not _bridge_request_allowed(self.headers, self.server.server_address[1], allow_lan):
                self._send_json(403, {"ok": False, "error": "forbidden_origin"})
                return
            cfg = load_config(config_path)
            route = self.path.split("?", 1)[0]
            if route == "/health":
                self._send_json(200, {"ok": True, "privacy_boundary": "sanitized_telemetry_only"})
            elif route == "/status":
                self._send_json(200, get_sanitized_status(cfg))
            elif route == "/prompts":
                self._send_json(200, load_prompts(cfg))
            else:
                self._send_json(403, {"ok": False, "error": "airgap_route_blocked"})

        def do_POST(self) -> None:  # noqa: N802
            if not _bridge_request_allowed(self.headers, self.server.server_address[1], allow_lan):
                self._send_post_error(403, {"ok": False, "error": "forbidden_origin"})
                return
            if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                self._send_post_error(415, {"ok": False, "error": "unsupported_media_type"})
                return
            cfg = load_config(config_path)
            route = self.path.split("?", 1)[0]
            try:
                length = int(self.headers.get("Content-Length", "0") or 0)
            except ValueError:
                self._send_post_error(400, {"ok": False, "error": "invalid_content_length"})
                return
            if length < 0 or length > _MAX_BODY_BYTES:
                self._send_post_error(413, {"ok": False, "error": "payload_too_large"})
                return
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("JSON object expected.")
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                self._send_json(400, {"ok": False, "error": "invalid_json", "message": str(exc)})
                return

            try:
                if route == "/prompts":
                    if data.get("reset"):
                        self._send_json(200, {"ok": True, "reset": True, **reset_prompts(cfg)})
                        return
                    cur = load_prompts(cfg)
                    sys_p = str(data.get("system_prompt", cur["system_prompt"]))
                    usr_p = str(data.get("user_prompt", cur["user_prompt"]))
                    ver = str(data.get("version", cur["version"]))
                    self._send_json(200, apply_prompt_update(cfg, sys_p, usr_p, ver))
                elif route == "/control":
                    action = str(data.get("action", ""))
                    self._send_json(200, {"ok": True, "control": apply_control_action(cfg, action)})
                else:
                    self._send_json(403, {"ok": False, "error": "airgap_route_blocked"})
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": "validation_error", "message": str(exc)})

    server = ThreadingHTTPServer((host, port), _BridgeHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    actual_port = server.server_address[1]
    return server, f"http://{host}:{actual_port}"
