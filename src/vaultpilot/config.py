"""Configuration and prompt schema management for VaultPilot."""
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
import yaml

DEFAULT_SYSTEM_PROMPT = (
    "You are a precise family archive cataloger. Describe only what is directly visible "
    "in the image(s) and verified in the provided metadata/transcript. Never invent names, "
    "locations, or years not explicitly given or clearly readable inside the image. "
    "Return ONLY valid JSON matching the exact schema requested."
)

DEFAULT_USER_PROMPT = """Analyze this family archive item and return JSON for search indexing.

Known metadata:
- File: {rel_path}
- Date: {date_iso}
- Named people detected: {people}
- Video speech transcript excerpt: {transcript}

Return ONLY a JSON object with these exact keys:
{
  "summary": "1 to 2 clear sentences naming any known people, main action, objects, and setting.",
  "detailed_description": "Detailed factual description of foreground/background objects, clothing, vehicles, decor, lighting, weather, and activities.",
  "ocr_text": ["exact readable text from signs, banners, shirts, photo stamps, or cake writing"],
  "tags": ["10 to 25 lowercase single/two-word search keywords"],
  "setting": "indoor | outdoor | mixed | screen_or_scan",
  "event_type": "everyday | birthday | holiday | wedding | vacation | school | sports | portrait | unknown"
}"""

REQUIRED_PROMPT_PLACEHOLDERS = ("{rel_path}", "{date_iso}", "{people}", "{transcript}")


@dataclass
class AppConfig:
    """Persistent configuration for pipeline stages, paths, and local models."""

    source_mode: str = "local"
    rclone_remote: str = ""
    archive_dir: str = ""
    work_dir: str = ""
    immich_dir: str = ""
    immich_pg_dsn: str = ""
    immich_access_mode: str = "tailscale"
    immich_domain: str = ""
    backup_dir: str = ""
    ollama_url: str = "http://localhost:11434"
    vlm_model: str = "qwen3-vl:4b"
    vlm_max_dim: int = 896
    vlm_num_ctx: int = 4096
    whisper_model: str = "large-v3-turbo"
    enable_whisper: bool = True
    enable_lossless_jpeg: bool = False
    prompts_file: str = ""

    def resolved_work_dir(self) -> Path:
        # Return SSD working directory defaulting to ~/.vaultpilot/work.
        if self.work_dir:
            return Path(self.work_dir)
        return Path.home() / ".vaultpilot" / "work"

    def resolved_immich_dir(self) -> Path:
        # Return Immich compose directory defaulting to ~/.vaultpilot/immich.
        if self.immich_dir:
            return Path(self.immich_dir)
        return Path.home() / ".vaultpilot" / "immich"

    def resolved_prompts_file(self) -> Path:
        # Return path to YAML prompt template file inside work dir or explicit override.
        if self.prompts_file:
            return Path(self.prompts_file)
        return self.resolved_work_dir() / "prompts.yaml"


def default_config_path() -> Path:
    # Return default user config YAML path.
    return Path.home() / ".vaultpilot" / "config.yaml"


def load_config(path: Path | None = None) -> AppConfig:
    # Load YAML config into AppConfig, filling defaults for omitted fields.
    target = path or default_config_path()
    if not target.is_file():
        return AppConfig()
    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    valid_keys = set(asdict(AppConfig()).keys())
    filtered: dict[str, Any] = {key: setting_val for key, setting_val in raw.items() if key in valid_keys}
    return AppConfig(**filtered)


def save_config(cfg: AppConfig, path: Path | None = None) -> Path:
    # Persist AppConfig atomically to YAML file.
    target = path or default_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = target.with_suffix(".yaml.tmp")
    tmp_file.write_text(yaml.safe_dump(asdict(cfg), sort_keys=False), encoding="utf-8")
    tmp_file.replace(target)
    return target


def validate_prompts(system_prompt: str, user_prompt: str) -> list[str]:
    # Verify non-empty prompts and required template variables.
    errors: list[str] = []
    if len(system_prompt.strip()) < 20:
        errors.append("system_prompt must be at least 20 characters.")
    for token in REQUIRED_PROMPT_PLACEHOLDERS:
        if token not in user_prompt:
            errors.append(f"user_prompt missing required placeholder: {token}")
    return errors


def load_prompts(cfg: AppConfig) -> dict[str, str]:
    # Load local VLM prompt templates or initialize defaults cleanly.
    target = cfg.resolved_prompts_file()
    if not target.is_file():
        data = {"version": "1", "system_prompt": DEFAULT_SYSTEM_PROMPT, "user_prompt": DEFAULT_USER_PROMPT}
        save_prompts(cfg, data["system_prompt"], data["user_prompt"], version="1")
        return data
    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    return {
        "version": str(raw.get("version", "1")),
        "system_prompt": str(raw.get("system_prompt", DEFAULT_SYSTEM_PROMPT)),
        "user_prompt": str(raw.get("user_prompt", DEFAULT_USER_PROMPT)),
    }


def save_prompts(cfg: AppConfig, system_prompt: str, user_prompt: str, version: str = "1") -> Path:
    # Validate and atomically write local VLM prompts YAML.
    errors = validate_prompts(system_prompt, user_prompt)
    if errors:
        raise ValueError("; ".join(errors))
    target = cfg.resolved_prompts_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": version, "system_prompt": system_prompt, "user_prompt": user_prompt}
    tmp_file = target.with_suffix(".yaml.tmp")
    tmp_file.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8")
    tmp_file.replace(target)
    return target
