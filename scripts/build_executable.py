"""Cross-platform PyInstaller standalone binary builder for VaultPilot."""
from pathlib import Path
import subprocess
import sys


def build_bundle() -> int:
    # Package main.py, GUI assets, the Whisper runtime, HEIC bindings, and brand icon as a folder build.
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
        "--onedir",
        "--windowed",
        "--paths",
        str(root / "src"),
        "--add-data",
        f"{root / 'src' / 'vaultpilot' / 'gui'}{sep}vaultpilot/gui",
        "--add-data",
        f"{root / 'assets' / 'icon.ico'}{sep}assets",
        "--add-data",
        f"{root / 'assets' / 'icon.png'}{sep}assets",
        "--add-data",
        f"{root / 'assets' / 'logo.png'}{sep}assets",
        "--collect-data",
        "faster_whisper",
        "--hidden-import",
        "faster_whisper",
        "--hidden-import",
        "ctranslate2",
        "--hidden-import",
        "pillow_heif",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "_pytest",
        "--exclude-module",
        "playwright",
        "--exclude-module",
        "scipy",
        "--exclude-module",
        "pywt",
        "--exclude-module",
        "imagehash",
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "tkinter",
        "--exclude-module",
        "_tkinter",
        "--exclude-module",
        "unittest",
        "--exclude-module",
        "pydoc",
        "--exclude-module",
        "test",
        "--exclude-module",
        "pygments",
        "--exclude-module",
        "setuptools",
        "--exclude-module",
        "pkg_resources",
    ]
    if sys.platform.startswith("linux"):
        cmd.extend(
            [
                "--hidden-import",
                "webview.platforms.gtk",
                "--hidden-import",
                "gi",
                "--hidden-import",
                "gi.repository.Gtk",
                "--hidden-import",
                "gi.repository.WebKit2",
                "--hidden-import",
                "gi.repository.GLib",
                "--collect-submodules",
                "gi",
            ]
        )
    if icon_file.is_file():
        cmd.extend(["--icon", str(icon_file)])
    cmd.append(str(root / "main.py"))

    res = subprocess.run(cmd, cwd=str(root), check=False)
    return int(res.returncode)


if __name__ == "__main__":
    sys.exit(build_bundle())
