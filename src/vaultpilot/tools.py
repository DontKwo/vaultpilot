"""Cross-platform binary resolution for GUI-launched and WinGet/Homebrew-installed tools."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
from typing import Any


def no_window_popen_kwargs() -> dict[str, Any]:
    # Suppress transient console window flashes when launching background tools on Windows.
    if os.name == "nt":
        return {"creationflags": int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))}
    return {}


def _windows_candidate_dirs() -> list[Path]:
    dirs: list[Path] = []
    specs = (
        ("LOCALAPPDATA", ("Programs", "Ollama")),
        ("LOCALAPPDATA", ("Microsoft", "WinGet", "Links")),
        ("LOCALAPPDATA", ("Microsoft", "WindowsApps")),
        ("ProgramFiles", ("Docker", "Docker", "resources", "bin")),
        ("ProgramFiles", ("Tailscale",)),
        ("ProgramFiles(x86)", ("Tailscale",)),
        ("ProgramFiles", ("OliverBetz", "ExifTool")),
        ("ProgramData", ("chocolatey", "bin")),
    )
    for env_key, rel_parts in specs:
        base_val = os.environ.get(env_key, "")
        if base_val:
            cand = Path(base_val).joinpath(*rel_parts)
            if cand.is_dir():
                dirs.append(cand)
    return dirs


def _posix_candidate_dirs() -> list[Path]:
    if platform.system().lower() == "darwin":
        cands = [
            Path("/opt/homebrew/bin"),
            Path("/usr/local/bin"),
            Path("/Applications/Docker.app/Contents/Resources/bin"),
            Path("/Applications/Tailscale.app/Contents/MacOS"),
        ]
    else:
        cands = [Path("/usr/local/bin"), Path("/usr/bin"), Path("/snap/bin")]
    return [d for d in cands if d.is_dir()]


def _winget_find(exe_names: list[str]) -> str | None:
    local_app = os.environ.get("LOCALAPPDATA", "")
    if not local_app:
        return None
    winget_root = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
    if not winget_root.is_dir():
        return None
    wanted = set(exe_names)
    for root, _, files in os.walk(winget_root):
        for fname in files:
            if fname in wanted:
                return str(Path(root) / fname)
    return None


def resolve_tool(name: str) -> str | None:
    # Locate external executable via PATH, OS package managers, and WinGet/Homebrew folders.
    found = shutil.which(name)
    if found:
        return found

    sys_name = platform.system().lower()
    if sys_name == "windows":
        exe_names = [f"{name}.exe"]
        if name == "exiftool":
            exe_names.append("exiftool(-k).exe")
        elif name == "tailscale":
            exe_names.append("Tailscale.exe")
        for base in _windows_candidate_dirs():
            for exe in exe_names:
                cand = base / exe
                if cand.is_file():
                    return str(cand)
        return _winget_find(exe_names)

    for base in _posix_candidate_dirs():
        cand = base / name
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def build_tool_env() -> dict[str, str]:
    # Build child environment preserving existing PATH plus Homebrew/WinGet discovered tool dirs.
    env = os.environ.copy()
    extra_dirs: list[str] = []
    if platform.system().lower() == "windows":
        extra_dirs.extend(str(p) for p in _windows_candidate_dirs())
    else:
        extra_dirs.extend(str(p) for p in _posix_candidate_dirs())
    cur_path = env.get("PATH", "")
    existing = set(cur_path.split(os.pathsep)) if cur_path else set()
    additions = [d for d in extra_dirs if d not in existing]
    if additions:
        env["PATH"] = os.pathsep.join([*additions, cur_path]) if cur_path else os.pathsep.join(additions)
    return env
