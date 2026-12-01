# Security Policy

## Supported Versions & Official Releases

| Version / Branch | Supported | Notes |
| :--- | :--- | :--- |
| `main` (Latest `vX.Y.Z` Release) | Yes | Actively maintained official release stream |
| Forks, Mirrors, and Older Tags | No | Unverified and unsupported |

Official binaries are distributed exclusively from `DontKwo/vaultpilot` on GitHub (`main` branch and official [Releases](https://github.com/DontKwo/vaultpilot/releases/latest)).

- **Fork Safety Warning**: Do **not** download or run installers or executables from forked repositories or third-party mirrors unless you have verified the source code yourself and confirmed they contain no malware. Only `DontKwo/vaultpilot` `main` builds are maintained by the author.
- **OS Security Prompts**: Because VaultPilot is published without paid commercial code-signing certificates, Windows SmartScreen and macOS Gatekeeper may flag downloaded binaries as unrecognized. Bypass those prompts strictly at your own discretion; see [Installation Guide](docs/INSTALLATION.md).

## Local Privacy & Airgap Guarantees

- All AI inference (`Ollama`, `faster-whisper`, `Immich`) runs strictly on local hardware.
- `vaultpilot supervisor status` emits numeric telemetry and error codes only, never file paths, filenames, people names, OCR text, or speech transcripts.
- Media mounts in generated Immich Docker Compose files use `:ro` read-only permissions.

## Warranty & Liability Disclaimer

VaultPilot is provided "AS IS" under the [MIT License](LICENSE), without warranty of any kind. Always keep independent backups before running batch metadata tools against family archives.

## Reporting a Vulnerability

Open a [Private Vulnerability Report](https://github.com/DontKwo/vaultpilot/security/advisories/new) on GitHub without disclosing exploit details publicly.

## Related Documentation

- [Project Overview](README.md)
- [User Guide](docs/USER_GUIDE.md)
- [Installation Guide](docs/INSTALLATION.md)
- [Developer Guide](docs/DEVELOPMENT.md)
- [Third-Party Notices](THIRD_PARTY_NOTICES.md)
- [MIT License](LICENSE)
