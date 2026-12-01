# Installation Guide

VaultPilot ships standalone binaries for Windows, macOS, and Linux, plus source execution via `uv`.

## Platform Installation

### Windows
1. Download `VaultPilot-Windows.exe` from the [Latest Release](https://github.com/DontKwo/vaultpilot/releases/latest).
2. Double-click `VaultPilot-Windows.exe` to open the desktop launcher.
3. Open **1. Setup & Tools** and click **Install** next to any missing dependency (`FFmpeg`, `ExifTool`, `Ollama`, `Docker Desktop`, and optionally `rclone` or `faster-whisper`). System-level installs prompt for explicit confirmation.

### macOS
1. Download `VaultPilot-macOS.dmg` from the [Latest Release](https://github.com/DontKwo/vaultpilot/releases/latest).
2. Drag `VaultPilot.app` into `/Applications` and launch it.
3. Install missing dependencies via Homebrew (`brew`) using the built-in preflight panel.

### Linux
1. Download `VaultPilot-Linux.tar.gz` from the [Latest Release](https://github.com/DontKwo/vaultpilot/releases/latest).
2. Extract the archive and run `./VaultPilot` (or run headless via `vaultpilot --headless`).
3. Ensure `libwebkit2gtk-4.1` / `python3-gi` is present for desktop WebView windows, or use `--headless` to open the dashboard in your browser.

## Safety & Disclaimers

- **Official `main` Releases Only**: Only download executables from `DontKwo/vaultpilot` (`main` branch). Never download forked builds unless you have verified the source code yourself; only the `main` release stream is maintained by the author.
- **OS SmartScreen & Gatekeeper Prompts**: VaultPilot binaries are distributed without commercial code-signing certificates, so Windows SmartScreen or macOS Gatekeeper may show security warnings. Bypassing these prompts is strictly at your own discretion.
- **AS-IS Disclaimer**: Provided "AS IS" under the [MIT License](../LICENSE) with zero warranty or liability. Always test against a small backup copy before running metadata writes across primary drives.

## Related Documentation

- [Project Overview](../README.md)
- [User Guide](USER_GUIDE.md)
- [Developer Guide](DEVELOPMENT.md)
- [Developer uv Installation](UV_INSTALLATION.md)
- [Security Policy](../SECURITY.md)
