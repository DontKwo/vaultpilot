# Third-Party Notices and Provenance

## Bundled Python Dependencies
VaultPilot uses permissive open-source Python packages installed at build/runtime:
- `Pillow` (HPND License)
- `pillow-heif` (Apache-2.0 / LGPL-3.0 libheif bindings)
- `ImageHash` (BSD-2-Clause License)
- `PyYAML` (MIT License)
- `pywebview` (BSD-3-Clause License)
- `faster-whisper` (MIT License)

## External Local Tools (Fetched Only When Requested)
VaultPilot does not bundle proprietary external CLI binaries. When authorized by the user in preflight setup, it locates or installs upstream open-source tools via OS package managers (`winget`, `Homebrew`, `apt`):
- `Immich` (AGPL-3.0 / MIT via Docker containers)
- `Ollama` (MIT License)
- `FFmpeg` / `FFprobe` (LGPL / GPL)
- `ExifTool` (Artistic / GPL)
- `rclone` (MIT License)
- `Docker` (Apache-2.0 / Docker Desktop terms)

Each external tool remains governed by its respective upstream license.

## Related Documentation

- [Project Overview](README.md)
- [User Guide](docs/USER_GUIDE.md)
- [Installation Guide](docs/INSTALLATION.md)
- [Security Policy](SECURITY.md)
- [MIT License](LICENSE)
