"""Tests that existing sidecars written by other apps are never overwritten."""
from pathlib import Path
from PIL import Image
import pytest

from vaultpilot.db import ArchiveDatabase
from vaultpilot.media_ops import (
    build_xmp_sidecar_xml,
    run_stage0_audit,
    run_stage1_dates,
    run_stage2_dupes,
    run_stage5_xmp_and_fts,
)

_FOREIGN = '<?xml version="1.0"?><x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="XMP Core 4.4.0"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:Rating="5"/></rdf:RDF></x:xmpmeta>'


def _enriched_archive(tmp_path: Path) -> tuple[Path, ArchiveDatabase, Path]:
    archive = tmp_path / "arch ive ñ 日本"
    work = tmp_path / "work"
    (archive / "2005").mkdir(parents=True)
    img1 = archive / "2005" / "car_1.jpg"
    pic = Image.new("RGB", (64, 64), color=(180, 40, 40))
    pic.save(img1, format="JPEG")

    db = ArchiveDatabase(work)
    run_stage0_audit(archive, db, work)
    run_stage1_dates(archive, db, write_exif=False)
    run_stage2_dupes(archive, db, work)
    db.set_people_json("2005/car_1.jpg", ["Alex"])
    db.set_vlm_result(
        "2005/car_1.jpg",
        '{"summary":"Red car in 2005","detailed_description":"Red coupe parked outside.","tags":["car","coupe"],"ocr_text":["ABC123"],"event_type":"everyday"}',
    )
    return archive, db, img1


@pytest.mark.parametrize("sidecar_name", ["{name}.xmp", "{stem}.xmp"])
def test_foreign_sidecar_is_left_untouched(tmp_path: Path, sidecar_name: str) -> None:
    archive, db, image = _enriched_archive(tmp_path)
    foreign = image.parent / sidecar_name.format(name=image.name, stem=image.stem)
    foreign.write_text(_FOREIGN, encoding="utf-8")
    result = run_stage5_xmp_and_fts(archive, db)
    assert foreign.read_text(encoding="utf-8") == _FOREIGN
    assert result["xmp_skipped_foreign"] >= 1
    assert image.relative_to(archive).as_posix() in (db.work_dir / "sidecar_conflicts.csv").read_text(encoding="utf-8")
    assert db.search_fts("")[0]["rel_path"]


def test_own_sidecar_is_rewritten_even_with_crlf(tmp_path: Path) -> None:
    archive, db, image = _enriched_archive(tmp_path)
    own = Path(f"{image}.xmp")
    own.write_bytes(build_xmp_sidecar_xml("zz-previous-caption-zz", [], [], "").replace("\n", "\r\n").encode("utf-8"))
    result = run_stage5_xmp_and_fts(archive, db)
    assert result["xmp_skipped_foreign"] == 0
    assert "zz-previous-caption-zz" not in own.read_text(encoding="utf-8")
