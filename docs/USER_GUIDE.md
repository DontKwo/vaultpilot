# User Guide

VaultPilot orchestrates a local media archive workflow without uploading photos, videos, or audio transcripts to cloud AI servers.

## 0. One-Command CLI, Fresh-PC Agent Setup, or GUI Autopilot
- **Desktop GUI**: Open VaultPilot, select your **Archive Folder** on tab **0. 1-Click Autopilot** (and optional **Backup Drive**), and click **Run Complete 1-Click Autopilot**.
- **Fresh-PC Prerequisite Setup Only**:
  ```bash
  uv sync --no-dev
  uv run vaultpilot setup --auto --yes-system --apply-recommended
  ```
- **Single CLI Command**:
  ```bash
  vaultpilot autopilot --archive "media-archive" --backup "backup-archive" --mode tailscale --yes-system --verify-backup --redacted
  ```
- **Rerun Diffs Only (New Cloud Files, Renames, Metadata Edits, or Named Immich People)**:
  ```bash
  vaultpilot sync-diffs --redacted --verify-backup
  ```
- Everything runs incrementally: unchanged files stay skipped across `rclone --update`, Stage 0 `(size, mtime_ns)`, Stage 4 VLM, and `/FFT` backup mirrors. Renames preserve existing AI captions via SHA-256 and update `.xmp` + search paths automatically. Pass `--redacted` when delegating execution to a cloud AI assistant so mismatch filenames stay private.

## 1. Setup & Source Modes
- **Local Folder / External Drive**: Point directly to an existing photo/video directory (skips `rclone` completely).
- **Cloud Pull via rclone**: Stream a configured remote (for example `remote:photos`) directly onto your destination drive without caching on your OS drive.
- **Auto-Setup Tools & Pull AI Models**: Installs missing tools (`FFmpeg`, `ExifTool`, `Ollama`, optional `Docker`/`Tailscale`), starts `ollama serve`, pulls `qwen3-vl:4b`, and pre-caches `faster-whisper` weights cleanly in one step.

## 2. Server Presets, Tailscale & Drives
1. Open **3. Server & Drives** and pick **Private Tailnet HTTPS (Tailscale)** (recommended), **Local Only**, **Cloudflare Zero-Port Tunnel**, or **Cloud VPS / Domain HTTPS (Caddy)**.
2. Click **Start Immich Server** (`docker compose up -d` mounting your archive `:ro` read-only) and optionally **Publish on Tailscale** (`tailscale serve --bg http://127.0.0.1:2283`) for instant encrypted remote phone/laptop access without opening router ports.
3. Click **Inspect Drives** to verify free space and filesystem health (warns on FAT32 4 GB limit and keeps Immich Postgres off exFAT), or preview/run guarded formatting and verified multi-drive SHA-256 backup mirroring.
4. In Immich, add `/mnt/family` under **Administration -> External Libraries**, scan, and name recurring faces under **Explore -> People** so local AI captions include real names.

## 3. Run Sequential Local AI Enrichment
Open **2. Pipeline** and click **Run Full Pipeline**:
1. **Audit & Manifest (`stage0`)**: Computes SHA-256 checksums (`manifest.sha256`) and logs broken/zero-byte files.
2. **Date Normalizer (`stage1`)**: Backfills missing timestamps from folder/filename patterns (`1997-06`, `2026-02-13 Wedding`).
3. **Duplicate Scanner (`stage2`)**: Reports exact and perceptual (`pHash`) duplicates to `duplicates_report.csv` without deleting originals.
4. **Whisper Transcription (`stage3`)**: Extracts speech from videos (`large-v3-turbo`) to `.srt` + SQLite, then unloads GPU VRAM.
5. **Local Vision Captioning (`stage4`)**: Runs `qwen3-vl:4b` via Ollama on RAM-resized (`<= 896px`) frames with face names and transcript context.
6. **XMP & Search Index (`stage5`)**: Atomically writes `<file>.<ext>.xmp` sidecars and updates `archive_index.db` (FTS5) for instant multi-term queries such as `car 2005`.

## 4. Cloud AI Supervision (Privacy Airgap)
When you ask a cloud AI assistant (such as Antigravity) to refine prompts or monitor progress, it runs only:
- `vaultpilot supervisor status` (numeric progress, VRAM, stage, error codes; zero paths, names, OCR, or transcripts)
- `vaultpilot supervisor prompts --show` / `--set-system` / `--set-user`
- `vaultpilot supervisor control --action pause|resume|stop`

## Related Documentation

- [Project Overview](../README.md)
- [Installation Guide](INSTALLATION.md)
- [Developer Guide](DEVELOPMENT.md)
- [Agent Privacy Rules](../AGENTS.md)
- [Security Policy](../SECURITY.md)
