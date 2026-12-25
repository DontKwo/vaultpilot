"""Tests for portable drive mode, WebVTT subtitle tracks, HTTP range streaming, and viewer metadata edits."""
import json
from pathlib import Path
from PIL import Image
import urllib.error
import urllib.request

import pytest

from vaultpilot.cli import main as cli_main
from vaultpilot.config import AppConfig, load_config, save_config
from vaultpilot.db import ArchiveDatabase
from vaultpilot.gui.api import VaultPilotApi
from vaultpilot.gui.server import start_local_server
from vaultpilot.media_ops import segments_to_vtt, srt_to_vtt
from vaultpilot.portable import build_offline_viewer_html, prepare_portable_drive_bundle


def test_portable_work_dir_resolution_and_drive_letter_portability(tmp_path: Path) -> None:
    drive_root = tmp_path / "ExternalDrive"
    drive_root.mkdir()
    cfg = AppConfig(archive_dir=str(drive_root), portable_mode=True)
    assert cfg.resolved_work_dir() == drive_root / ".vaultpilot" / "work"

    vault_cfg_path = drive_root / ".vaultpilot" / "config.yaml"
    portable_cfg = AppConfig(archive_dir=".", work_dir=".vaultpilot/work", portable_mode=True)
    save_config(portable_cfg, vault_cfg_path)
    loaded = load_config(vault_cfg_path)
    assert Path(loaded.archive_dir) == drive_root.resolve()
    assert Path(loaded.work_dir) == (drive_root / ".vaultpilot" / "work").resolve()


def test_webvtt_conversion_and_transcript_segments_persistence(tmp_path: Path) -> None:
    vtt = segments_to_vtt([{"start": 1.25, "end": 4.5, "text": "Happy birthday"}])
    assert vtt.startswith("WEBVTT")
    assert "00:00:01.250 --> 00:00:04.500" in vtt
    assert "Happy birthday" in srt_to_vtt("1\n00:00:01,250 --> 00:00:04,500\nHappy birthday\n")

    work = tmp_path / "work"
    db = ArchiveDatabase(work)
    db.upsert_audit_item("2023/party.mp4", "vidhash1", 4096, "video", corrupt=False)
    db.set_whisper_result(
        "2023/party.mp4",
        "Happy birthday Sam",
        segments=[{"start": 0.5, "end": 3.0, "text": "Happy birthday Sam"}],
    )
    db.set_people_json("2023/party.mp4", ["Sam"])
    db.set_vlm_result(
        "2023/party.mp4",
        '{"summary":"Sam cutting cake","tags":["birthday","cake"],"event_type":"birthday"}',
    )
    db.upsert_fts_entry(
        "2023/party.mp4",
        "2023-05-01",
        ["Sam"],
        {"summary": "Sam cutting cake", "tags": ["birthday", "cake"], "event_type": "birthday"},
        "Happy birthday Sam",
        media_type="video",
    )

    detail = db.get_item_detail("2023/party.mp4")
    assert detail is not None
    assert detail["transcript_segments"][0]["start"] == 0.5
    assert db.search_fts("", person="Sam", tag="cake")[0]["rel_path"] == "2023/party.mp4"


def test_http_media_range_subtitles_and_metadata_editor(tmp_path: Path) -> None:
    archive = tmp_path / "Archive"
    work = tmp_path / "Work"
    (archive / "2024").mkdir(parents=True)
    video_path = archive / "2024" / "clip.mp4"
    video_bytes = b"0123456789ABCDEF" * 64
    video_path.write_bytes(video_bytes)
    photo_path = archive / "2024" / "pic.jpg"
    Image.new("RGB", (120, 80), color=(20, 80, 160)).save(photo_path, format="JPEG")

    cfg_path = tmp_path / "config.yaml"
    save_config(AppConfig(archive_dir=str(archive), work_dir=str(work), portable_mode=False), cfg_path)
    db = ArchiveDatabase(work)
    db.upsert_audit_item("2024/clip.mp4", "sha1", len(video_bytes), "video", corrupt=False)
    db.set_whisper_result("2024/clip.mp4", "Hello archive", segments=[{"start": 0.0, "end": 2.0, "text": "Hello archive"}])
    db.upsert_fts_entry("2024/clip.mp4", "2024-06-01", [], {"summary": "Test clip", "tags": ["test"]}, "Hello archive", media_type="video")

    api = VaultPilotApi(config_path=cfg_path)
    detail_res = api.get_media_detail("2024/clip.mp4")
    assert detail_res["ok"] is True
    edit_res = api.update_item_metadata(
        "2024/clip.mp4",
        {"people": ["Jordan"], "tags": ["family", "summer"], "summary": "Jordan speaking", "event_type": "vacation"},
    )
    assert edit_res["ok"] is True
    assert Path(f"{video_path}.xmp").is_file()
    assert "Jordan" in Path(f"{video_path}.xmp").read_text(encoding="utf-8")

    server, url, live_api = start_local_server(config_path=cfg_path)
    token = str(getattr(live_api, "api_token", ""))
    try:
        req = urllib.request.Request(f"{url}/media?rel=2024/clip.mp4&token={token}", headers={"Range": "bytes=0-9"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert resp.status == 206
            assert resp.read() == video_bytes[:10]
            assert resp.headers.get("Content-Range") == f"bytes 0-9/{len(video_bytes)}"

        with urllib.request.urlopen(f"{url}/subtitles?rel=2024/clip.mp4&token={token}", timeout=10) as sub_resp:
            vtt_body = sub_resp.read().decode("utf-8")
            assert "WEBVTT" in vtt_body
            assert "Hello archive" in vtt_body

        # Path traversal escaping archive_dir must return 404.
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(f"{url}/media?rel=../config.yaml&token={token}", timeout=10)
        assert exc.value.code == 404
    finally:
        server.shutdown()


def test_portable_drive_bundle_html_escaping_and_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    archive = tmp_path / "USBDrive"
    (archive / "2023").mkdir(parents=True)
    Image.new("RGB", (64, 64), color=(100, 150, 50)).save(archive / "2023" / "yard.jpg", format="JPEG")

    cfg = AppConfig(archive_dir=str(archive), portable_mode=True)
    db = ArchiveDatabase(cfg.resolved_work_dir())
    db.upsert_audit_item("2023/yard.jpg", "sha_yard", 512, "image", corrupt=False)
    db.set_people_json("2023/yard.jpg", ["Taylor"])
    db.set_vlm_result("2023/yard.jpg", '{"summary":"Garden </script><script>alert(1)</script>","tags":["garden"]}')
    db.upsert_fts_entry("2023/yard.jpg", "2023-08-12", ["Taylor"], {"summary": "Garden", "tags": ["garden"]}, "", media_type="image")

    cfg_path = tmp_path / "global_config.yaml"
    save_config(cfg, cfg_path)
    assert cli_main(["--config", str(cfg_path), "portable", "--archive", str(archive), "--redacted"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert "viewer_html" not in payload

    viewer_html = (archive / "VaultPilot_Library.html").read_text(encoding="utf-8")
    assert "</script><script>alert(1)" not in viewer_html
    assert (archive / "Launch_VaultPilot.bat").is_file()
    assert (archive / "Launch_VaultPilot.sh").is_file()
    assert (archive / ".vaultpilot" / "config.yaml").is_file()

    # Check HTML builder handles script closing tags safely directly.
    raw_html = build_offline_viewer_html([{"rel_path": "a.jpg", "vlm": {"summary": "</script>"}}])
    assert "<\\/script>" in raw_html
    assert prepare_portable_drive_bundle(cfg, redacted=True)["indexed_items"] >= 1


def test_browse_folder_without_pywebview_returns_headless_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_path = tmp_path / "config.yaml"
    save_config(AppConfig(work_dir=str(tmp_path / "work")), cfg_path)
    api = VaultPilotApi(config_path=cfg_path)
    monkeypatch.setattr("importlib.util.find_spec", lambda name: None if name == "webview" else object())
    res = api.browse_folder()
    assert res["ok"] is False
    assert res["headless"] is True
