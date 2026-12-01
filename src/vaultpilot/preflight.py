"""Cross-platform hardware detection, dependency check, and install plan builder."""
import importlib.util
import logging
import os
import platform
import shutil
import subprocess
import sys
from typing import Any

_LOGGER = logging.getLogger(__name__)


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
    if shutil.which("nvidia-smi"):
        try:
            res = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            line = res.stdout.strip().splitlines()[0] if res.stdout.strip() else ""
            if "," in line:
                name, mb_str = [p.strip() for p in line.split(",", 1)]
                return name, round(float(mb_str) / 1024.0, 2)
        except Exception as exc:
            _LOGGER.debug("NVIDIA GPU check skipped: %s", exc)
    if detect_platform() == "macos" and platform.machine().lower() in ("arm64", "aarch64"):
        try:
            res = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=3, check=False)
            if res.stdout.strip().isdigit():
                mem_gb = round(int(res.stdout.strip()) / (1024**3), 2)
                return "Apple Silicon Unified", mem_gb
        except Exception as exc:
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


def _find_tool(name: str) -> str | None:
    # Check PATH plus standard OS package install locations.
    found = shutil.which(name)
    if found:
        return found
    if detect_platform() == "windows":
        winget_root = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages")
        if os.path.isdir(winget_root):
            target = f"{name}.exe"
            for root, _, files in os.walk(winget_root):
                if target in files:
                    return os.path.join(root, target)
    return None


def inspect_tools(source_mode: str = "local", include_whisper: bool = True) -> dict[str, Any]:
    # Audit required and optional external binaries plus faster-whisper availability.
    os_name = detect_platform()
    gpu_name, vram_gb = detect_gpu_vram_gb()
    required = ["ffmpeg", "ffprobe", "exiftool", "ollama", "docker"]
    if source_mode == "rclone":
        required.append("rclone")

    tools: dict[str, dict[str, Any]] = {}
    for tool in required:
        path = _find_tool(tool)
        tools[tool] = {"present": path is not None, "path": path or ""}

    whisper_ok = False
    if include_whisper:
        whisper_ok = importlib.util.find_spec("faster_whisper") is not None or _find_tool("whisper") is not None
    tools["faster-whisper"] = {"present": whisper_ok, "path": "python-module" if whisper_ok else ""}

    return {
        "platform": os_name,
        "gpu_name": gpu_name,
        "vram_gb": vram_gb,
        "recommended": recommend_models(vram_gb),
        "tools": tools,
        "install_plan": build_install_plan(tools, os_name=os_name, include_whisper=include_whisper),
    }


_INSTALL_COMMANDS: dict[str, dict[str, tuple[list[str], bool, str]]] = {
    "windows": {
        "ffmpeg": (["winget", "install", "-e", "--id", "Gyan.FFmpeg", "--accept-package-agreements", "--accept-source-agreements"], False, "FFmpeg & FFprobe"),
        "ffprobe": (["winget", "install", "-e", "--id", "Gyan.FFmpeg", "--accept-package-agreements", "--accept-source-agreements"], False, "FFmpeg & FFprobe"),
        "exiftool": (["winget", "install", "-e", "--id", "OliverBetz.ExifTool", "--accept-package-agreements", "--accept-source-agreements"], False, "ExifTool"),
        "ollama": (["winget", "install", "-e", "--id", "Ollama.Ollama", "--accept-package-agreements", "--accept-source-agreements"], False, "Ollama local AI runner"),
        "rclone": (["winget", "install", "-e", "--id", "Rclone.Rclone", "--accept-package-agreements", "--accept-source-agreements"], False, "rclone cloud transfer"),
        "docker": (["winget", "install", "-e", "--id", "Docker.DockerDesktop", "--accept-package-agreements", "--accept-source-agreements"], True, "Docker Desktop (system install)"),
    },
    "macos": {
        "ffmpeg": (["brew", "install", "ffmpeg"], False, "FFmpeg & FFprobe"),
        "ffprobe": (["brew", "install", "ffmpeg"], False, "FFmpeg & FFprobe"),
        "exiftool": (["brew", "install", "exiftool"], False, "ExifTool"),
        "ollama": (["brew", "install", "ollama"], False, "Ollama local AI runner"),
        "rclone": (["brew", "install", "rclone"], False, "rclone cloud transfer"),
        "docker": (["brew", "install", "--cask", "docker"], True, "Docker Desktop (cask install)"),
    },
    "linux": {
        "ffmpeg": (["sudo", "apt-get", "install", "-y", "ffmpeg"], True, "FFmpeg & FFprobe"),
        "ffprobe": (["sudo", "apt-get", "install", "-y", "ffmpeg"], True, "FFmpeg & FFprobe"),
        "exiftool": (["sudo", "apt-get", "install", "-y", "libimage-exiftool-perl"], True, "ExifTool"),
        "rclone": (["sudo", "apt-get", "install", "-y", "rclone"], True, "rclone cloud transfer"),
        "ollama": (["sh", "-c", "curl -fsSL https://ollama.com/install.sh | sh"], True, "Ollama local AI runner"),
        "docker": (["sudo", "apt-get", "install", "-y", "docker.io", "docker-compose-plugin"], True, "Docker Engine + Compose"),
    },
}


def build_install_plan(tools: dict[str, dict[str, Any]], os_name: str, include_whisper: bool) -> list[dict[str, Any]]:
    # Build deduplicated OS-appropriate install steps flagging privileged operations.
    plan: list[dict[str, Any]] = []
    seen_cmds: set[tuple[str, ...]] = set()
    os_map = _INSTALL_COMMANDS.get(os_name, _INSTALL_COMMANDS["linux"])

    for name, info in tools.items():
        if info.get("present"):
            continue
        if name == "faster-whisper" and include_whisper:
            cmd = [sys.executable, "-m", "pip", "install", "faster-whisper>=1.1.0"]
            plan.append({"tool": name, "label": "faster-whisper (Python)", "cmd": cmd, "requires_confirm": False})
            continue
        if name in os_map:
            cmd, needs_confirm, label = os_map[name]
            key = tuple(cmd)
            if key not in seen_cmds:
                seen_cmds.add(key)
                plan.append({"tool": name, "label": label, "cmd": cmd, "requires_confirm": needs_confirm})
    return plan


def execute_install_step(step: dict[str, Any], confirmed: bool = False) -> dict[str, Any]:
    # Run one install step after verifying confirmation for system/privileged installs.
    if step.get("requires_confirm") and not confirmed:
        return {"ok": False, "tool": step.get("tool", ""), "message": "User confirmation required for system-level install."}
    cmd = list(step["cmd"])
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=600, check=False)
    return {
        "ok": res.returncode == 0,
        "tool": step.get("tool", ""),
        "returncode": res.returncode,
        "stdout": res.stdout[-1500:],
        "stderr": res.stderr[-1500:],
    }
