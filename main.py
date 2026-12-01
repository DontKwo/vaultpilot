"""Root executable entrypoint for VaultPilot PyInstaller and local runs."""
import sys

from vaultpilot.cli import main

if __name__ == "__main__":
    sys.exit(main())
