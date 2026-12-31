# Developer Guide

## Architecture Overview
- `src/vaultpilot/config.py`: YAML configuration and local VLM prompt contract validator.
- `src/vaultpilot/db.py`: SQLite checkpoint state (`pipeline.db`) and FTS5 index (`archive_index.db`).
- `src/vaultpilot/preflight.py`: Cross-platform OS/GPU detection, VRAM sizing (`qwen3-vl:4b` on 6-8 GB GPUs), and gated installer plans.
- `src/vaultpilot/immich.py`: Read-only (`:ro`) Immich `docker-compose.yml` generator and read-only Postgres person lookup.
- `src/vaultpilot/media_ops.py`: SHA-256 manifest, integrity check, date inference, bucketed perceptual duplicates, thumbnails, and safe `.xmp` sidecar writer.
- `src/vaultpilot/ai_ops.py`: Optional `rclone` pull, `ffmpeg` keyframe extraction, sequential `faster-whisper` transcription, and Ollama VLM requests.
- `src/vaultpilot/supervisor.py`: Same-origin sanitized telemetry redactor and pipeline control surface.
- `src/vaultpilot/gui/`: Loopback HTTP API bridge, `--headless` server, `--self-test`, and `--screenshot`, serving the built React UI from `ui/`.
- `ui/`: Astryx React 19 + TypeScript web interface compiled into `src/vaultpilot/gui/dist`.
- `src-tauri/`: Native Tauri v2 desktop wrapper managing the local Python worker cleanly without console flashes.

## Development Setup

```bash
git clone https://github.com/DontKwo/vaultpilot
cd vaultpilot
uv sync --dev
npm --prefix ui ci
npm --prefix ui run build
uv run python -m playwright install chromium
```

## Test Commands

```bash
uv run pytest -q              # unit suite
uv run pytest -q -m ui_full   # browser test of every control
```

Tests must use `tmp_path`. Never point a test at a real photo folder, run an installer, or call the format function with a valid token.

## Run From Source

```bash
uv run vaultpilot --config ./dev-config.yaml            # desktop window
uv run vaultpilot --config ./dev-config.yaml --headless # browser at the printed URL
```

Use a `--config` file whose folders point at test data.

Build platform executables via PyInstaller:

```bash
uv run python scripts/build_executable.py
```

Releases are cut by pushing a `vX.Y.Z` tag.

## Related Documentation

- [Project Overview](../README.md)
- [User Guide](USER_GUIDE.md)
- [Installation Guide](INSTALLATION.md)
- [Changelog](CHANGELOG.md)
- [Agent Privacy Rules](../AGENTS.md)
- [Security Policy](../SECURITY.md)
