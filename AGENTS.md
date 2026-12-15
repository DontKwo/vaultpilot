# VaultPilot Agent Rules & Setup Playbook

## 1. Strict Privacy Airgap (Mandatory for Cloud AI Agents)
Cloud AI assistants (Antigravity, Claude Code, Codex, Cursor, Copilot, or Gemini CLI) orchestrate setup and monitor progress ONLY. They MUST NEVER read, view, open, list, or transmit user media or personal text:

### Strictly Forbidden
- Never open, view, decode, thumbnail, or read any photo/video file (`.jpg`, `.jpeg`, `.png`, `.heic`, `.webp`, `.tif`, `.tiff`, `.bmp`, `.raw`, `.mp4`, `.mov`, `.avi`, `.mkv`, `.m4v`, `.wmv`).
- Never list directories, glob, or inspect filenames inside the user's `archive_dir`, `backup_dir`, or `rclone` remotes (`ls`, `dir`, `tree`, `find`, `Get-ChildItem`, `rclone ls`, `rclone lsd`, `exiftool`, `ffprobe` against user media paths).
- Never read generated metadata or reports (`.xmp`, `.srt`, `.vtt`, `pipeline.db`, `archive_index.db`, `manifest.sha256`, `duplicates_report.csv`, `corrupt_report.csv`, `audio_cache/`, `keyframes_cache/`) and never query `immich_postgres` directly.
- Never run `vaultpilot search`, never call GUI endpoints `/api/search`, `/thumb`, or `/api/logs`, and never pass `--screenshot` when user media folders are configured.
- Always pass `--redacted` on `vaultpilot autopilot`, `vaultpilot run`, or `vaultpilot storage mirror` so mismatch filenames never print to stdout.

### Permitted Sanitized Commands Only
- `vaultpilot setup` / `vaultpilot setup --auto --yes-system --apply-recommended` (tool installs, GPU sizing, Ollama/Whisper model pulls, Docker/Tailscale checks).
- `vaultpilot storage drives` (drive letters/mounts, filesystems, and free GB only).
- `vaultpilot configure` (writes settings to `config.yaml` without reading archive folders).
- `vaultpilot immich generate|up|tailscale-up` (writes read-only `:ro` compose and manages containers/Tailscale Serve).
- `vaultpilot autopilot --redacted` / `vaultpilot sync-diffs --redacted` / `vaultpilot storage mirror --redacted`.
- `vaultpilot supervisor status|prompts|control|serve` (returns redacted numeric counts, stage, ETA, VRAM metrics, and error code counts only).

## 2. Fresh-PC Setup Playbook (From Cloned Repo)
When asked to clone and set up VaultPilot on a fresh Windows, macOS, or Linux workstation:

1. **Install `uv` & Python Dependencies** (no media paths touched):
   - Verify `uv` is installed (`powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"` on Windows, or `curl -LsSf https://astral.sh/uv/install.sh | sh` on macOS/Linux).
   - Inside the repository root, run `uv sync --no-dev`.
2. **Auto-Install Prerequisites & Pull Local Models**:
   - Run `uv run vaultpilot setup --auto --yes-system --apply-recommended`.
   - Inspect the JSON fields `docker_running`, `tailscale_status`, `vlm_model_ready`, `whisper_model`, and `action_required`.
   - Note: `apply_recommended` selects `qwen3-vl:4b` + `large-v3-turbo` on 6 to 8 GB GPUs (RTX 3060 Ti) and starts local `ollama serve`.
3. **Report Interactive OS Steps to the User** (when listed in `action_required`):
   - If `docker_running` is `false`, ask the user to start Docker Desktop (or Linux `docker` service) and complete its first-run prompt.
   - If `tailscale_status.running` is `false`, share `tailscale_status.auth_url` (or ask the user to run `tailscale up`) so they can authenticate their Tailnet.
4. **Configure Archive Path (Optional / Only When User Provides Paths)**:
   - Save settings without inspecting folder contents: `uv run vaultpilot configure --archive "<user-archive-path>" --backup "<user-backup-path>" --mode tailscale --auto-models`.
   - Launch the desktop/headless UI (`uv run vaultpilot` or `uv run vaultpilot --headless`), or run the full pipeline cleanly with `--redacted` (`uv run vaultpilot autopilot --redacted --yes-system --verify-backup`).

## 3. Coding Standards
- Python 3.11+ with explicit parameter and return type annotations on every function.
- Keep comments concise (`<= 2` lines); write only for current behavior and avoid dead code.
- Validate changes with `uv run pytest` and strict repository linting before pushing.
