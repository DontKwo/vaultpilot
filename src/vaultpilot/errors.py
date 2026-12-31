"""Typed error hierarchy for VaultPilot pipelines, storage, and airgap policies."""


class VaultPilotError(Exception):
    """Base error raised across VaultPilot services."""


class ToolMissingError(VaultPilotError):
    """Raised when a required external CLI binary is unavailable."""


class SubprocessFailedError(VaultPilotError):
    """Raised when an external command exits with an unexpected failure."""


class ArchiveValidationError(VaultPilotError):
    """Raised when archive, backup, or drive targets fail validation."""


class AirgapPolicyError(VaultPilotError):
    """Raised when a request or route violates the strict local privacy airgap."""
