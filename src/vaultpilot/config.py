"""Configuration and prompt schema management for VaultPilot."""
from dataclasses import asdict, dataclass
import importlib
from pathlib import Path
import shutil
import sys
import threading
from typing import Any


def _load_yaml() -> Any:
    return importlib.import_module("yaml")

_CONFIG_IO_LOCK = threading.Lock()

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
- Output language: {language}

Return ONLY a JSON object with these exact keys:
{
  "summary": "1 to 2 clear sentences in {language} naming any known people, main action, objects, and setting.",
  "detailed_description": "Detailed factual description in {language} of foreground/background objects, clothing, vehicles, decor, lighting, weather, and activities.",
  "ocr_text": ["exact readable text from signs, banners, shirts, photo stamps, or cake writing"],
  "tags": ["10 to 25 lowercase single/two-word search keywords in {language}"],
  "setting": "indoor | outdoor | mixed | screen_or_scan",
  "event_type": "everyday | birthday | holiday | wedding | vacation | school | sports | portrait | unknown"
}"""

REQUIRED_PROMPT_PLACEHOLDERS = ("{rel_path}", "{date_iso}", "{people}", "{transcript}")

CAPTION_LANGUAGE_PRESETS: dict[str, str] = {
    "en": "English",
    "es": "Spanish",
    "de": "German",
}


@dataclass
class AppConfig:
    """Persistent configuration for pipeline stages, server presets, and local models."""

    source_mode: str = "local"
    rclone_remote: str = ""
    archive_dir: str = ""
    work_dir: str = ""
    immich_dir: str = ""
    immich_pg_dsn: str = ""
    immich_access_mode: str = "tailscale"
    immich_domain: str = ""
    cloudflare_tunnel_token: str = ""
    backup_dir: str = ""
    ollama_url: str = "http://localhost:11434"
    vlm_model: str = "qwen3-vl:4b"
    vlm_max_dim: int = 896
    vlm_num_ctx: int = 4096
    whisper_model: str = "large-v3-turbo"
    enable_whisper: bool = True
    enable_lossless_jpeg: bool = False
    write_exif_dates: bool = False
    auto_mirror_backup: bool = False
    autopilot_include_immich: bool = False
    portable_mode: bool = True
    prompts_file: str = ""
    ui_theme: str = "system"
    caption_language: str = "en"
    merge_existing_sidecars: bool = False
    immich_url: str = "http://127.0.0.1:2283"
    immich_api_key: str = ""
    write_immich_captions: bool = False
    allowed_hosts: str = ""

    def resolved_work_dir(self) -> Path:
        # Return configured work directory, portable drive folder <archive>/.vaultpilot/work, or user home default.
        if self.work_dir:
            return Path(self.work_dir)
        if self.portable_mode and self.archive_dir:
            return Path(self.archive_dir) / ".vaultpilot" / "work"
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


def unreadable_copy_path(target: Path) -> Path:
    # Return where an unparseable config file is kept.
    return target.with_name(f"{target.name}.unreadable")


def _atomic_write_yaml(target: Path, payload: dict[str, Any], allow_unicode: bool = False) -> Path:
    # Write YAML atomically under _CONFIG_IO_LOCK with owner-only POSIX mode.
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = target.with_suffix(".yaml.tmp")
    with _CONFIG_IO_LOCK:
        yaml_mod = _load_yaml()
        tmp_file.write_text(yaml_mod.safe_dump(payload, sort_keys=False, allow_unicode=allow_unicode), encoding="utf-8")
        tmp_file.replace(target)
        if not sys.platform.startswith("win"):
            target.chmod(0o600)
    return target


def _resolve_portable_paths(cfg: AppConfig, cfg_target: Path) -> AppConfig:
    # Resolve drive-relative '.' paths inside <archive>/.vaultpilot/config.yaml across changing drive letters.
    if cfg_target.parent.name != ".vaultpilot":
        return cfg
    drive_root = cfg_target.parent.parent.resolve()
    if cfg.archive_dir.strip() in {".", "./"}:
        cfg.archive_dir = str(drive_root)
    if cfg.work_dir and not Path(cfg.work_dir).is_absolute():
        cfg.work_dir = str((drive_root / cfg.work_dir).resolve())
    return cfg


def load_config(path: Path | None = None) -> AppConfig:
    # Load YAML config into AppConfig, filling defaults safely for omitted or malformed entries.
    target = path or default_config_path()
    yaml_mod = _load_yaml()
    with _CONFIG_IO_LOCK:
        if not target.is_file():
            return AppConfig()
        try:
            raw = yaml_mod.safe_load(target.read_text(encoding="utf-8"))
        except yaml_mod.YAMLError:
            keep = unreadable_copy_path(target)
            if not keep.exists():
                shutil.copy2(target, keep)
            return AppConfig()
    if not isinstance(raw, dict):
        return AppConfig()
    valid_keys = set(asdict(AppConfig()).keys())
    filtered: dict[str, Any] = {key: setting_val for key, setting_val in raw.items() if key in valid_keys}
    return _resolve_portable_paths(AppConfig(**filtered), target)


def apply_config_updates(cfg: AppConfig, updates: dict[str, Any]) -> AppConfig:
    # Validate and apply typed settings updates to an AppConfig instance.
    for key, value in updates.items():
        if not hasattr(cfg, key):
            continue
        if key == "vlm_max_dim":
            cfg.vlm_max_dim = max(256, min(2048, int(value)))
        elif key == "vlm_num_ctx":
            cfg.vlm_num_ctx = max(1024, min(32768, int(value)))
        elif key == "ollama_url":
            url_str = str(value).strip()
            if url_str and not url_str.startswith(("http://", "https://")):
                raise ValueError("ollama_url must start with http:// or https://")
            cfg.ollama_url = url_str or "http://localhost:11434"
        elif key == "ui_theme":
            if str(value) not in {"system", "light", "dark"}:
                raise ValueError("ui_theme must be system, light or dark")
            cfg.ui_theme = str(value)
        elif key == "caption_language":
            lang_code = str(value).strip().lower() or "en"
            if lang_code not in CAPTION_LANGUAGE_PRESETS:
                raise ValueError(f"caption_language must be one of: {', '.join(sorted(CAPTION_LANGUAGE_PRESETS))}")
            cfg.caption_language = lang_code
        elif key == "immich_url":
            immich_url = str(value).strip()
            if immich_url and not immich_url.startswith(("http://", "https://")):
                raise ValueError("immich_url must start with http:// or https://")
            cfg.immich_url = immich_url or "http://127.0.0.1:2283"
        elif isinstance(getattr(cfg, key), bool):
            setattr(cfg, key, bool(value))
        else:
            setattr(cfg, key, str(value).strip())
    return cfg


def save_config(cfg: AppConfig, path: Path | None = None) -> Path:
    # Persist AppConfig atomically to YAML file.
    target = path or default_config_path()
    return _atomic_write_yaml(target, asdict(cfg))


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
    yaml_mod = _load_yaml()
    try:
        with _CONFIG_IO_LOCK:
            raw = yaml_mod.safe_load(target.read_text(encoding="utf-8"))
    except yaml_mod.YAMLError:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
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
    payload = {"version": version, "system_prompt": system_prompt, "user_prompt": user_prompt}
    return _atomic_write_yaml(target, payload, allow_unicode=True)


def reset_prompts(cfg: AppConfig) -> dict[str, str]:
    # Reset local VLM prompt templates back to verified schema defaults.
    save_prompts(cfg, DEFAULT_SYSTEM_PROMPT, DEFAULT_USER_PROMPT, version="1")
    return {"version": "1", "system_prompt": DEFAULT_SYSTEM_PROMPT, "user_prompt": DEFAULT_USER_PROMPT}
