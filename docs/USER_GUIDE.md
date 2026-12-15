# User Guide

VaultPilot orchestrates a local media archive workflow without uploading photos, videos, or audio transcripts to cloud AI servers.

## 1. Autopilot and CLI Workflows

- Desktop GUI: Open VaultPilot, select your **Archive Folder** on tab **1. Autopilot** (and optional **Backup Drive Folder**), and click **Run Complete 1-Click Autopilot**.
- Fresh-PC prerequisite setup: run `uv sync --no-dev` then `uv run vaultpilot setup --auto --yes-system --apply-recommended`.
- Single CLI command: `vaultpilot autopilot --archive "media-archive" --backup "backup-archive" --mode tailscale --yes-system --verify-backup --redacted`.
- Incremental rerun: `vaultpilot sync-diffs --redacted --verify-backup` processes new and changed files only.
- Incremental behavior: unchanged files stay skipped across `rclone --update`, Stage 0 `(size, mtime_ns)`, Stage 4 VLM, and `/FFT` backup copies. Renames keep existing AI captions via SHA-256 and update `.xmp` and search paths automatically. Pass `--redacted` when delegating execution to a cloud AI assistant so mismatch filenames stay private.

## 2. Setup & Source Modes

- Local Folder / External Drive: Point directly to an existing photo/video directory (skips `rclone`).
- Cloud Pull via rclone: Stream a configured remote (for example `remote:photos`) directly onto your destination drive without caching on your OS drive.
- Auto-Setup Tools & Pull AI Models: Installs missing tools (`FFmpeg`, `ExifTool`, `Ollama`, optional `Docker`/`Tailscale`) only when confirmed, starts `ollama serve`, pulls `qwen3-vl:4b`, and pre-caches `faster-whisper` weights.

## 3. Run Sequential Local AI Enrichment

Open **3. Pipeline** and click **Run Full Pipeline**:

| Stage | Module | Behavior |
| :--- | :--- | :--- |
| Audit & Manifest (`stage0`) | `media_ops.py` | Computes SHA-256 checksums (`manifest.sha256`) and logs broken or zero-byte files. |
| Date Normalizer (`stage1`) | `media_ops.py` | Infers missing timestamps from folder/filename patterns (`1997-06`, `2026-02-13 Wedding`). |
| Duplicate Scanner (`stage2`) | `media_ops.py` | Reports exact and perceptual (`pHash`) duplicates to `duplicates_report.csv` without deleting originals. |
| Whisper Transcription (`stage3`) | `ai_ops.py` | Extracts speech from videos to `.srt` and SQLite, then unloads GPU VRAM. |
| Local Vision Captioning (`stage4`) | `ai_ops.py` | Runs Ollama on RAM-resized frames with transcript context. |
| XMP & Search Index (`stage5`) | `media_ops.py` | Atomically writes new `<file>.<ext>.xmp` sidecars (never overwriting foreign sidecars) and updates `archive_index.db` (FTS5). |

## 4. Immich & Drives

1. Open **4. Immich & Drives** and pick **Private Tailnet HTTPS (Tailscale)** (recommended), **Local Only**, **Cloudflare Zero-Port Tunnel**, or **Cloud VPS / Domain HTTPS (Caddy)**.
2. Click **Start Immich Server** (`docker compose up -d` mounting your archive `:ro` read-only) and optionally **Publish on Tailscale** (`tailscale serve --bg http://127.0.0.1:2283`) for encrypted remote access without opening router ports.
3. Click **Inspect Drives** to verify free space and filesystem health (warns on FAT32 4 GB limit and keeps Immich Postgres off exFAT), click **Copy Archive to Backup** to copy new and changed files without deleting from the backup, or preview guarded Windows-only formatting.

## 5. Search & 6. Agent Bridge

- Open **5. Search** to query your indexed archive by keyword, year, or media type with thumbnails and one-click folder reveal.
- Open **6. Agent Bridge** when letting an AI coding assistant monitor a long run via `vaultpilot supervisor status` or the loopback bridge (`127.0.0.1:8765`), which exposes counts, stage, VRAM, and error codes without file names or transcripts.

## Related Documentation

- [Project Overview](../README.md)
- [Installation Guide](INSTALLATION.md)
- [Frequently Asked Questions](FAQ.md)
- [Developer Guide](DEVELOPMENT.md)
- [Agent Privacy Rules](../AGENTS.md)
- [Security Policy](../SECURITY.md)
