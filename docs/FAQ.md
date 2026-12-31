# Frequently Asked Questions

## Privacy and storage

### Does anything leave my computer?
Photos, videos and transcripts are sent only to the Ollama address in Settings, which is `http://localhost:11434` by default. If you point that at another machine, the header shows "AI: remote Ollama host". VaultPilot has no telemetry and no update check. Model downloads come from Ollama and Hugging Face. The Cloudflare and Caddy presets for Immich publish your Immich server to the internet; the Tailscale preset does not.

### What does it change in my archive?
It adds `.xmp` and `.srt` files next to your media and writes reports and its index to a work folder (default `.vaultpilot/work` inside your user home). It leaves photos and videos untouched. Two options in Setup are off by default and rewrite files when enabled: writing inferred folder dates into EXIF, and lossless JPEG optimizing. Keep a backup before enabling either option.

### What happens if another app already wrote `.xmp` files?
Existing external sidecar files remain untouched. VaultPilot skips writing its own sidecar for those files, lists them in `sidecar_conflicts.csv` inside the work folder, and still makes them searchable in the Search tab.

### How do I undo a run?
Delete the `.xmp` and `.srt` files it created and remove the work folder.

## Setup and usage

### Do I need Immich or a GPU?
Neither is required. Captions, transcripts and search work without Immich. On CPU, VaultPilot picks the smallest model and captioning is slow; try a small folder first.

### Is the Agent Bridge tab required?
No. It is an optional status endpoint for people who let an AI coding assistant watch a long run. It exposes counts and stage names without file names or media content. The rule file [AGENTS.md](../AGENTS.md) instructs assistants which paths to avoid.

### Is VaultPilot a password manager or a backup tool?
Neither. The "vault" is your photo archive. The backup copy feature copies new and changed files to a second drive and keeps existing files in the backup.

### Is AI used in this project?
Everything I build here is vibe-coded with AI coding agents, and I test that it all works. The project is covered by an automated test suite that runs on Windows, macOS and Linux for every change.

## Related Documentation

- [Project Overview](../README.md)
- [Installation Guide](INSTALLATION.md)
- [User Guide](USER_GUIDE.md)
