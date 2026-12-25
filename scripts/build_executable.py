"""Cross-platform PyInstaller headless worker + Tauri v2 desktop assembler for VaultPilot."""
from pathlib import Path
import shutil
import subprocess
import sys


def _assemble_macos_app(root: Path, worker_dir: Path, tauri_bin: Path, icon_file: Path) -> None:
    app_dir = root / "dist" / "VaultPilot.app"
    macos_dir = app_dir / "Contents" / "MacOS"
    frameworks_dir = app_dir / "Contents" / "Frameworks"
    res_dir = app_dir / "Contents" / "Resources"
    if app_dir.exists():
        shutil.rmtree(app_dir)
    macos_dir.mkdir(parents=True, exist_ok=True)
    res_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(tauri_bin, macos_dir / "VaultPilot")
    (macos_dir / "VaultPilot").chmod(0o755)
    shutil.copytree(worker_dir, macos_dir, dirs_exist_ok=True)
    internal_dir = macos_dir / "_internal"
    if internal_dir.is_dir():
        shutil.move(str(internal_dir), str(frameworks_dir))
        internal_dir.symlink_to("../Frameworks")
    if icon_file.is_file():
        shutil.copy2(icon_file, res_dir / "icon.png")
    plist = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0"><dict>\n'
        "<key>CFBundleName</key><string>VaultPilot</string>\n"
        "<key>CFBundleIdentifier</key><string>com.dontkwo.vaultpilot</string>\n"
        "<key>CFBundleExecutable</key><string>VaultPilot</string>\n"
        "<key>CFBundlePackageType</key><string>APPL</string>\n"
        "<key>NSHighResolutionCapable</key><true/>\n"
        "</dict></plist>\n"
    )
    (app_dir / "Contents" / "Info.plist").write_text(plist, encoding="utf-8")


def build_bundle() -> int:
    # Package headless vaultpilot-worker via PyInstaller alongside the compiled Tauri v2 desktop binary.
    root = Path(__file__).resolve().parents[1]
    sep = ";" if sys.platform == "win32" else ":"
    icon_file = root / "assets" / ("icon.ico" if sys.platform == "win32" else "icon.png")
    dist_gui = root / "src" / "vaultpilot" / "gui" / "dist"
    if not (dist_gui / "index.html").is_file():
        npm_bin = shutil.which("npm.cmd" if sys.platform == "win32" else "npm") or "npm"
        subprocess.run([npm_bin, "--prefix", str(root / "ui"), "run", "build"], cwd=str(root), check=True)

    pyinstaller_cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--name",
        "vaultpilot-worker",
        "--onedir",
        "--paths",
        str(root / "src"),
        "--add-data",
        f"{dist_gui}{sep}vaultpilot/gui/dist",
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
    ]
    excluded = [
        "webview",
        "gi",
        "Gtk",
        "WebKit2",
        "qtpy",
        "pytest",
        "_pytest",
        "playwright",
        "scipy",
        "pywt",
        "imagehash",
        "matplotlib",
        "tkinter",
        "_tkinter",
        "unittest",
        "pydoc",
        "test",
        "pygments",
        "setuptools",
        "pkg_resources",
    ]
    for mod_name in excluded:
        pyinstaller_cmd.extend(["--exclude-module", mod_name])
    if sys.platform == "win32":
        pyinstaller_cmd.append("--windowed")
    if icon_file.is_file():
        pyinstaller_cmd.extend(["--icon", str(icon_file)])
    pyinstaller_cmd.append(str(root / "src" / "vaultpilot" / "cli.py"))

    res = subprocess.run(pyinstaller_cmd, cwd=str(root), check=False)
    if res.returncode != 0:
        return int(res.returncode)

    worker_dir = root / "dist" / "vaultpilot-worker"
    bundle_dir = root / "dist" / "VaultPilot"
    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)
    shutil.copytree(worker_dir, bundle_dir)

    tauri_name = "VaultPilot.exe" if sys.platform == "win32" else "VaultPilot"
    tauri_bin = root / "target" / "release" / tauri_name
    if tauri_bin.is_file():
        shutil.copy2(tauri_bin, bundle_dir / tauri_name)
        if not sys.platform.startswith("win"):
            (bundle_dir / tauri_name).chmod(0o755)
        if sys.platform == "darwin":
            _assemble_macos_app(root, worker_dir, tauri_bin, root / "assets" / "icon.png")
    return 0


if __name__ == "__main__":
    sys.exit(build_bundle())
