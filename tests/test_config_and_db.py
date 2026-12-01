"""Tests for AppConfig persistence, prompt validation, SQLite state, and FTS5 search."""
from pathlib import Path
import pytest

from vaultpilot.config import (
    DEFAULT_SYSTEM_PROMPT,
    AppConfig,
    load_config,
    load_prompts,
    save_config,
    save_prompts,
    validate_prompts,
)
from vaultpilot.db import ArchiveDatabase


def test_config_roundtrip(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.yaml"
    media_root = str(tmp_path / "media")
    cfg = AppConfig(source_mode="local", archive_dir=media_root, work_dir=str(tmp_path / "work"), vlm_model="qwen3-vl:4b")
    save_config(cfg, cfg_file)
    loaded = load_config(cfg_file)
    assert loaded.archive_dir == media_root
    assert loaded.vlm_model == "qwen3-vl:4b"
    assert loaded.enable_lossless_jpeg is False


def test_prompt_validation_rejects_missing_placeholders(tmp_path: Path) -> None:
    cfg = AppConfig(work_dir=str(tmp_path / "work"))
    errors = validate_prompts(DEFAULT_SYSTEM_PROMPT, "bad template missing tokens")
    assert len(errors) >= 4
    with pytest.raises(ValueError):
        save_prompts(cfg, DEFAULT_SYSTEM_PROMPT, "bad template")

    loaded = load_prompts(cfg)
    assert loaded["system_prompt"] == DEFAULT_SYSTEM_PROMPT
    assert "{rel_path}" in loaded["user_prompt"]


def test_db_audit_preserve_hash_and_fts_search(tmp_path: Path) -> None:
    db = ArchiveDatabase(tmp_path / "work")
    db.upsert_audit_item("Pictures/2005/car.jpg", "abc123", 1024, "image", corrupt=False)
    db.set_date_info("Pictures/2005/car.jpg", date_iso="2005-06-15", date_source="path")
    db.set_vlm_result("Pictures/2005/car.jpg", '{"summary":"Red car"}')
    # Same SHA should not erase existing downstream flags
    db.upsert_audit_item("Pictures/2005/car.jpg", "abc123", 1024, "image", corrupt=False)
    row = db.get_item("Pictures/2005/car.jpg")
    assert row is not None
    assert row["captioned"] == 1

    db.upsert_fts_entry(
        "Pictures/2005/car.jpg",
        "2005-06-15",
        ["Alex"],
        {"summary": "Red sedan parked in driveway", "detailed_description": "Sunny day", "tags": ["car", "driveway"], "ocr_text": ["2005"]},
        "",
    )
    hits = db.search_fts("car 2005")
    assert len(hits) == 1
    assert hits[0]["rel_path"] == "Pictures/2005/car.jpg"
    assert hits[0]["people"] == "Alex"
