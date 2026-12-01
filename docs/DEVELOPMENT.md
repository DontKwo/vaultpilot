# Developer Guide

## Architecture Overview
- `src/vaultpilot/config.py`: YAML configuration and local VLM prompt contract validator.
- `src/vaultpilot/db.py`: SQLite checkpoint state (`pipeline.db`) and FTS5 index (`archive_index.db`).
- `src/vaultpilot/preflight.py`: Cross-platform OS/GPU detection, VRAM sizing (`qwen3-vl:4b` on 6-8 GB GPUs), and gated installer plans.
- `src/vaultpilot/immich.py`: Read-only (`:ro`) Immich `docker-compose.yml` generator and read-only Postgres person lookup.
- `src/vaultpilot/media_ops.py`: SHA-256 manifest, integrity check, date inference, perceptual duplicates, and atomic `.xmp` sidecar writer.
- `src/vaultpilot/ai_ops.py`: Optional `rclone` pull, `ffmpeg` keyframe extraction, sequential `faster-whisper` transcription, and Ollama VLM requests.
- `src/vaultpilot/supervisor.py`: Strict telemetry redactor and pipeline control surface.
- `src/vaultpilot/gui/`: PyWebView desktop launcher, loopback HTTP API bridge, `--self-test`, and `--screenshot`.

## Development Commands
Run tests and GUI checks with `uv`:
```bash
uv run --no-project --with pillow --with imagehash --with pyyaml --with pywebview --with pytest python -m pytest -q
PYTHONPATH=src uv run --no-project --with pillow --with imagehash --with pyyaml --with pywebview python main.py --self-test
```

Build platform executables via PyInstaller:
```bash
uv run python scripts/build_executable.py
```

## Related Documentation

- [Project Overview](../README.md)
- [User Guide](USER_GUIDE.md)
- [Installation Guide](INSTALLATION.md)
- [Agent Privacy Rules](../AGENTS.md)
- [Security Policy](../SECURITY.md)
