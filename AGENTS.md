# VaultPilot Agent Rules

## Privacy Airgap (Mandatory for Cloud AI)
Cloud AI assistants (such as Antigravity, Claude Code, or Codex) orchestrate prompts and monitor pipeline health, and MUST NEVER read, inspect, upload, or parse user media or extracted personal content:
- Never open or read image/video files (`.jpg`, `.jpeg`, `.png`, `.heic`, `.mp4`, `.mov`, `.avi`, `.mkv`, `.webp`, `.raw`).
- Never read generated sidecars, subtitles, or archive databases (`.xmp`, `.srt`, `.vtt`, `archive_index.db`, `duplicates_report.csv`, `corrupt_report.csv`).
- Use ONLY the sanitized supervisor interface or HTTP airgap bridge:
  - `vaultpilot supervisor status` (returns counts, stage, ETA, VRAM metrics, and numeric error histograms without paths or text)
  - `vaultpilot supervisor serve` (binds `127.0.0.1:8765` with zero media or search endpoints for isolated cloud agents)
  - `vaultpilot supervisor prompts --show` / `vaultpilot supervisor prompts --set-system` / `--set-user`
  - `vaultpilot supervisor control --action pause|resume|stop`

## Coding Standards
- Python 3.11+ with explicit parameter and return type annotations on every function.
- Keep comments concise (`<= 2` lines); write only for current behavior and avoid dead code.
- Validate changes with `uv run pytest` and strict repository linting before pushing.
