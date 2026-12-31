# Installation Guide

VaultPilot ships standalone binaries for Windows, macOS, and Linux, plus source execution via `uv`.

## Platform Installation

### Windows
1. Download `VaultPilot-Windows.zip` from the [Latest Release](https://github.com/DontKwo/vaultpilot/releases/latest).
2. Right-click the zip, choose Extract All, open the `VaultPilot` folder and double-click `VaultPilot.exe`.
3. SmartScreen: choose More info, then Run anyway.
4. Open **2. Setup** and click **Install** next to any missing dependency (`FFmpeg`, `ExifTool`, `Ollama`, `Docker Desktop`, and optionally `rclone` or `faster-whisper`). System-level installs prompt for explicit confirmation.

### macOS
1. Download `VaultPilot-macOS.dmg` from the [Latest Release](https://github.com/DontKwo/vaultpilot/releases/latest).
2. Drag `VaultPilot.app` into `/Applications` and launch it.
3. On macOS 15 or later, open the app once, then go to System Settings > Privacy & Security and click Open Anyway.
4. Install missing dependencies via Homebrew (`brew`) using the built-in setup tab.

### Linux
1. Download `VaultPilot-Linux.tar.gz` from the [Latest Release](https://github.com/DontKwo/vaultpilot/releases/latest).
2. Run `./VaultPilot/VaultPilot`. Without GTK WebKit the dashboard opens in your browser. On a server use `./VaultPilot/VaultPilot --headless --port 8600`.
3. Over SSH, forward the dashboard port:

```bash
./VaultPilot/VaultPilot --headless --port 8600
# On your laptop:
ssh -L 8600:127.0.0.1:8600 you@server
```

Then open `http://localhost:8600`.

### Android & Live Web
- **Android APK**: Download `VaultPilot-Android.apk` from the [Latest Release](https://github.com/DontKwo/vaultpilot/releases/latest) and follow the [Android APK Installation Guide](APK_INSTALLATION.md).
- **Live Web App**: Open [VaultPilot Web Edition](https://dontkwo.github.io/vaultpilot/) for interactive archive search, prompt preview, and client-side inspection without installing local binaries.

## Verifying a download

Builds are not code signed yet. Each release includes `SHA256SUMS.txt` so you can verify a download.

### Windows
Run `Get-FileHash .\VaultPilot-Windows.zip -Algorithm SHA256` in PowerShell and compare the result with the matching line in `SHA256SUMS.txt`.

### macOS
Run `shasum -a 256 VaultPilot-macOS.dmg` in Terminal and compare.

### Linux
Run `sha256sum -c SHA256SUMS.txt --ignore-missing` in the download folder.

## Safety & Disclaimers

- **Official `main` Releases Only**: Only download executables from `DontKwo/vaultpilot` (`main` branch). Never download forked builds unless you have verified the source code yourself; only the `main` release stream is maintained by the author.
- **OS SmartScreen & Gatekeeper Prompts**: VaultPilot binaries are distributed without commercial code-signing certificates, so Windows SmartScreen or macOS Gatekeeper may show security warnings. Bypassing these prompts is strictly at your own discretion.
- **AS-IS Disclaimer**: Provided "AS IS" under the [MIT License](../LICENSE) with zero warranty or liability. Always test against a small backup copy before running metadata writes across primary drives.

## Related Documentation

- [Project Overview](../README.md)
- [Android APK Installation Guide](APK_INSTALLATION.md)
- [User Guide](USER_GUIDE.md)
- [Developer Guide](DEVELOPMENT.md)
- [Developer uv Installation](UV_INSTALLATION.md)
- [Security Policy](../SECURITY.md)
