"""Cross-platform hardware detection, dependency inspection, and auto-installer."""
import importlib
import importlib.util
import logging
import platform
import shutil
import subprocess
import sys
from typing import Any, Callable

from vaultpilot.ai_ops import ensure_ollama_model, ensure_ollama_running, ensure_whisper_model, list_ollama_models
from vaultpilot.config import AppConfig
from vaultpilot.immich import check_docker_running, get_tailscale_status
from vaultpilot.tools import build_tool_env, no_window_popen_kwargs, resolve_tool

_LOGGER = logging.getLogger(__name__)


def whisper_importable() -> bool:
    # Report whether faster_whisper and its native runtime load in this process.
    try:
        importlib.import_module("faster_whisper")
    except (ImportError, OSError, RuntimeError):
        return False
    return True


def detect_platform() -> str:
    # Normalize current operating system into windows, macos, or linux.
    sys_name = platform.system().lower()
    if sys_name == "windows":
        return "windows"
    if sys_name == "darwin":
        return "macos"
    return "linux"


def detect_gpu_vram_gb() -> tuple[str, float]:
    # Detect GPU model and VRAM in GB via nvidia-smi or Apple Silicon fallback.
    nvidia_smi = resolve_tool("nvidia-smi")
    if nvidia_smi:
        try:
            res = subprocess.run(
                [nvidia_smi, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
                env=build_tool_env(),
                **no_window_popen_kwargs(),
            )
            line = res.stdout.strip().splitlines()[0] if res.stdout.strip() else ""
            if "," in line:
                name, mb_str = [p.strip() for p in line.split(",", 1)]
                return name, round(float(mb_str) / 1024.0, 2)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            _LOGGER.debug("NVIDIA GPU check skipped: %s", exc)
    if detect_platform() == "macos" and platform.machine().lower() in ("arm64", "aarch64"):
        try:
            res = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=3, check=False)
            if res.stdout.strip().isdigit():
                mem_gb = round(int(res.stdout.strip()) / (1024**3), 2)
                return "Apple Silicon Unified", mem_gb
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            _LOGGER.debug("Apple Silicon memory check skipped: %s", exc)
    return "CPU / Integrated", 0.0


def recommend_models(vram_gb: float) -> dict[str, Any]:
    # Recommend VLM and Whisper configuration sized cleanly to available GPU VRAM.
    if vram_gb >= 12.0:
        return {
            "vlm_model": "qwen3-vl:8b",
            "vlm_max_dim": 1024,
            "vlm_num_ctx": 4096,
            "whisper_model": "large-v3-turbo",
            "tier_note": "12+ GB VRAM supports 8B VLM at 1024px cleanly.",
        }
    if vram_gb >= 6.0:
        return {
            "vlm_model": "qwen3-vl:4b",
            "vlm_max_dim": 896,
            "vlm_num_ctx": 4096,
            "whisper_model": "large-v3-turbo",
            "tier_note": "6-8 GB VRAM (e.g. RTX 3060 Ti): qwen3-vl:4b fits cleanly without RAM spill.",
        }
    if vram_gb >= 3.5:
        return {
            "vlm_model": "qwen2.5vl:3b",
            "vlm_max_dim": 768,
            "vlm_num_ctx": 2048,
            "whisper_model": "medium",
            "tier_note": "4-5 GB VRAM: compact 3B VLM + medium Whisper.",
        }
    return {
        "vlm_model": "qwen3-vl:2b",
        "vlm_max_dim": 640,
        "vlm_num_ctx": 2048,
        "whisper_model": "small",
        "tier_note": "No discrete >=4 GB GPU detected; CPU/small-VRAM fallback selected.",
    }


def apply_recommended_models(cfg: AppConfig) -> AppConfig:
    # Apply hardware-sized model defaults onto AppConfig cleanly.
    _, vram_gb = detect_gpu_vram_gb()
    rec = recommend_models(vram_gb)
    cfg.vlm_model = str(rec["vlm_model"])
    cfg.vlm_max_dim = int(rec["vlm_max_dim"])
    cfg.vlm_num_ctx = int(rec["vlm_num_ctx"])
    cfg.whisper_model = str(rec["whisper_model"])
    return cfg


def inspect_tools(
    source_mode: str = "local",
    include_whisper: bool = True,
    include_tailscale: bool = False,
    ollama_url: str = "http://localhost:11434",
    target_vlm: str = "qwen3-vl:4b",
) -> dict[str, Any]:
    # Audit required and optional binaries, Ollama models, and faster-whisper availability.
    os_name = detect_platform()
    gpu_name, vram_gb = detect_gpu_vram_gb()
    required = ["ffmpeg", "ffprobe", "exiftool", "ollama", "docker"]
    if source_mode == "rclone":
        required.append("rclone")
    if include_tailscale:
        required.append("tailscale")

    tools: dict[str, dict[str, Any]] = {}
    for tool in required:
        path = resolve_tool(tool)
        tools[tool] = {"present": path is not None, "path": path or ""}

    whisper_ok = False
    if include_whisper:
        whisper_ok = whisper_importable() or resolve_tool("whisper") is not None
    tools["faster-whisper"] = {"present": whisper_ok, "path": "bundled-or-python" if whisper_ok else ""}

    ollama_running, installed_models = list_ollama_models(ollama_url)
    norm_target = target_vlm if ":" in target_vlm else f"{target_vlm}:latest"
    vlm_ready = any(m == target_vlm or m == norm_target for m in installed_models)
    docker_running = check_docker_running() if tools.get("docker", {}).get("present") else False
    tailscale_status = get_tailscale_status() if include_tailscale else {}

    return {
        "platform": os_name,
        "gpu_name": gpu_name,
        "vram_gb": vram_gb,
        "recommended": recommend_models(vram_gb),
        "tools": tools,
        "optional_tools": {"jpegtran": resolve_tool("jpegtran") is not None},
        "docker_running": docker_running,
        "tailscale_status": tailscale_status,
        "ollama_running": ollama_running,
        "ollama_models": installed_models,
        "vlm_model_ready": vlm_ready,
        "install_plan": build_install_plan(tools, os_name=os_name, include_whisper=include_whisper),
    }


_INSTALL_COMMANDS: dict[str, dict[str, tuple[list[str], bool, str]]] = {
    "windows": {
        "ffmpeg": (["winget", "install", "-e", "--id", "Gyan.FFmpeg", "--accept-package-agreements", "--accept-source-agreements"], True, "FFmpeg & FFprobe"),
        "ffprobe": (["winget", "install", "-e", "--id", "Gyan.FFmpeg", "--accept-package-agreements", "--accept-source-agreements"], True, "FFmpeg & FFprobe"),
        "exiftool": (["winget", "install", "-e", "--id", "OliverBetz.ExifTool", "--accept-package-agreements", "--accept-source-agreements"], True, "ExifTool"),
        "ollama": (["winget", "install", "-e", "--id", "Ollama.Ollama", "--accept-package-agreements", "--accept-source-agreements"], True, "Ollama local AI runner"),
        "rclone": (["winget", "install", "-e", "--id", "Rclone.Rclone", "--accept-package-agreements", "--accept-source-agreements"], True, "rclone cloud transfer"),
        "tailscale": (["winget", "install", "-e", "--id", "Tailscale.Tailscale", "--accept-package-agreements", "--accept-source-agreements"], True, "Tailscale private mesh VPN"),
        "docker": (["winget", "install", "-e", "--id", "Docker.DockerDesktop", "--accept-package-agreements", "--accept-source-agreements"], True, "Docker Desktop (system install)"),
    },
    "macos": {
        "ffmpeg": (["brew", "install", "ffmpeg"], True, "FFmpeg & FFprobe"),
        "ffprobe": (["brew", "install", "ffmpeg"], True, "FFmpeg & FFprobe"),
        "exiftool": (["brew", "install", "exiftool"], True, "ExifTool"),
        "ollama": (["brew", "install", "ollama"], True, "Ollama local AI runner"),
        "rclone": (["brew", "install", "rclone"], True, "rclone cloud transfer"),
        "tailscale": (["brew", "install", "--cask", "tailscale"], True, "Tailscale private mesh VPN"),
        "docker": (["brew", "install", "--cask", "docker"], True, "Docker Desktop (cask install)"),
    },
    "linux": {
        "ffmpeg": (["sudo", "apt-get", "install", "-y", "ffmpeg"], True, "FFmpeg & FFprobe"),
        "ffprobe": (["sudo", "apt-get", "install", "-y", "ffmpeg"], True, "FFmpeg & FFprobe"),
        "exiftool": (["sudo", "apt-get", "install", "-y", "libimage-exiftool-perl"], True, "ExifTool"),
        "rclone": (["sudo", "apt-get", "install", "-y", "rclone"], True, "rclone cloud transfer"),
        "ollama": (["sh", "-c", "curl -fsSL https://ollama.com/install.sh | sh"], True, "Ollama local AI runner"),
        "tailscale": (["sh", "-c", "curl -fsSL https://tailscale.com/install.sh | sh"], True, "Tailscale private mesh VPN"),
        "docker": (["sudo", "apt-get", "install", "-y", "docker.io", "docker-compose-plugin"], True, "Docker Engine + Compose"),
    },
}


def _whisper_install_cmd() -> list[str] | None:
    # Never invoke sys.executable -m pip when packaged inside a frozen PyInstaller binary.
    if getattr(sys, "frozen", False):
        py_bin = shutil.which("python3") or shutil.which("python")
        if py_bin:
            return [py_bin, "-m", "pip", "install", "faster-whisper>=1.1.0"]
        uv_bin = resolve_tool("uv")
        if uv_bin:
            return [uv_bin, "tool", "install", "openai-whisper"]
        return None
    uv_bin = resolve_tool("uv")
    if uv_bin:
        return [uv_bin, "pip", "install", "--python", sys.executable, "faster-whisper>=1.1.0"]
    return [sys.executable, "-m", "pip", "install", "faster-whisper>=1.1.0"]


def build_install_plan(tools: dict[str, dict[str, Any]], os_name: str, include_whisper: bool) -> list[dict[str, Any]]:
    # Build OS-appropriate install steps flagging shared package groups and privileged installs.
    plan: list[dict[str, Any]] = []
    seen_cmds: set[tuple[str, ...]] = set()
    os_map = _INSTALL_COMMANDS.get(os_name, _INSTALL_COMMANDS["linux"])

    for name, info in tools.items():
        if info.get("present"):
            continue
        if name == "faster-whisper" and include_whisper:
            cmd = _whisper_install_cmd()
            if cmd:
                plan.append({"tool": name, "label": "faster-whisper (Python)", "cmd": cmd, "requires_confirm": False})
            continue
        if name in os_map:
            cmd, needs_confirm, label = os_map[name]
            key = tuple(cmd)
            duplicate = key in seen_cmds
            seen_cmds.add(key)
            plan.append(
                {
                    "tool": name,
                    "label": label,
                    "cmd": cmd,
                    "requires_confirm": needs_confirm,
                    "shared_pkg": duplicate,
                }
            )
    return plan


def execute_install_step(step: dict[str, Any], confirmed: bool = False) -> dict[str, Any]:
    # Run one install step after verifying confirmation for system/privileged installs.
    if step.get("requires_confirm") and not confirmed:
        return {"ok": False, "tool": step.get("tool", ""), "message": "User confirmation required for system-level install."}
    cmd = list(step["cmd"])
    pkg_mgr = resolve_tool(cmd[0])
    if pkg_mgr:
        cmd[0] = pkg_mgr
    try:
        res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600, check=False, env=build_tool_env(), **no_window_popen_kwargs())
    except FileNotFoundError:
        return {"ok": False, "tool": step.get("tool", ""), "message": f"Package manager '{cmd[0]}' not found."}
    except subprocess.TimeoutExpired:
        return {"ok": False, "tool": step.get("tool", ""), "message": "Install did not finish within 600 s. Run the command in a terminal instead.", "cmd": cmd}
    return {
        "ok": res.returncode == 0,
        "tool": step.get("tool", ""),
        "returncode": res.returncode,
        "stdout": res.stdout[-1500:],
        "stderr": res.stderr[-1500:],
    }


def run_auto_setup(
    cfg: AppConfig,
    confirmed_system: bool = False,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    # Install missing prerequisites, start Ollama daemon, and pull configured AI models.
    def emit(msg: str) -> None:
        if on_progress:
            on_progress(msg)

    include_ts = cfg.immich_access_mode == "tailscale"
    report = inspect_tools(
        source_mode=cfg.source_mode,
        include_whisper=cfg.enable_whisper,
        include_tailscale=include_ts,
        ollama_url=cfg.ollama_url,
        target_vlm=cfg.vlm_model,
    )
    install_results: list[dict[str, Any]] = []
    ran_cmds: set[tuple[str, ...]] = set()
    for step in report["install_plan"]:
        key = tuple(step["cmd"])
        if key in ran_cmds:
            continue
        ran_cmds.add(key)
        emit(f"Checking prerequisite: {step['label']}...")
        install_results.append(execute_install_step(step, confirmed=confirmed_system))

    emit(f"Ensuring Ollama daemon and VLM model ({cfg.vlm_model})...")
    ollama_state = ensure_ollama_running(cfg.ollama_url)
    vlm_pull = ensure_ollama_model(cfg.ollama_url, cfg.vlm_model, on_progress=emit) if ollama_state.get("running") else ollama_state

    whisper_pull: dict[str, Any] = {"skipped": True}
    if cfg.enable_whisper:
        whisper_pull = ensure_whisper_model(cfg.whisper_model, on_progress=emit)

    final_report = inspect_tools(
        source_mode=cfg.source_mode,
        include_whisper=cfg.enable_whisper,
        include_tailscale=include_ts,
        ollama_url=cfg.ollama_url,
        target_vlm=cfg.vlm_model,
    )
    action_required: list[str] = []
    if any(not item.get("ok") and "User confirmation required" in str(item.get("message", "")) for item in install_results):
        action_required.append("Re-run with --yes-system (or approve system installs in GUI) to finish OS tool setup.")
    if final_report.get("tools", {}).get("docker", {}).get("present") and not final_report.get("docker_running"):
        action_required.append("Docker is installed, but the daemon is offline; start Docker Desktop or the Docker service.")
    ts_state = final_report.get("tailscale_status", {})
    if include_ts and ts_state.get("installed") and not ts_state.get("running"):
        auth_url = str(ts_state.get("auth_url", "")).strip()
        ts_hint = f"Sign in to Tailscale: {auth_url}" if auth_url else "Sign in to Tailscale (run `tailscale up`)."
        action_required.append(ts_hint)

    missing_tools = [name for name, meta in final_report.get("tools", {}).items() if not meta.get("present")]
    if missing_tools:
        action_required.append(f"Missing prerequisites after setup: {', '.join(missing_tools)}.")
    whisper_ok = True if not cfg.enable_whisper else bool(whisper_pull.get("ok"))
    return {
        "ok": (not missing_tools) and bool(vlm_pull.get("ok")) and whisper_ok,
        "install_results": install_results,
        "ollama": ollama_state,
        "vlm_model": vlm_pull,
        "whisper_model": whisper_pull,
        "docker_running": bool(final_report.get("docker_running")),
        "tailscale_status": ts_state,
        "action_required": action_required,
        "preflight": final_report,
    }
