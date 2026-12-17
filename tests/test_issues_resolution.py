"""Tests covering CLI/pipeline/storage/server/Immich issue fixes."""
from http.client import HTTPConnection
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest
from vaultpilot import cli
from vaultpilot.ai_ops import _render_user_prompt
from vaultpilot.config import DEFAULT_USER_PROMPT, AppConfig
from vaultpilot.db import ArchiveDatabase
from vaultpilot.gui.server import start_local_server
from vaultpilot.immich import (
    DEFAULT_IMMICH_VERSION,
    fetch_people_from_immich_docker,
    generate_immich_files,
    sync_captions_to_immich_api,
)
from vaultpilot.media_ops import build_xmp_sidecar_xml, remove_own_sidecars, run_stage0_audit, run_stage5_xmp_and_fts
from vaultpilot.orchestrator import preview_pipeline_dry_run, run_full_pipeline
from vaultpilot.storage import verify_archive_backup


def test_cli_run_returns_nonzero_on_failed_stage(tmp_path: Path) -> None:
    # Pipeline run CLI exits with code 1 when summary reports ok=False (#2).
    cfg_path = tmp_path / "cfg.json"
    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    work_dir = tmp_path / "work"
    rc_cfg = cli.main(["--config", str(cfg_path), "configure", "--archive", str(archive_dir), "--work", str(work_dir)])
    assert rc_cfg == 0
    with patch("vaultpilot.cli.run_full_pipeline", return_value={"ok": False, "vlm": {"ok": False, "message": "Ollama down"}}):
        rc = cli.main(["--config", str(cfg_path), "run"])
    assert rc == 1


def test_dry_run_preview_and_cli_leave_archive_untouched(tmp_path: Path) -> None:
    # Dry-run estimates work without creating .xmp sidecars or archive writes (#3).
    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    img = archive_dir / "photo.jpg"
    img.write_bytes(b"\xff\xd8\xff\xe0test")
    work_dir = tmp_path / "work"
    cfg = AppConfig(archive_dir=str(archive_dir), work_dir=str(work_dir))

    plan = preview_pipeline_dry_run(cfg)
    assert plan["ok"] is True
    assert plan["dry_run"] is True
    assert plan["files_to_scan"] == 1
    assert not Path(f"{img}.xmp").exists()

    cfg_path = tmp_path / "cfg.json"
    cli.main(["--config", str(cfg_path), "configure", "--archive", str(archive_dir), "--work", str(work_dir)])
    rc = cli.main(["--config", str(cfg_path), "run", "--dry-run"])
    assert rc == 0


def test_server_allowed_hosts_for_reverse_proxy(tmp_path: Path) -> None:
    # Configurable allowed_hosts authorizes reverse-proxy Host and Origin headers (#4).
    cfg_path = tmp_path / "cfg.json"
    cli.main(["--config", str(cfg_path), "configure", "--allowed-hosts", "photos.example.com"])
    server, _, api = start_local_server(config_path=cfg_path)
    try:
        port = server.server_port
        conn = HTTPConnection("127.0.0.1", port, timeout=5)
        body = json.dumps({"params": []})
        conn.request(
            "POST",
            "/api/get_state",
            body=body,
            headers={
                "Host": "photos.example.com",
                "Origin": "https://photos.example.com",
                "Content-Type": "application/json",
                "X-VaultPilot-Token": api.api_token,
            },
        )
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        assert resp.status == 200
        assert "config" in data
    finally:
        server.shutdown()


def test_merge_foreign_sidecar_backs_up_original_and_writes(tmp_path: Path) -> None:
    # Merging a foreign XMP backs up original sidecar before invoking exiftool (#5).
    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    media = archive_dir / "photo.jpg"
    media.write_bytes(b"img")
    foreign_xmp = Path(f"{media}.xmp")
    foreign_xmp.write_text("<x:xmpmeta>foreign darktable</x:xmpmeta>", encoding="utf-8")

    work_dir = tmp_path / "work"
    db = ArchiveDatabase(work_dir)
    db.upsert_audit_item("photo.jpg", "sha1", 3, "image", False)
    db.set_vlm_result("photo.jpg", json.dumps({"summary": "Mountain trail", "tags": ["trail"]}))

    fake_proc = SimpleNamespace(returncode=0, stdout="", stderr="")
    with patch("vaultpilot.media_ops.resolve_tool", return_value="/usr/bin/exiftool"), patch(
        "vaultpilot.media_ops.subprocess.run", return_value=fake_proc
    ) as mock_run:
        res = run_stage5_xmp_and_fts(archive_dir, db, force_all=True, merge_foreign=True)

    assert res["xmp_merged"] == 1
    assert mock_run.called
    backup_copy = work_dir / "sidecar_backups" / "photo.jpg.orig.xmp"
    assert backup_copy.is_file()
    assert "foreign darktable" in backup_copy.read_text(encoding="utf-8")


def test_immich_api_caption_sync_updates_matched_assets() -> None:
    # Immich API caption write-back searches filename and PUTs description (#6).
    search_resp = MagicMock()
    search_resp.status = 200
    search_resp.read.return_value = json.dumps(
        {"assets": {"items": [{"id": "asset-1", "originalPath": "/library/2005/car.jpg"}]}}
    ).encode("utf-8")
    search_cm = MagicMock(__enter__=MagicMock(return_value=search_resp), __exit__=MagicMock(return_value=False))

    put_resp = MagicMock()
    put_resp.status = 200
    put_cm = MagicMock(__enter__=MagicMock(return_value=put_resp), __exit__=MagicMock(return_value=False))

    with patch("vaultpilot.immich.urllib.request.urlopen", side_effect=[search_cm, put_cm]) as mock_open:
        out = sync_captions_to_immich_api(
            "http://127.0.0.1:2283",
            "secret-api-key",
            [{"rel_path": "2005/car.jpg", "description": "Red coupe at sunset"}],
        )

    assert out["ok"] is True
    assert out["updated"] == 1
    assert mock_open.call_count == 2


def test_caption_language_prompt_injection() -> None:
    # Non-English caption_language appends target language instruction into user prompt (#7).
    prompt = _render_user_prompt(
        DEFAULT_USER_PROMPT,
        rel_path="2020/beach.jpg",
        date_iso="2020-07-04",
        people=["Sam"],
        transcript="",
        language_name="Spanish",
    )
    assert "Spanish" in prompt


def test_verify_archive_backup_and_cli_exit_code(tmp_path: Path) -> None:
    # Standalone backup SHA-256 verify catches missing/corrupt/extra files cleanly (#8).
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    (src / "a.jpg").write_bytes(b"same")
    (src / "b.jpg").write_bytes(b"good")
    (dst / "a.jpg").write_bytes(b"same")
    (dst / "b.jpg").write_bytes(b"bad!")
    (dst / "extra.txt").write_bytes(b"extra")

    res = verify_archive_backup(src, dst)
    assert res["ok"] is False
    assert res["verified"] == 1
    assert res["different_count"] == 1
    assert res["extra_count"] == 1

    cfg_path = tmp_path / "cfg.json"
    cli.main(["--config", str(cfg_path), "configure", "--archive", str(src), "--backup", str(dst)])
    rc = cli.main(["--config", str(cfg_path), "storage", "verify"])
    assert rc == 1


def test_remove_own_sidecars_preserves_foreign_and_supports_dry_run(tmp_path: Path) -> None:
    # Sidecar cleanup removes only VaultPilot XMP/SRT files and preserves foreign XMPs (#11).
    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    work_dir = tmp_path / "work"
    db = ArchiveDatabase(work_dir)
    db.upsert_audit_item("clip.mp4", "sha", 10, "video", False)

    own_xmp = archive_dir / "photo.jpg.xmp"
    own_xmp.write_text(build_xmp_sidecar_xml("desc", ["tag"], [], "2020-01-01"), encoding="utf-8")
    foreign_xmp = archive_dir / "raw.CR2.xmp"
    foreign_xmp.write_text("<x:xmpmeta>darktable</x:xmpmeta>", encoding="utf-8")
    srt_file = archive_dir / "clip.mp4.srt"
    srt_file.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")

    dry = remove_own_sidecars(archive_dir, db, dry_run=True)
    assert dry["xmp_to_remove"] == 1
    assert dry["srt_to_remove"] == 1
    assert dry["foreign_skipped"] == 1
    assert own_xmp.exists()

    removed = remove_own_sidecars(archive_dir, db, dry_run=False)
    assert removed["xmp_removed"] == 1
    assert removed["srt_removed"] == 1
    assert not own_xmp.exists()
    assert not srt_file.exists()
    assert foreign_xmp.exists()


def test_immich_pinned_version_random_password_and_updated_sql(tmp_path: Path) -> None:
    # Immich compose pins version, generates random DB password, and queries asset_face SQL (#12).
    immich_dir = tmp_path / "immich"
    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    files = generate_immich_files(immich_dir, archive_dir, use_nvidia=False, access_mode="local")
    compose_txt = Path(files["compose_file"]).read_text(encoding="utf-8")
    env_txt = Path(files["env_file"]).read_text(encoding="utf-8")
    assert DEFAULT_IMMICH_VERSION in env_txt
    assert "changeme_local_only" not in env_txt
    assert "vaultpilot_immich_" in compose_txt

    fake_proc = SimpleNamespace(returncode=0, stdout="/mnt/family/a.jpg\tAlex\n", stderr="")
    with patch("vaultpilot.immich.resolve_tool", return_value="/usr/bin/docker"), patch(
        "vaultpilot.immich.subprocess.run", return_value=fake_proc
    ) as mock_run:
        people = fetch_people_from_immich_docker()
    assert people == {"a.jpg": ["Alex"]}
    sql_arg = " ".join(str(x) for x in mock_run.call_args.args[0])
    assert "asset_face" in sql_arg
    assert "assets" not in sql_arg


@pytest.mark.parametrize("err_code", ["video_keyframe_empty"])
def test_audit_without_ffprobe_and_export_filter(tmp_path: Path, err_code: str) -> None:
    # Missing ffprobe counts unchecked videos without crashing, and failed keyframes are not exported (#14).
    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    (archive_dir / "clip.mp4").write_bytes(b"video-bytes")
    work_dir = tmp_path / "work"
    db = ArchiveDatabase(work_dir)
    with patch("vaultpilot.media_ops.resolve_tool", return_value=None):
        audit = run_stage0_audit(archive_dir, db, work_dir)
    assert audit["unchecked"] == 1
    assert audit["corrupt"] == 0

    db.set_error_code("clip.mp4", err_code)
    assert db.list_exportable_items() == []


def test_run_full_pipeline_reports_overall_ok_status(tmp_path: Path) -> None:
    # Pipeline orchestrator returns ok=False when Stage 4 VLM halts (#2).
    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    cfg = AppConfig(archive_dir=str(archive_dir), work_dir=str(tmp_path / "work"))
    with patch("vaultpilot.orchestrator.fetch_people_from_immich_docker", return_value={}), patch(
        "vaultpilot.orchestrator.run_stage4_vlm",
        return_value={"captioned": 0, "ok": False, "message": "halted"},
    ):
        res = run_full_pipeline(cfg, stages=["vlm"])
    assert res["ok"] is False
