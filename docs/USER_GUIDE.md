# User Guide

VaultPilot orchestrates a local media archive workflow without uploading photos, videos, or audio transcripts to cloud AI servers.

## 1. Choose Source Mode
- **Local Folder / External Drive**: Point directly to an existing photo/video directory (skips `rclone` completely).
- **Cloud Pull via rclone**: Stream a configured remote (for example `remote:photos`) directly onto your destination drive without caching on your OS drive.

## 2. Launch Immich & Name Family Faces
1. Open **3. Immich & Backup** and click **Generate & Start Immich** (requires Docker). Your archive mounts read-only (`:ro`) into Immich at `http://localhost:2283`.
2. In Immich, add `/mnt/family` under **Administration -> External Libraries** and scan.
3. Under **Explore -> People**, name recurring family face clusters so local AI captions use real names.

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
