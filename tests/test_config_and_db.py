"""Tests for AppConfig persistence, prompt validation, SQLite state, and FTS5 search."""
from pathlib import Path
import pytest

from vaultpilot.config import (
    DEFAULT_SYSTEM_PROMPT,
    AppConfig,
    apply_config_updates,
    load_config,
    load_prompts,
    reset_prompts,
    save_config,
    save_prompts,
    validate_prompts,
)
from vaultpilot.db import ArchiveDatabase


def test_config_roundtrip_and_malformed_recovery(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.yaml"
    media_root = str(tmp_path / "media")
    cfg = AppConfig(source_mode="local", archive_dir=media_root, work_dir=str(tmp_path / "work"), vlm_model="qwen3-vl:4b")
    save_config(cfg, cfg_file)
    loaded = load_config(cfg_file)
    assert loaded.archive_dir == media_root
    assert loaded.vlm_model == "qwen3-vl:4b"
    assert loaded.enable_lossless_jpeg is False

    apply_config_updates(loaded, {"vlm_max_dim": 99999})
    assert loaded.vlm_max_dim == 2048
    with pytest.raises(ValueError):
        apply_config_updates(loaded, {"ollama_url": "ftp://invalid-scheme"})

    cfg_file.write_text("not: [valid: yaml", encoding="utf-8")
    recovered = load_config(cfg_file)
    assert recovered.vlm_model == "qwen3-vl:4b"


def test_prompt_validation_and_reset(tmp_path: Path) -> None:
    cfg = AppConfig(work_dir=str(tmp_path / "work"))
    errors = validate_prompts(DEFAULT_SYSTEM_PROMPT, "bad template missing tokens")
    assert len(errors) >= 4
    with pytest.raises(ValueError):
        save_prompts(cfg, DEFAULT_SYSTEM_PROMPT, "bad template")

    loaded = load_prompts(cfg)
    assert loaded["system_prompt"] == DEFAULT_SYSTEM_PROMPT
    assert "{rel_path}" in loaded["user_prompt"]

    save_prompts(cfg, DEFAULT_SYSTEM_PROMPT, loaded["user_prompt"] + "\nextra note", version="2")
    reset_data = reset_prompts(cfg)
    assert reset_data["version"] == "1"
    assert load_prompts(cfg)["version"] == "1"


def test_db_audit_retry_and_fts_punctuation_filters(tmp_path: Path) -> None:
    db = ArchiveDatabase(tmp_path / "work")
    db.upsert_audit_item("Pictures/2005/car.jpg", "abc123", 1024, "image", corrupt=False, mtime_ns=555)
    db.set_date_info("Pictures/2005/car.jpg", date_iso="2005-06-15", date_source="path")
    db.set_vlm_result("Pictures/2005/car.jpg", '{"summary":"Red car"}')
    db.upsert_audit_item("Pictures/2005/car.jpg", "abc123", 1024, "image", corrupt=False, mtime_ns=555)
    row = db.get_item("Pictures/2005/car.jpg")
    assert row is not None
    assert row["captioned"] == 1

    db.upsert_audit_item("Videos/clip.mp4", "vid999", 2048, "video", corrupt=False)
    db.set_whisper_result("Videos/clip.mp4", "", error_code="ffmpeg_audio_extract")
    vid_row = db.get_item("Videos/clip.mp4")
    assert vid_row is not None and vid_row["transcribed"] == 0
    assert db.clear_retryable_errors() == 1

    db.upsert_fts_entry(
        "Pictures/2005/car.jpg",
        "2005-06-15",
        ["Alex"],
        {"summary": "Red sedan parked in driveway", "detailed_description": "Sunny day", "tags": ["car", "driveway"], "ocr_text": ["2005"]},
        "",
        media_type="image",
    )
    assert len(db.search_fts("car 2005")) == 1
    assert len(db.search_fts("car-2005 (Alex): *!", year="2005", media_type="image")) == 1
    assert db.search_fts("car", year="1999", media_type="image") == []
    assert db.get_search_facets()["years"] == ["2005"]
