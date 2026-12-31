<p align="center">
  <img src="assets/logo.png" alt="VaultPilot Logo" width="240" />
</p>

# VaultPilot

**Make a family photo and video archive searchable with local AI.**

[![Latest release](https://img.shields.io/github/v/release/DontKwo/vaultpilot?style=flat-square)](https://github.com/DontKwo/vaultpilot/releases/latest) [![CI](https://img.shields.io/github/actions/workflow/status/DontKwo/vaultpilot/ci.yml?branch=main&style=flat-square)](https://github.com/DontKwo/vaultpilot/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/github/license/DontKwo/vaultpilot?style=flat-square)](LICENSE) ![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux%20%7C%20Android%20%7C%20Web-informational?style=flat-square) [![Downloads](https://img.shields.io/github/downloads/DontKwo/vaultpilot/total?style=flat-square)](https://github.com/DontKwo/vaultpilot/releases)

VaultPilot reads a photo and video folder on your own computer. A local AI model writes a caption and tags for each photo and a transcript for each video, saved as small text files next to the originals. Immich and digiKam read those files, and VaultPilot has its own search. By default nothing leaves your computer and your photos and videos are only read.

---

## Download

| Platform | Download | How to Install |
| :--- | :--- | :--- |
| **Live Web App** | [Launch Online (No Install)](https://dontkwo.github.io/vaultpilot/) | Browser archive & prompt studio |
| **Windows** | [VaultPilot-Windows.zip](https://github.com/DontKwo/vaultpilot/releases/latest/download/VaultPilot-Windows.zip) | [Windows Install Steps](docs/INSTALLATION.md#windows) |
| **macOS** | [VaultPilot-macOS.dmg](https://github.com/DontKwo/vaultpilot/releases/latest/download/VaultPilot-macOS.dmg) | [macOS Install Steps](docs/INSTALLATION.md#macos) |
| **Linux** | [VaultPilot-Linux.tar.gz](https://github.com/DontKwo/vaultpilot/releases/latest/download/VaultPilot-Linux.tar.gz) | [Linux Install Steps](docs/INSTALLATION.md#linux) |
| **Android** | [VaultPilot-Android.apk](https://github.com/DontKwo/vaultpilot/releases/latest/download/VaultPilot-Android.apk) | [Android APK Guide](docs/APK_INSTALLATION.md) |

Browse release notes on [All Releases](https://github.com/DontKwo/vaultpilot/releases/latest).

---

## Screenshots

<p align="center">
  <img src="assets/screenshots/hero.png" alt="VaultPilot search results with thumbnails, captions and tags" width="760" />
</p>

---

## How to Use

1. Copy 20 to 50 photos and a short video into a test folder. Try that first, not your whole archive.
2. Open VaultPilot and choose the test folder on the Autopilot tab. The Setup tab shows which helper tools (Ollama, FFmpeg, ExifTool) are missing.
3. Click **Run Complete 1-Click Autopilot**. Pause and Stop work at any time, and the next run continues where it stopped.
4. Open the Search tab and type a word that should appear in one of the photos. Each captioned file now has an `.xmp` file beside it.

A GPU with 6 GB of memory or an Apple Silicon Mac is recommended. More answers are in the [Frequently Asked Questions](docs/FAQ.md).

---

## Key Features

- Each photo gets a description, tags and any readable text from a vision model that runs on your machine through Ollama.
- Videos get an `.srt` transcript, so you can search for what was said.
- Results are plain `.xmp` files next to your media. Remove VaultPilot and the captions stay.
- Originals are only read. Sidecar files from darktable, digiKam or Lightroom are never overwritten.
- Search by word, year or spoken phrase, with thumbnails.
- Optional Immich setup with your archive mounted read-only and Tailscale for private remote access.
- Duplicate and damaged files are listed in reports. Nothing is deleted.

---

## How it compares

| | VaultPilot | PhotoPrism | immich-analyze | digiKam |
| :-- | :-- | :-- | :-- | :-- |
| Captions from a local Ollama vision model | Yes | Yes | Yes | No |
| Speech transcripts for videos | Yes | No | No | No |
| Where captions live | `.xmp` files next to the media | PhotoPrism library | Immich database | `.xmp` sidecars or DB |
| Needs its own server or database | No | Yes | Immich API / PostgreSQL | No |
| Photo browsing, albums, sharing | No | Yes | Through Immich | Yes |

Sources: [PhotoPrism AI docs](https://docs.photoprism.app/user-guide/ai/), [immich-analyze](https://github.com/timasoft/immich-analyze), [digiKam features](https://www.digikam.org/about/features/), [Immich XMP sidecars](https://docs.immich.app/features/xmp-sidecars). Checked 2026-12-15. VaultPilot is an add-on for people who use Immich or digiKam. It is not a photo manager.

---

## Docker & Headless Server Mode

Build with `docker build -t vaultpilot .` and mount `/data/archive` and `/data/work` (`-p 8080:8080`, `-e VAULTPILOT_ALLOWED_HOSTS="vault.example.com"`), or run `vaultpilot --headless --host 0.0.0.0 --port 8080 --allowed-hosts vault.example.com`. Each web launch requires its injected `X-VaultPilot-Token` header on API requests.

---

## Documentation

### User Documentation
- [User Guide](docs/USER_GUIDE.md)
- [Installation Guide](docs/INSTALLATION.md)
- [Android APK Guide](docs/APK_INSTALLATION.md)
- [Frequently Asked Questions](docs/FAQ.md)

### Developer Documentation
- [Developer Guide](docs/DEVELOPMENT.md)
- [Developer uv Installation](docs/UV_INSTALLATION.md)
- [Changelog](docs/CHANGELOG.md)
- [Contributing](.github/CONTRIBUTING.md)

### AI & Technical Documentation
- [Agent Privacy & Coding Rules](AGENTS.md)

### Legal & Security Policies
- [Security Policy](SECURITY.md)
- [Third-Party Notices](THIRD_PARTY_NOTICES.md)
- [MIT License](LICENSE)

---

## Acknowledgement

Free and open source. If you use this code in a project, or build on a modified version, a credit to [DontKwo on GitHub](https://github.com/DontKwo) is much appreciated.

---

## Safety & Disclaimers

- **Official `main` Releases Only**: Only download executables from [DontKwo/vaultpilot](https://github.com/DontKwo/vaultpilot/releases/latest) (`main` branch). Never download forked builds unless you are certain they contain no malware; only the `main` release stream is maintained by the author.
- **OS Security Warnings**: Because binaries are unsigned, Windows SmartScreen and macOS Gatekeeper may flag downloaded executables. Bypassing security prompts is strictly at your own discretion; see [Installation Guide](docs/INSTALLATION.md).
- **AS-IS Disclaimer**: Provided "AS IS" under the [MIT License](LICENSE) with zero warranty or liability. Keep independent backups before running metadata tools on family media.
