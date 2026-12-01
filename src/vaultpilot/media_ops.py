"""Deterministic media auditing, date inference, duplicate detection, and XMP/FTS export."""
import csv
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any
from xml.sax.saxutils import escape

import imagehash
from PIL import Image

from vaultpilot.db import ArchiveDatabase

_LOGGER = logging.getLogger(__name__)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".webp", ".tif", ".tiff", ".bmp"}
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".wmv", ".mpg", ".mpeg", ".3gp"}


def classify_media_type(path: Path) -> str:
    # Classify file path by extension into image, video, or other.
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    return "other"


def compute_sha256(path: Path) -> str:
    # Stream file in 1 MB chunks to compute SHA-256 hex digest.
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def infer_date_from_path(rel_path: str) -> str:
    # Infer YYYY-MM-DD from filename or parent folder names when EXIF date is missing.
    normalized = rel_path.replace("\\", "/")
    full_match = re.search(r"(19\d{2}|20\d{2})[-_](\d{2})[-_](\d{2})", normalized)
    if full_match:
        yr, mo, dy = full_match.groups()
        if 1 <= int(mo) <= 12 and 1 <= int(dy) <= 31:
            return f"{yr}-{mo}-{dy}"
    ym_match = re.search(r"(19\d{2}|20\d{2})[-_](\d{2})(?!\d)", normalized)
    if ym_match:
        yr, mo = ym_match.groups()
        if 1 <= int(mo) <= 12:
            return f"{yr}-{mo}-01"
    yr_match = re.search(r"(?:^|/)(19\d{2}|20\d{2})(?:/|\b)", normalized)
    if yr_match:
        return f"{yr_match.group(1)}-01-01"
    return ""


def _check_media_integrity(path: Path, media_type: str) -> bool:
    # Verify non-empty file and decode header cleanly using Pillow or ffprobe.
    if path.stat().st_size <= 0:
        return False
    if media_type == "image":
        try:
            with Image.open(path) as img:
                img.verify()
            return True
        except Exception:
            return False
    if media_type == "video" and shutil.which("ffprobe"):
        try:
            res = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            return res.returncode == 0
        except Exception:
            return False
    return True


def run_stage0_audit(archive_dir: Path, db: ArchiveDatabase, work_dir: Path) -> dict[str, int]:
    # Walk archive, compute SHA-256 manifest, check corruption, and populate pipeline.db.
    manifest_lines: list[str] = []
    corrupt_rows: list[list[str]] = []
    total = 0

    for root, _, files in os.walk(archive_dir):
        for fname in sorted(files):
            full = Path(root) / fname
            media_type = classify_media_type(full)
            if media_type == "other":
                continue
            rel = full.relative_to(archive_dir).as_posix()
            sha = compute_sha256(full)
            size_bytes = full.stat().st_size
            healthy = _check_media_integrity(full, media_type)
            db.upsert_audit_item(rel, sha, size_bytes, media_type, corrupt=not healthy)
            manifest_lines.append(f"{sha}  {rel}")
            if not healthy:
                corrupt_rows.append([rel, media_type, str(size_bytes)])
            total += 1

    manifest_tmp = work_dir / "manifest.sha256.tmp"
    manifest_tmp.write_text("\n".join(manifest_lines) + ("\n" if manifest_lines else ""), encoding="utf-8")
    manifest_tmp.replace(work_dir / "manifest.sha256")

    corrupt_tmp = work_dir / "corrupt_report.csv.tmp"
    with corrupt_tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["rel_path", "media_type", "size_bytes"])
        writer.writerows(corrupt_rows)
    corrupt_tmp.replace(work_dir / "corrupt_report.csv")
    return {"total": total, "corrupt": len(corrupt_rows)}


def _read_embedded_date(path: Path) -> str:
    # Read DateTimeOriginal or CreateDate via ExifTool JSON if available.
    exiftool_bin = shutil.which("exiftool")
    if not exiftool_bin:
        return ""
    try:
        res = subprocess.run(
            [exiftool_bin, "-j", "-DateTimeOriginal", "-CreateDate", str(path)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return ""
        data = json.loads(res.stdout)
        raw_val = str(data[0].get("DateTimeOriginal") or data[0].get("CreateDate") or "")
        match = re.match(r"(\d{4})[:\-](\d{2})[:\-](\d{2})", raw_val.strip())
        if match and int(match.group(1)) >= 1990:
            return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    except Exception as exc:
        _LOGGER.debug("ExifTool read failed for %s: %s", path.name, exc)
    return ""


def _write_embedded_date(path: Path, date_iso: str) -> None:
    # Backfill DateTimeOriginal/CreateDate via ExifTool when missing.
    exiftool_bin = shutil.which("exiftool")
    if not exiftool_bin or not date_iso:
        return
    exif_ts = f"{date_iso.replace('-', ':')} 12:00:00"
    subprocess.run(
        [exiftool_bin, "-overwrite_original", f"-DateTimeOriginal={exif_ts}", f"-CreateDate={exif_ts}", str(path)],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


def run_stage1_dates(archive_dir: Path, db: ArchiveDatabase, write_exif: bool = False) -> dict[str, int]:
    # Normalize missing dates from embedded EXIF or folder/filename inference.
    rows = db.list_pending_dates()
    updated = 0
    for row in rows:
        rel = str(row["rel_path"])
        full = archive_dir / rel
        embedded = _read_embedded_date(full)
        if embedded:
            db.set_date_info(rel, date_iso=embedded, date_source="exif")
            updated += 1
            continue
        inferred = infer_date_from_path(rel)
        if inferred and write_exif:
            _write_embedded_date(full, inferred)
        source = "path" if inferred else "unknown"
        db.set_date_info(rel, date_iso=inferred, date_source=source)
        updated += 1
    return {"dated": updated}


def run_stage2_dupes(archive_dir: Path, db: ArchiveDatabase, work_dir: Path) -> dict[str, int]:
    # Detect exact SHA-256 and near-identical image pHash groups without deleting files.
    rows = db.list_healthy_items()
    by_sha: dict[str, list[str]] = {}
    by_phash: dict[str, list[str]] = {}

    for row in rows:
        rel = str(row["rel_path"])
        sha = str(row["sha256"])
        if sha:
            by_sha.setdefault(sha, []).append(rel)
        if row["media_type"] == "image":
            try:
                with Image.open(archive_dir / rel) as img:
                    phash = str(imagehash.phash(img))
                by_phash.setdefault(phash, []).append(rel)
            except Exception as exc:
                _LOGGER.debug("pHash failed for %s: %s", rel, exc)

    report_rows: list[list[str]] = []
    dup_groups = 0
    for sha, paths in by_sha.items():
        if len(paths) > 1:
            dup_groups += 1
            gid = f"exact-{dup_groups}"
            for path in paths:
                db.set_dup_info(path, dup_group=gid)
                report_rows.append([gid, "exact_sha256", path, sha])

    for phash, paths in by_phash.items():
        if len(paths) > 1:
            dup_groups += 1
            gid = f"visual-{dup_groups}"
            for path in paths:
                report_rows.append([gid, "visual_phash", path, phash])

    for row in rows:
        if not row["duped"]:
            db.set_dup_info(str(row["rel_path"]), dup_group="")

    tmp_csv = work_dir / "duplicates_report.csv.tmp"
    with tmp_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["group_id", "match_type", "rel_path", "hash"])
        writer.writerows(report_rows)
    tmp_csv.replace(work_dir / "duplicates_report.csv")
    return {"duplicate_groups": dup_groups, "flagged_files": len(report_rows)}


def build_xmp_sidecar_xml(
    description: str,
    tags: list[str],
    hierarchical_tags: list[str],
    date_iso: str,
) -> str:
    # Generate Immich and digiKam compatible XMP sidecar XML payload.
    desc_escaped = escape(description.strip())
    date_elem = f"      <xmp:CreateDate>{escape(date_iso)}</xmp:CreateDate>\n" if date_iso else ""
    subject_items = "\n".join(f"          <rdf:li>{escape(t)}</rdf:li>" for t in tags if t)
    hier_items = "\n".join(f"          <rdf:li>{escape(h)}</rdf:li>" for h in hierarchical_tags if h)
    return (
        '<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
        '  <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '    <rdf:Description rdf:about=""\n'
        '      xmlns:dc="http://purl.org/dc/elements/1.1/"\n'
        '      xmlns:tiff="http://ns.adobe.com/tiff/1.0/"\n'
        '      xmlns:xmp="http://ns.adobe.com/xap/1.0/"\n'
        '      xmlns:lr="http://ns.adobe.com/lightroom/1.0/">\n'
        f"{date_elem}"
        "      <dc:description>\n"
        "        <rdf:Alt>\n"
        f'          <rdf:li xml:lang="x-default">{desc_escaped}</rdf:li>\n'
        "        </rdf:Alt>\n"
        "      </dc:description>\n"
        f"      <tiff:ImageDescription>{desc_escaped}</tiff:ImageDescription>\n"
        "      <dc:subject>\n"
        "        <rdf:Bag>\n"
        f"{subject_items}\n"
        "        </rdf:Bag>\n"
        "      </dc:subject>\n"
        "      <lr:hierarchicalSubject>\n"
        "        <rdf:Bag>\n"
        f"{hier_items}\n"
        "        </rdf:Bag>\n"
        "      </lr:hierarchicalSubject>\n"
        "    </rdf:Description>\n"
        "  </rdf:RDF>\n"
        '</x:xmpmeta>\n'
        '<?xpacket end="w"?>\n'
    )


def run_stage5_xmp_and_fts(archive_dir: Path, db: ArchiveDatabase) -> dict[str, int]:
    # Atomically write <file>.<ext>.xmp sidecars and refresh archive_index.db FTS5 rows.
    rows = db.list_exportable_items()
    written = 0
    for row in rows:
        rel = str(row["rel_path"])
        media_path = archive_dir / rel
        if not media_path.exists():
            continue
        people: list[str] = json.loads(row["people_json"] or "[]")
        vlm_data: dict[str, Any] = json.loads(row["vlm_json"] or "{}")
        transcript = str(row["transcript_text"] or "")
        date_iso = str(row["date_iso"] or "")

        desc_parts = [str(vlm_data.get("summary", "")).strip(), str(vlm_data.get("detailed_description", "")).strip()]
        ocr_list = [str(x).strip() for x in vlm_data.get("ocr_text", []) if str(x).strip()]
        if ocr_list:
            desc_parts.append("OCR: " + "; ".join(ocr_list))
        if transcript.strip():
            desc_parts.append("Transcript: " + transcript.strip()[:1200])
        full_desc = "\n".join(part for part in desc_parts if part)

        flat_tags = sorted({str(t).strip().lower() for t in vlm_data.get("tags", []) if str(t).strip()} | {p.lower() for p in people})
        hier_tags = [f"People|{p}" for p in people]
        if date_iso[:4].isdigit():
            hier_tags.append(f"Year|{date_iso[:4]}")
        ev = str(vlm_data.get("event_type", "")).strip()
        if ev and ev != "unknown":
            hier_tags.append(f"Event|{ev}")

        xml_text = build_xmp_sidecar_xml(full_desc, flat_tags, hier_tags, date_iso)
        sidecar_path = Path(f"{media_path}.xmp")
        tmp_path = Path(f"{media_path}.xmp.tmp")
        tmp_path.write_text(xml_text, encoding="utf-8")
        tmp_path.replace(sidecar_path)

        db.upsert_fts_entry(rel, date_iso, people, vlm_data, transcript)
        db.set_xmp_done(rel)
        written += 1
    return {"xmp_written": written}
