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

1. **Preflight & Source**: Launch VaultPilot, choose **Local Folder** or **Cloud Pull via rclone**, and install missing local tools (`FFmpeg`, `ExifTool`, `Ollama`, `Docker Desktop`, optional `faster-whisper`) with one click.
2. **Start Immich & Name Faces**: Open **3. Immich & Backup** to mount your archive read-only (`:ro`), browse at `http://localhost:2283`, and label recurring family faces in **Explore -> People**.
3. **Run Local AI Pipeline**: Run audit/SHA-256 manifest, folder date inference, perceptual duplicate flagging, sequential Whisper speech transcripts, `qwen3-vl:4b` scene descriptions/OCR, and `.xmp` sidecar + SQLite FTS5 indexing.
4. **Cloud AI Bridge (Optional)**: Let a cloud agent inspect progress or refine prompt templates strictly through `vaultpilot supervisor status` without ever reading media files, names, or transcripts.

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
