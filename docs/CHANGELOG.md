# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/).

## [0.4.0] - Unreleased

### Security
- The dashboard API and the agent bridge answer only same-origin requests from this computer. Cross-site pages and DNS rebinding hosts get 403.
- API responses redact the Cloudflare tunnel token and Postgres DSN. Config and `.env` files are written with mode 600 on macOS and Linux.

### Fixed
- XMP sidecars written by other apps (darktable, digiKam, Lightroom) are never overwritten. Skipped files are listed in `sidecar_conflicts.csv`.
- Pause and Stop commit checkpoint progress after each stage write.
- Search finds words with accents and other non-ASCII letters.
- A settings file that cannot be read is preserved at `config.yaml.unreadable` before defaults load.
- Drive health handles exFAT and FAT32 Immich directories without error.
- Backup copy reports real copied and skipped file counts without a 4-hour timeout.
- Packaged downloads include `faster-whisper` and its native runtime so transcription runs directly from the release archive.
- The self-test runs Chromium/Edge headless in an isolated profile directory with a 60 s timeout.

### Changed
- Every tool install needs the "allow installs" tick. Nothing is installed without it.
- Drive formatting is Windows only and refuses any drive that holds the archive, backup, work or Immich folder.
- Windows release archive uses `VaultPilot-Windows.zip` (onedir bundle for fast startup).
- Duplicate detection scales to large archives.
- The header shows whether the AI endpoint is on this machine.
- "Mirror" is renamed to "Copy Archive to Backup" and leaves existing files in the backup untouched.
- Releases are cut from tags and ship `SHA256SUMS.txt` and an SBOM.

### Added
- Native Tauri v2 desktop host with React 19 UI across Desktop, Web preview, and Android.
- Built-in Media Library & Video Transcript Viewer supporting HTTP Range video streaming (`/media`), WebVTT closed captions (`/subtitles` + `.vtt` sidecars), interactive clickable timestamped transcripts, full technical/EXIF/AI metadata inspection, Person/Tag filters, and live People/Tag/Summary editing persisted back to SQLite FTS5 and `.xmp` sidecars.
- Self-contained portable drive mode (`portable_mode` and `vaultpilot portable`) storing the index inside `<archive>/.vaultpilot/work`, generating `VaultPilot_Library.html` offline viewer and `Launch_VaultPilot.bat/.sh` drive launchers, and making Docker Immich strictly optional.
- Light theme and a theme button.
- Thumbnails in search results.
- `vaultpilot --version`, `--port` for `--headless`, and a browser fallback when no window backend exists.

## [0.3.2] - 2026-12-01

Last release of the 0.3 line. It overwrites existing XMP sidecars from other apps and its local API accepts cross-site requests. Use 0.4.0 or later.

## Related Documentation

- [Project Overview](../README.md)
- [Installation Guide](INSTALLATION.md)
- [Developer Guide](DEVELOPMENT.md)
