# Developer uv Installation

VaultPilot uses `uv` to manage Python 3.11+ dependencies cleanly across Windows, macOS, and Linux.

## Platform Steps

### Windows
```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

### macOS
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### Linux
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

After installing `uv`, sync dependencies in the repository root with `uv sync --dev`.

## Related Documentation

- [Project Overview](../README.md)
- [Installation Guide](INSTALLATION.md)
- [Developer Guide](DEVELOPMENT.md)
- [Security Policy](../SECURITY.md)
