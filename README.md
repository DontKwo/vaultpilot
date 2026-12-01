<p align="center">
  <img src="assets/logo.png" alt="VaultPilot Logo" width="220" />
</p>

# VaultPilot

**Cross-platform local media archive orchestrator for Immich, Ollama vision tagging, Whisper transcripts, and sanitized AI supervision.**

VaultPilot turns an unindexed photo and video collection (whether already on a local drive or pulled via `rclone`) into a private, searchable library without sending media files to cloud AI centers.

---

## Download

| Platform | Download | How to Install |
| :--- | :--- | :--- |
| **Windows** | [VaultPilot-Windows.exe](https://github.com/DontKwo/vaultpilot/releases/latest/download/VaultPilot-Windows.exe) | [Windows Install Steps](docs/INSTALLATION.md#windows) |
| **macOS** | [VaultPilot-macOS.dmg](https://github.com/DontKwo/vaultpilot/releases/latest/download/VaultPilot-macOS.dmg) | [macOS Install Steps](docs/INSTALLATION.md#macos) |
| **Linux** | [VaultPilot-Linux.tar.gz](https://github.com/DontKwo/vaultpilot/releases/latest/download/VaultPilot-Linux.tar.gz) | [Linux Install Steps](docs/INSTALLATION.md#linux) |

---

## Screenshots

<p align="center">
  <img src="assets/screenshots/01_main.png" alt="VaultPilot Desktop Interface" width="760" />
</p>

---

## How to Use

1. **1-Click GUI (`VaultPilot`)**: Open VaultPilot, pick your **Archive Folder** (plus optional **Backup Drive**), and click **Run Complete 1-Click Autopilot** on tab `0. 1-Click Autopilot`.
2. **1-Command CLI (`vaultpilot autopilot`)**: Run `vaultpilot autopilot --archive "<folder>" --backup "<backup>" --mode tailscale --yes-system` to inspect drives, auto-install tools/models, start Immich + Tailscale HTTPS, transcribe videos, tag scenes, and verify backups in one shot.
3. **Name Faces & Search**: Open the Immich Web UI (`http://localhost:2283` or your `https://*.ts.net` URL) to label people in **Explore -> People**, or search instantly inside **4. Search** by year, media type, person, object, OCR text, or speech transcript.
4. **Cloud AI Agent Setup & Airgap**: Clone the repo and ask your AI assistant (Antigravity, Claude Code, Codex, or Gemini CLI) to run setup. Built-in [AGENTS.md](AGENTS.md), [CLAUDE.md](CLAUDE.md), and [GEMINI.md](GEMINI.md) rules enforce a strict privacy boundary (never opening or listing your photos/videos) and restrict monitoring to `vaultpilot supervisor status` or `vaultpilot supervisor serve` (`127.0.0.1:8765`).

---

## Key Features

- **Zero Cloud Media Exposure**: Images, videos, and transcripts stay on local hardware (`qwen3-vl:4b` + `faster-whisper`).
- **Standard XMP Sidecars**: Writes Immich- and digiKam-compatible `<file>.<ext>.xmp` sidecars so enriched descriptions travel across backup drives.
- **Sequential 8 GB VRAM Execution**: Unloads Whisper before invoking Ollama vision models and resizes frames strictly in memory.
- **Lossless Defaults**: Never runs lossy re-encoding on vintage photos or home videos.

---

## Documentation

### User Documentation
- [User Guide](docs/USER_GUIDE.md)
- [Installation Guide](docs/INSTALLATION.md)

### Developer Documentation
- [Developer Guide](docs/DEVELOPMENT.md)
- [Developer uv Installation](docs/UV_INSTALLATION.md)

### AI & Technical Documentation
- [Agent Privacy & Coding Rules](AGENTS.md)

### Legal & Security Policies
- [Security Policy](SECURITY.md)
- [Third-Party Notices](THIRD_PARTY_NOTICES.md)
- [MIT License](LICENSE)

---

## Safety & Disclaimers

- **Official `main` Releases Only**: Only download executables from [DontKwo/vaultpilot](https://github.com/DontKwo/vaultpilot/releases/latest) (`main` branch). Never download forked builds unless you are certain they contain no malware; only the `main` release stream is maintained by the author.
- **OS Security Warnings**: Because binaries are unsigned, Windows SmartScreen and macOS Gatekeeper may flag downloaded executables. Bypassing security prompts is strictly at your own discretion; see [Installation Guide](docs/INSTALLATION.md).
- **AS-IS Disclaimer**: Provided "AS IS" under the [MIT License](LICENSE) with zero warranty or liability. Keep independent backups before running metadata tools on family media.
