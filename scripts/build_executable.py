"""Cross-platform PyInstaller standalone binary builder for VaultPilot."""
from pathlib import Path
import subprocess
import sys


def build_bundle() -> int:
    # Package main.py, GUI assets, Whisper VAD data, HEIC bindings, and brand icon.
    root = Path(__file__).resolve().parents[1]
    sep = ";" if sys.platform == "win32" else ":"
    icon_file = root / "assets" / ("icon.ico" if sys.platform == "win32" else "icon.png")

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--name",
        "VaultPilot",
        "--onefile" if sys.platform == "win32" else "--onedir",
        "--windowed",
        "--paths",
        str(root / "src"),
        "--add-data",
        f"{root / 'src' / 'vaultpilot' / 'gui'}{sep}vaultpilot/gui",
        "--add-data",
        f"{root / 'assets'}{sep}assets",
        "--collect-data",
        "faster_whisper",
        "--hidden-import",
        "pillow_heif",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "playwright",
    ]
    if icon_file.is_file():
        cmd.extend(["--icon", str(icon_file)])
    cmd.append(str(root / "main.py"))

    res = subprocess.run(cmd, cwd=str(root), check=False)
    return int(res.returncode)


if __name__ == "__main__":
    sys.exit(build_bundle())
