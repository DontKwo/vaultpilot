"""Tests for media auditing, date parsing, perceptual dupes, XMP sidecars, storage, and Immich."""
from pathlib import Path
from PIL import Image
import pytest

from vaultpilot.db import ArchiveDatabase
from vaultpilot.immich import format_docker_volume_path, generate_immich_files
from vaultpilot.media_ops import (
    build_xmp_sidecar_xml,
    infer_date_from_path,
    run_stage0_audit,
    run_stage1_dates,
    run_stage2_dupes,
    run_stage5_xmp_and_fts,
)
from vaultpilot.storage import build_format_plan, evaluate_drive_health, execute_format_volume, is_system_target, mirror_archive_backup


@pytest.mark.parametrize(
    ("rel_path", "expected"),
    [
        ("Pictures/2026-02-13 Wedding/img01.jpg", "2026-02-13"),
        ("Pictures/Camera/IMG_20180714_153022.jpg", "2018-07-14"),
        ("Home Video/1997/1997-06 (1).mp4", "1997-06-01"),
        ("Home Video/2004/2004-07 Sam Singing.mp4", "2004-07-01"),
        ("Pictures/1996/scan001.jpg", "1996-01-01"),
        ("Pictures/Camera Roll/photo.jpg", ""),
    ],
)
def test_infer_date_from_path(rel_path: str, expected: str) -> None:
    assert infer_date_from_path(rel_path) == expected


def test_stages_incremental_audit_dates_dupes_and_xmp(tmp_path: Path) -> None:
    archive = tmp_path / "archive"
    work = tmp_path / "work"
    (archive / "2005").mkdir(parents=True)
    img1 = archive / "2005" / "car_1.jpg"
    img2 = archive / "2005" / "car_copy.jpg"
    broken = archive / "2005" / "corrupt.jpg"

    pic = Image.new("RGB", (64, 64), color=(180, 40, 40))
    pic.save(img1, format="JPEG")
    img2.write_bytes(img1.read_bytes())
    broken.write_bytes(b"not-a-valid-jpeg")

    db = ArchiveDatabase(work)
    audit_res = run_stage0_audit(archive, db, work)
    assert audit_res["total"] == 3
    assert audit_res["corrupt"] == 1
    assert audit_res["cached"] == 0
    assert (work / "manifest.sha256").is_file()
    assert "corrupt.jpg" in (work / "corrupt_report.csv").read_text(encoding="utf-8")

    # Second Stage 0 pass hits cached (size, mtime_ns) cleanly.
    audit_cached = run_stage0_audit(archive, db, work)
    assert audit_cached["cached"] == 3

    date_res = run_stage1_dates(archive, db, write_exif=False)
    assert date_res["dated"] == 2

    dupe_res = run_stage2_dupes(archive, db, work)
    assert dupe_res["duplicate_groups"] >= 1
    assert "car_1.jpg" in (work / "duplicates_report.csv").read_text(encoding="utf-8")

    db.set_people_json("2005/car_1.jpg", ["Alex"])
    db.set_vlm_result(
        "2005/car_1.jpg",
        '{"summary":"Red car in 2005","detailed_description":"Red coupe parked outside.","tags":["car","coupe"],"ocr_text":["ABC123"],"event_type":"everyday"}',
    )
    xmp_res = run_stage5_xmp_and_fts(archive, db)
    assert xmp_res["xmp_written"] >= 1
    assert run_stage5_xmp_and_fts(archive, db)["xmp_written"] == 0

    sidecar = Path(f"{img1}.xmp")
    assert sidecar.is_file()
    xml_body = sidecar.read_text(encoding="utf-8")
    assert "<tiff:ImageDescription>" in xml_body
    assert "People|Alex" in xml_body
    assert len(db.search_fts("car 2005 Alex")) == 1

    # Rename file and verify captions move seamlessly without VLM re-run and old path prunes.
    renamed = archive / "2005" / "car_renamed.jpg"
    img1.rename(renamed)
    if sidecar.exists():
        sidecar.unlink()
    rename_audit = run_stage0_audit(archive, db, work)
    assert rename_audit["renamed_moved"] == 1
    assert rename_audit["deleted_pruned"] == 0
    assert "2005/car_renamed.jpg" not in [row["rel_path"] for row in db.list_pending_vlm()]
    run_stage1_dates(archive, db, write_exif=False)
    xmp_moved = run_stage5_xmp_and_fts(archive, db)
    assert xmp_moved["xmp_written"] == 1
    assert Path(f"{renamed}.xmp").is_file()
    hits_renamed = db.search_fts("car 2005 Alex")
    assert [h["rel_path"] for h in hits_renamed] == ["2005/car_renamed.jpg"]

    # Modify file bytes externally and verify only modified item queues for re-categorization.
    Image.new("RGB", (72, 72), color=(40, 180, 90)).save(renamed, format="JPEG")
    mod_audit = run_stage0_audit(archive, db, work)
    assert mod_audit["modified_files"] == 1
    assert [row["rel_path"] for row in db.list_pending_dates()] == ["2005/car_renamed.jpg"]
    assert "2005/car_renamed.jpg" in [row["rel_path"] for row in db.list_pending_vlm()]


def test_build_xmp_escapes_xml_specials() -> None:
    xml_out = build_xmp_sidecar_xml("Tom & Jerry <1999>", ["a&b"], ["People|O'Connor"], "1999-05-01")
    assert "&amp;" in xml_out
    assert "&lt;1999&gt;" in xml_out


def test_immich_compose_presets_and_cloudflare_token(tmp_path: Path) -> None:
    immich_dir = tmp_path / "immich"
    archive_dir = tmp_path / "Family"
    archive_dir.mkdir()
    res = generate_immich_files(immich_dir, archive_dir, use_nvidia=True)
    compose = Path(res["compose_file"]).read_text(encoding="utf-8")
    expected_mount = f'"{format_docker_volume_path(archive_dir)}:/mnt/family:ro"'
    assert expected_mount in compose
    assert "immich-machine-learning" in compose
    assert "nvidia" in compose

    caddy_res = generate_immich_files(immich_dir, archive_dir, use_nvidia=False, access_mode="caddy", domain="photos.example.com")
    assert caddy_res["access_mode"] == "caddy"
    assert "vaultpilot_immich_caddy" in Path(caddy_res["compose_file"]).read_text(encoding="utf-8")
    caddyfile_lines = (immich_dir / "Caddyfile").read_text(encoding="utf-8").splitlines()
    assert caddyfile_lines[0] == "photos.example.com {"

    cf_res = generate_immich_files(immich_dir, archive_dir, use_nvidia=False, access_mode="cloudflare", cloudflare_token="tok_secret_123")
    compose_cf = Path(cf_res["compose_file"]).read_text(encoding="utf-8")
    assert "vaultpilot_immich_cloudflared" in compose_cf
    assert "name: vaultpilot-immich" in compose_cf
    env_cf = Path(cf_res["env_file"]).read_text(encoding="utf-8")
    assert "IMMICH_VERSION=v" in env_cf and "postgres_local_vaultpilot" not in env_cf
    assert "CLOUDFLARE_TUNNEL_TOKEN=tok_secret_123" in env_cf


def test_storage_format_guard_and_verified_mirror(tmp_path: Path) -> None:
    assert is_system_target("/") or is_system_target("C:")
    blocked = execute_format_volume("Z:", "exfat", "VaultArchive", confirm_token="WRONG", confirmed=True)
    assert blocked["ok"] is False

    preview = build_format_plan("Z:", filesystem="exfat", label="FamilyDrive")
    if preview["ok"]:
        assert preview["confirm_token"] == "FORMAT Z:"

    src = tmp_path / "primary"
    dst = tmp_path / "backup"
    src.mkdir()
    sample = src / "clip_01.txt"
    sample.write_text("family archive sample", encoding="utf-8")

    mirror_res = mirror_archive_backup(src, dst, verify_hashes=True)
    assert mirror_res["ok"] is True
    assert mirror_res["verified"] == 1
    assert (dst / "clip_01.txt").read_text(encoding="utf-8") == "family archive sample"
    health = evaluate_drive_health(str(src), immich_dir=str(tmp_path / "immich"))
    assert "volumes" in health
