"""Deterministic media auditing, date inference, duplicate detection, lossless JPEG pass, and XMP/FTS export."""
from __future__ import annotations

import csv
import hashlib
import importlib
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import TYPE_CHECKING, Any, Callable
from xml.sax.saxutils import escape

from vaultpilot.db import ArchiveDatabase, wait_if_paused_or_stopped
from vaultpilot.tools import build_tool_env, no_window_popen_kwargs, resolve_tool

if TYPE_CHECKING:
    import numpy as np
    from PIL import Image

_HEIF_REGISTERED = False
_PHASH_COS: Any = None
_DATE_FULL_RE = re.compile(r"(19\d{2}|20\d{2})[-_](\d{2})[-_](\d{2})")
_DATE_COMPACT_RE = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(\d{2})(\d{2})(?!\d)")
_DATE_YM_RE = re.compile(r"(19\d{2}|20\d{2})[-_](\d{2})(?!\d)")
_DATE_YEAR_RE = re.compile(r"(?:^|/)(19\d{2}|20\d{2})(?:/|\b)")

_LOGGER = logging.getLogger(__name__)


def _load_numpy() -> Any:
    return importlib.import_module("numpy")


def _load_pil() -> tuple[Any, Any]:
    return importlib.import_module("PIL.Image"), importlib.import_module("PIL.ImageOps")


def _ensure_heif_registered() -> None:
    global _HEIF_REGISTERED
    if not _HEIF_REGISTERED:
        pillow_heif = importlib.import_module("pillow_heif")
        pillow_heif.register_heif_opener()
        _HEIF_REGISTERED = True


def compute_phash_hex(img: Image.Image) -> str:
    """Compute exact 64-bit 8x8 DCT perceptual hash hex string without SciPy."""
    global _PHASH_COS
    np_mod = _load_numpy()
    pil_image, _ = _load_pil()
    if _PHASH_COS is None:
        sample_idx = np_mod.arange(32, dtype=np_mod.float64)
        freq_idx = np_mod.arange(8, dtype=np_mod.float64)
        phase_mat = (math.pi / 64.0) * freq_idx[:, None] * (2.0 * sample_idx[None, :] + 1.0)
        _PHASH_COS = np_mod.cos(phase_mat)
    resized = img.convert("L").resize((32, 32), pil_image.Resampling.LANCZOS)
    pixels = np_mod.asarray(resized, dtype=np_mod.float64)
    dct_low = (_PHASH_COS @ pixels) @ _PHASH_COS.T
    med_val = float(np_mod.median(dct_low))
    bits = (dct_low > med_val).reshape(-1)
    return np_mod.packbits(bits).tobytes().hex()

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
    # Compute SHA-256 hex digest using zero-copy C-level file_digest.
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _format_vtt_ts(sec: float) -> str:
    ms_total = max(0, int(round(sec * 1000)))
    hrs, rem = divmod(ms_total, 3600000)
    mins, rem = divmod(rem, 60000)
    secs, ms = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}.{ms:03d}"


def segments_to_vtt(segments: list[dict[str, Any]]) -> str:
    # Format timestamped speech segments into a standard WEBVTT subtitle track.
    lines = ["WEBVTT", ""]
    for cue in segments:
        text = str(cue.get("text") or "").strip()
        if not text:
            continue
        start = _format_vtt_ts(float(cue.get("start") or 0.0))
        end = _format_vtt_ts(float(cue.get("end") or 0.0))
        lines.append(f"{start} --> {end}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines)


def srt_to_vtt(srt_text: str) -> str:
    # Convert SRT subtitle text cleanly into browser-playable WEBVTT format.
    norm = srt_text.replace("\r\n", "\n").replace("\r", "\n")
    converted = re.sub(r"(\d{2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", norm)
    return "WEBVTT\n\n" + converted.lstrip()


def probe_media_metadata(path: Path, media_type: str) -> dict[str, Any]:
    # Extract technical resolution, duration, codec, and camera details without altering source bytes.
    meta: dict[str, Any] = {}
    if not path.is_file():
        return meta
    meta["size_bytes"] = path.stat().st_size
    if media_type == "image":
        pil_image, _ = _load_pil()
        try:
            _ensure_heif_registered()
            with pil_image.open(path) as img:
                meta["width"] = int(img.width)
                meta["height"] = int(img.height)
                exif = img.getexif()
                make = str(exif.get(271) or "").strip()
                model = str(exif.get(272) or "").strip()
                if make:
                    meta["camera_make"] = make
                if model:
                    meta["camera_model"] = model
        except (OSError, ValueError) as exc:
            _LOGGER.debug("Image EXIF metadata skipped for %s: %s", path.name, exc)
        return meta
    if media_type == "video":
        ffprobe_bin = resolve_tool("ffprobe")
        if not ffprobe_bin:
            return meta
        try:
            res = subprocess.run(
                [ffprobe_bin, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                env=build_tool_env(),
                **no_window_popen_kwargs(),
            )
            if res.returncode == 0 and res.stdout.strip():
                payload = json.loads(res.stdout)
                fmt = payload.get("format") or {}
                if fmt.get("duration"):
                    meta["duration_sec"] = round(float(fmt["duration"]), 2)
                for stream in payload.get("streams") or []:
                    if stream.get("codec_type") == "video":
                        if stream.get("width"):
                            meta["width"] = int(stream["width"])
                        if stream.get("height"):
                            meta["height"] = int(stream["height"])
                        if stream.get("codec_name"):
                            meta["codec"] = str(stream["codec_name"])
                        break
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError) as exc:
            _LOGGER.debug("Metadata probe skipped for %s: %s", path.name, exc)
    return meta


def infer_date_from_path(rel_path: str) -> str:
    # Infer YYYY-MM-DD from filename or parent folders including compact YYYYMMDD camera names.
    normalized = rel_path.replace("\\", "/")
    full_match = _DATE_FULL_RE.search(normalized)
    if full_match:
        yr, mo, dy = full_match.groups()
        if 1 <= int(mo) <= 12 and 1 <= int(dy) <= 31:
            return f"{yr}-{mo}-{dy}"
    compact_match = _DATE_COMPACT_RE.search(normalized)
    if compact_match:
        yr, mo, dy = compact_match.groups()
        if 1 <= int(mo) <= 12 and 1 <= int(dy) <= 31:
            return f"{yr}-{mo}-{dy}"
    ym_match = _DATE_YM_RE.search(normalized)
    if ym_match:
        yr, mo = ym_match.groups()
        if 1 <= int(mo) <= 12:
            return f"{yr}-{mo}-01"
    yr_match = _DATE_YEAR_RE.search(normalized)
    if yr_match:
        return f"{yr_match.group(1)}-01-01"
    return ""


def _inspect_media_once(path: Path, media_type: str, size_bytes: int | None = None) -> tuple[str, dict[str, Any]]:
    # Validate integrity and capture technical metadata in a single file open / probe call.
    st_size = path.stat().st_size if size_bytes is None else size_bytes
    if st_size <= 0:
        return "corrupt", {}
    meta: dict[str, Any] = {"size_bytes": st_size}
    if media_type == "image":
        pil_image, _ = _load_pil()
        try:
            _ensure_heif_registered()
            with pil_image.open(path) as img:
                meta["width"] = int(img.width)
                meta["height"] = int(img.height)
                exif = img.getexif()
                make = str(exif.get(271) or "").strip()
                model = str(exif.get(272) or "").strip()
                if make:
                    meta["camera_make"] = make
                if model:
                    meta["camera_model"] = model
                img.verify()
            return "healthy", meta
        except (OSError, ValueError):
            return "corrupt", {}
    if media_type == "video":
        ffprobe_bin = resolve_tool("ffprobe")
        if not ffprobe_bin:
            return "unchecked", meta
        try:
            res = subprocess.run(
                [ffprobe_bin, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                env=build_tool_env(),
                **no_window_popen_kwargs(),
            )
            if res.returncode != 0:
                return "corrupt", {}
            if res.stdout.strip():
                payload = json.loads(res.stdout)
                fmt = payload.get("format") or {}
                if fmt.get("duration"):
                    meta["duration_sec"] = round(float(fmt["duration"]), 2)
                for stream in payload.get("streams") or []:
                    if stream.get("codec_type") == "video":
                        if stream.get("width"):
                            meta["width"] = int(stream["width"])
                        if stream.get("height"):
                            meta["height"] = int(stream["height"])
                        if stream.get("codec_name"):
                            meta["codec"] = str(stream["codec_name"])
                        break
            return "healthy", meta
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError):
            return "corrupt", {}
    return "healthy", meta


def _check_media_integrity(path: Path, media_type: str) -> str:
    # Verify non-empty file and decode header cleanly using Pillow or ffprobe; return healthy, corrupt, or unchecked.
    status, _ = _inspect_media_once(path, media_type)
    return status


def _lossless_jpeg_optimize(path: Path) -> bool:
    # Optimize JPEG Huffman tables strictly losslessly using jpegtran when installed.
    jpegtran = resolve_tool("jpegtran")
    if not jpegtran or path.suffix.lower() not in {".jpg", ".jpeg"}:
        return False
    temp_jpeg = path.with_suffix(f"{path.suffix}.opt.tmp")
    try:
        res = subprocess.run(
            [jpegtran, "-copy", "all", "-optimize", "-outfile", str(temp_jpeg), str(path)],
            capture_output=True,
            timeout=30,
            check=False,
            env=build_tool_env(),
            **no_window_popen_kwargs(),
        )
        if res.returncode == 0 and temp_jpeg.is_file() and 0 < temp_jpeg.stat().st_size < path.stat().st_size:
            temp_jpeg.replace(path)
            return True
    except (OSError, subprocess.SubprocessError) as exc:
        _LOGGER.debug("jpegtran optimize skipped on %s: %s", path.name, exc)
    finally:
        temp_jpeg.unlink(missing_ok=True)
    return False


def run_stage0_audit(
    archive_dir: Path,
    db: ArchiveDatabase,
    work_dir: Path,
    enable_lossless_jpeg: bool = False,
    force_reaudit: bool = False,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, int]:
    # Walk archive incrementally using (size, mtime_ns), carry captions across renames, and prune removed files.
    existing = db.get_audit_index()
    manifest_lines: list[str] = []
    corrupt_rows: list[list[str]] = []
    seen_rels: set[str] = set()
    total = 0
    skipped_cached = 0
    optimized_jpegs = 0
    new_files = 0
    modified_files = 0
    carried_files = 0
    unchecked_videos = 0
    interrupted = False

    with db.batch_pipeline() as conn:
        for root, _, files in os.walk(archive_dir):
            for fname in sorted(files):
                if wait_if_paused_or_stopped(db):
                    interrupted = True
                    break
                full = Path(root) / fname
                media_type = classify_media_type(full)
                if media_type == "other":
                    continue
                rel = full.relative_to(archive_dir).as_posix()
                seen_rels.add(rel)
                stat_info = full.stat()
                size_bytes = stat_info.st_size
                mtime_ns = stat_info.st_mtime_ns
                cached = existing.get(rel)

                if (
                    not force_reaudit
                    and cached
                    and cached["size_bytes"] == size_bytes
                    and cached["mtime_ns"] == mtime_ns
                    and cached["sha256"]
                ):
                    sha = str(cached["sha256"])
                    healthy = not bool(cached["corrupt_flag"])
                    skipped_cached += 1
                else:
                    integrity, tech_meta = _inspect_media_once(full, media_type, size_bytes=size_bytes)
                    healthy = integrity != "corrupt"
                    err_code = "ffprobe_missing_unchecked" if integrity == "unchecked" else ""
                    if integrity == "unchecked":
                        unchecked_videos += 1
                    if healthy and enable_lossless_jpeg and _lossless_jpeg_optimize(full):
                        stat_info = full.stat()
                        size_bytes = stat_info.st_size
                        mtime_ns = stat_info.st_mtime_ns
                        tech_meta["size_bytes"] = size_bytes
                        optimized_jpegs += 1
                    sha = compute_sha256(full)
                    status = db.upsert_audit_item(
                        rel,
                        sha,
                        size_bytes,
                        media_type,
                        corrupt=not healthy,
                        mtime_ns=mtime_ns,
                        last_error_code=err_code,
                        media_meta_json=json.dumps(tech_meta) if tech_meta else "{}",
                        conn=conn,
                    )
                    if status == "new":
                        new_files += 1
                    elif status == "modified":
                        modified_files += 1
                    elif status == "moved":
                        carried_files += 1

                manifest_lines.append(f"{sha}  {rel}")
                if not healthy:
                    corrupt_rows.append([rel, media_type, str(size_bytes)])
                total += 1
                if total % 50 == 0:
                    conn.commit()
                if on_progress and total % 250 == 0:
                    conn.commit()
                    on_progress(f"Stage 0 audit: {total} files scanned ({skipped_cached} cached)...")
            if interrupted:
                break

    prune_stats = {"pruned": 0, "renamed_moved": 0, "deleted": 0}
    if not interrupted:
        prune_stats = db.prune_missing_items(seen_rels)

    manifest_tmp = work_dir / "manifest.sha256.tmp"
    manifest_tmp.write_text("\n".join(manifest_lines) + ("\n" if manifest_lines else ""), encoding="utf-8")
    manifest_tmp.replace(work_dir / "manifest.sha256")

    corrupt_tmp = work_dir / "corrupt_report.csv.tmp"
    with corrupt_tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["rel_path", "media_type", "size_bytes"])
        writer.writerows(corrupt_rows)
    corrupt_tmp.replace(work_dir / "corrupt_report.csv")
    return {
        "total": total,
        "corrupt": len(corrupt_rows),
        "unchecked": unchecked_videos,
        "cached": skipped_cached,
        "optimized_jpeg": optimized_jpegs,
        "new_files": new_files,
        "modified_files": modified_files,
        "carried_or_moved": carried_files,
        "renamed_moved": prune_stats["renamed_moved"],
        "deleted_pruned": prune_stats["deleted"],
    }


def _read_pillow_exif_date(path: Path) -> str:
    pil_image, _ = _load_pil()
    try:
        _ensure_heif_registered()
        with pil_image.open(path) as img:
            exif = img.getexif()
            for tag_id in (36867, 36868, 306):
                raw_val = exif.get(tag_id)
                if not raw_val:
                    continue
                match = re.match(r"(\d{4})[:\-](\d{2})[:\-](\d{2})", str(raw_val).strip())
                if match and int(match.group(1)) >= 1990:
                    return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    except (OSError, ValueError):
        return ""
    return ""


def _read_embedded_date(path: Path, media_type: str = "image") -> str:
    # Read embedded EXIF timestamp in-RAM for images, falling back to ExifTool for video/metadata.
    if media_type == "image":
        fast = _read_pillow_exif_date(path)
        if fast:
            return fast
    exiftool_bin = resolve_tool("exiftool")
    if not exiftool_bin:
        return ""
    try:
        res = subprocess.run(
            [exiftool_bin, "-j", "-DateTimeOriginal", "-CreateDate", str(path)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            env=build_tool_env(),
            **no_window_popen_kwargs(),
        )
        if res.returncode != 0 or not res.stdout.strip():
            return ""
        data = json.loads(res.stdout)
        raw_val = str(data[0].get("DateTimeOriginal") or data[0].get("CreateDate") or "")
        match = re.match(r"(\d{4})[:\-](\d{2})[:\-](\d{2})", raw_val.strip())
        if match and int(match.group(1)) >= 1990:
            return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError) as exc:
        _LOGGER.debug("ExifTool read failed for %s: %s", path.name, exc)
    return ""


def _write_embedded_date(path: Path, date_iso: str) -> bool:
    # Backfill DateTimeOriginal/CreateDate via ExifTool when missing.
    exiftool_bin = resolve_tool("exiftool")
    if not exiftool_bin or not date_iso:
        return False
    exif_ts = f"{date_iso.replace('-', ':')} 12:00:00"
    res = subprocess.run(
        [exiftool_bin, "-overwrite_original", f"-DateTimeOriginal={exif_ts}", f"-CreateDate={exif_ts}", str(path)],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
        env=build_tool_env(),
        **no_window_popen_kwargs(),
    )
    return res.returncode == 0


def run_stage1_dates(
    archive_dir: Path,
    db: ArchiveDatabase,
    write_exif: bool = False,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, int]:
    # Normalize missing dates from embedded EXIF or folder/filename inference.
    rows = db.list_pending_dates()
    updated = 0
    with db.batch_pipeline() as conn:
        for row in rows:
            if wait_if_paused_or_stopped(db):
                break
            rel = str(row["rel_path"])
            full = archive_dir / rel
            media_type = str(row["media_type"] or "image")
            embedded = _read_embedded_date(full, media_type=media_type)
            if embedded:
                db.set_date_info(rel, date_iso=embedded, date_source="exif", conn=conn)
                conn.commit()
                updated += 1
            else:
                inferred = infer_date_from_path(rel)
                if inferred and write_exif and _write_embedded_date(full, inferred):
                    st_after = full.stat()
                    db.refresh_file_fingerprint(
                        rel,
                        compute_sha256(full),
                        st_after.st_size,
                        st_after.st_mtime_ns,
                        conn=conn,
                    )
                source = "path" if inferred else "unknown"
                db.set_date_info(rel, date_iso=inferred, date_source=source, conn=conn)
                conn.commit()
                updated += 1
            if on_progress and updated % 250 == 0:
                on_progress(f"Stage 1 dates: normalized {updated}/{len(rows)} files...")
    return {"dated": updated}


_PHASH_BANDS = ((0, 13), (13, 13), (26, 13), (39, 13), (52, 12))


def _cluster_visual_phashes(entries: list[tuple[str, str]], max_distance: int = 4) -> list[list[tuple[str, str]]]:
    # Group 64-bit perceptual hashes within the Hamming threshold using band buckets, not all pairs.
    if max_distance >= len(_PHASH_BANDS):
        raise ValueError("max_distance must be smaller than the number of hash bands (5).")
    parsed: list[tuple[str, str, int]] = []
    for rel, hstr in entries:
        if len(hstr) != 16:
            continue
        try:
            parsed.append((rel, hstr, int(hstr, 16)))
        except ValueError:
            continue

    buckets: dict[tuple[int, int], list[int]] = {}
    for idx, (_, _, bits) in enumerate(parsed):
        for band, (shift, width) in enumerate(_PHASH_BANDS):
            buckets.setdefault((band, (bits >> shift) & ((1 << width) - 1)), []).append(idx)

    used = [False] * len(parsed)
    clusters: list[list[tuple[str, str]]] = []
    for i, (rel_i, hex_i, bits_i) in enumerate(parsed):
        if used[i]:
            continue
        candidates: set[int] = set()
        for band, (shift, width) in enumerate(_PHASH_BANDS):
            candidates.update(buckets[(band, (bits_i >> shift) & ((1 << width) - 1))])
        group = [(rel_i, hex_i)]
        for j in sorted(candidates):
            if j <= i or used[j]:
                continue
            if (bits_i ^ parsed[j][2]).bit_count() <= max_distance:
                used[j] = True
                group.append((parsed[j][0], parsed[j][1]))
        if len(group) > 1:
            used[i] = True
            clusters.append(group)
    return clusters


def run_stage2_dupes(
    archive_dir: Path,
    db: ArchiveDatabase,
    work_dir: Path,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, int]:
    # Detect exact SHA-256 and near-identical image pHash groups without deleting files.
    rows = db.list_healthy_items()
    by_sha: dict[str, list[str]] = {}
    phash_entries: list[tuple[str, str]] = []
    new_hashes: dict[str, str] = {}

    for idx, row in enumerate(rows, start=1):
        if wait_if_paused_or_stopped(db):
            break
        rel = str(row["rel_path"])
        sha = str(row["sha256"])
        if sha:
            by_sha.setdefault(sha, []).append(rel)
        if row["media_type"] == "image":
            pil_image, _ = _load_pil()
            phash = str(row.get("phash_hex") or "")
            if not phash:
                try:
                    _ensure_heif_registered()
                    with pil_image.open(archive_dir / rel) as img:
                        phash = compute_phash_hex(img)
                    new_hashes[rel] = phash
                except (OSError, ValueError) as exc:
                    _LOGGER.debug("pHash failed for %s: %s", rel, exc)
            if phash:
                phash_entries.append((rel, phash))
        if on_progress and idx % 250 == 0:
            on_progress(f"Stage 2 duplicates: hashed {idx}/{len(rows)} items...")

    report_rows: list[list[str]] = []
    dup_groups = 0
    assigned: dict[str, str] = {}

    for sha, paths in by_sha.items():
        if len(paths) > 1:
            dup_groups += 1
            gid = f"exact-{dup_groups}"
            for path in paths:
                assigned[path] = gid
                report_rows.append([gid, "exact_sha256", path, sha])

    for group in _cluster_visual_phashes(phash_entries, max_distance=4):
        dup_groups += 1
        gid = f"visual-{dup_groups}"
        for path, hstr in group:
            assigned.setdefault(path, gid)
            report_rows.append([gid, "visual_phash", path, hstr])

    with db.batch_pipeline() as conn:
        for row in rows:
            rel = str(row["rel_path"])
            gid = assigned.get(rel, "")
            hstr = new_hashes.get(rel, "")
            if gid or hstr or not row["duped"]:
                db.set_dup_info(rel, dup_group=gid, phash_hex=hstr, conn=conn)

    tmp_csv = work_dir / "duplicates_report.csv.tmp"
    with tmp_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["group_id", "match_type", "rel_path", "hash"])
        writer.writerows(report_rows)
    tmp_csv.replace(work_dir / "duplicates_report.csv")
    return {"duplicate_groups": dup_groups, "flagged_files": len(report_rows)}


_SIDECAR_SIGNATURE = (
    '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
    '  <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
    '    <rdf:Description rdf:about=""\n'
    '      xmlns:dc="http://purl.org/dc/elements/1.1/"\n'
    '      xmlns:tiff="http://ns.adobe.com/tiff/1.0/"\n'
    '      xmlns:xmp="http://ns.adobe.com/xap/1.0/"\n'
    '      xmlns:lr="http://ns.adobe.com/lightroom/1.0/">\n'
)


def is_own_sidecar(sidecar_path: Path) -> bool:
    # Report whether a sidecar file carries the exact header this app writes.
    try:
        text = sidecar_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return _SIDECAR_SIGNATURE in text.replace("\r\n", "\n")


def render_thumbnail(archive_dir: str, rel_path: str, max_px: int = 256) -> bytes | None:
    # Return a JPEG thumbnail for an archive image; None when the path leaves the archive or cannot be read.
    if not archive_dir or not rel_path:
        return None
    root_str = os.path.realpath(archive_dir)
    prefix = root_str if root_str.endswith(os.sep) else f"{root_str}{os.sep}"
    candidate_str = os.path.realpath(os.path.join(root_str, rel_path))
    if not candidate_str.startswith(prefix) or not os.path.isfile(candidate_str) or classify_media_type(Path(candidate_str)) != "image":
        return None
    try:
        _ensure_heif_registered()
        pil_image, pil_ops = _load_pil()
        with pil_image.open(candidate_str) as img:
            upright = pil_ops.exif_transpose(img)
            upright.thumbnail((max_px, max_px))
            buf = io.BytesIO()
            upright.convert("RGB").save(buf, format="JPEG", quality=80)
            return buf.getvalue()
    except (OSError, ValueError) as exc:
        _LOGGER.debug("Thumbnail render skipped for %s: %s", rel_path, exc)
        return None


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
        + _SIDECAR_SIGNATURE
        + f"{date_elem}"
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


def _merge_foreign_xmp_exiftool(
    sidecar_path: Path,
    full_desc: str,
    flat_tags: list[str],
    hier_tags: list[str],
    backup_root: Path,
    rel: str,
) -> bool:
    # Back up existing non-VaultPilot XMP sidecar once, then merge caption and tag fields via ExifTool.
    exiftool_bin = resolve_tool("exiftool")
    if not exiftool_bin or not sidecar_path.is_file():
        return False
    backup_path = backup_root / f"{rel}.orig.xmp"
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    if not backup_path.exists():
        shutil.copy2(sidecar_path, backup_path)
    cmd = [
        exiftool_bin,
        "-overwrite_original",
        f"-XMP-dc:Description={full_desc}",
        f"-XMP-tiff:ImageDescription={full_desc}",
    ]
    for tag in flat_tags:
        cmd.append(f"-XMP-dc:Subject={tag}")
    for htag in hier_tags:
        cmd.append(f"-XMP-lr:HierarchicalSubject={htag}")
    cmd.append(str(sidecar_path))
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False, env=build_tool_env(), **no_window_popen_kwargs())
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError) as exc:
        _LOGGER.debug("ExifTool sidecar merge failed on %s: %s", rel, exc)
        return False


def remove_own_sidecars(
    archive_dir: Path,
    db: ArchiveDatabase,
    dry_run: bool = False,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    # Delete only XMP sidecars written by VaultPilot plus tracked video SRT subtitles, leaving foreign files intact.
    root = archive_dir.resolve()
    xmp_targets: list[Path] = []
    foreign_skipped = 0
    for cand in sorted(root.rglob("*.xmp")):
        if not cand.is_file():
            continue
        if is_own_sidecar(cand):
            xmp_targets.append(cand)
        else:
            foreign_skipped += 1

    srt_targets: list[Path] = []
    vtt_targets: list[Path] = []
    for rel_video in db.list_tracked_video_paths():
        srt_cand = Path(f"{root / rel_video}.srt")
        if srt_cand.is_file():
            srt_targets.append(srt_cand)
        vtt_cand = Path(f"{root / rel_video}.vtt")
        if vtt_cand.is_file():
            vtt_targets.append(vtt_cand)

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "xmp_to_remove": len(xmp_targets),
            "srt_to_remove": len(srt_targets),
            "vtt_to_remove": len(vtt_targets),
            "foreign_skipped": foreign_skipped,
            "paths": [p.relative_to(root).as_posix() for p in (xmp_targets + srt_targets + vtt_targets)[:50]],
        }

    removed_xmp = 0
    removed_srt = 0
    removed_vtt = 0
    affected_rels: list[str] = []
    for path in xmp_targets:
        rel_sidecar = path.relative_to(root).as_posix()
        media_rel = rel_sidecar[: -len(".xmp")]
        path.unlink(missing_ok=True)
        removed_xmp += 1
        affected_rels.append(media_rel)
    for path in srt_targets:
        path.unlink(missing_ok=True)
        removed_srt += 1
    for path in vtt_targets:
        path.unlink(missing_ok=True)
        removed_vtt += 1
    db.mark_sidecars_removed(affected_rels)
    if on_progress:
        on_progress(f"Removed {removed_xmp} VaultPilot .xmp, {removed_srt} .srt, and {removed_vtt} .vtt file(s); kept {foreign_skipped} foreign sidecar(s).")
    return {
        "ok": True,
        "dry_run": False,
        "xmp_removed": removed_xmp,
        "srt_removed": removed_srt,
        "vtt_removed": removed_vtt,
        "foreign_skipped": foreign_skipped,
    }


def write_item_xmp_sidecar(
    media_path: Path,
    rel: str,
    date_iso: str,
    people: list[str],
    vlm_data: dict[str, Any],
    transcript: str,
    backup_root: Path,
    merge_foreign: bool = False,
) -> str:
    # Write or safely merge one item's XMP sidecar; return "written", "merged", or "foreign".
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
    base_sidecar = media_path.with_suffix(".xmp")
    foreign = (sidecar_path.exists() and not is_own_sidecar(sidecar_path)) or (base_sidecar.exists() and not is_own_sidecar(base_sidecar))
    if foreign:
        target_merge = sidecar_path if sidecar_path.exists() else base_sidecar
        if merge_foreign and _merge_foreign_xmp_exiftool(target_merge, full_desc, flat_tags, hier_tags, backup_root, rel):
            return "merged"
        return "foreign"
    tmp_path = Path(f"{media_path}.xmp.tmp")
    tmp_path.write_text(xml_text, encoding="utf-8")
    tmp_path.replace(sidecar_path)
    return "written"


def run_stage5_xmp_and_fts(
    archive_dir: Path,
    db: ArchiveDatabase,
    force_all: bool = False,
    merge_foreign: bool = False,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, int]:
    # Atomically write dirty <file>.<ext>.xmp sidecars and refresh archive_index.db FTS5 rows.
    rows = db.list_exportable_items(force_all=force_all)
    written = 0
    merged = 0
    foreign_rows: list[list[str]] = []
    backup_root = db.work_dir / "sidecar_backups"
    with db.batch_pipeline() as conn:
        for row in rows:
            if wait_if_paused_or_stopped(db):
                break
            rel = str(row["rel_path"])
            media_path = archive_dir / rel
            if not media_path.exists():
                continue
            people: list[str] = json.loads(row["people_json"] or "[]")
            vlm_data: dict[str, Any] = json.loads(row["vlm_json"] or "{}")
            transcript = str(row["transcript_text"] or "")
            date_iso = str(row["date_iso"] or "")
            media_type = str(row["media_type"] or "image")

            status = write_item_xmp_sidecar(
                media_path,
                rel,
                date_iso,
                people,
                vlm_data,
                transcript,
                backup_root,
                merge_foreign=merge_foreign,
            )
            if status == "written":
                written += 1
            elif status == "merged":
                merged += 1
            else:
                foreign_rows.append([rel])

            db.upsert_fts_entry(rel, date_iso, people, vlm_data, transcript, media_type=media_type)
            db.set_xmp_done(rel, conn=conn)
            conn.commit()
            if on_progress and written % 250 == 0:
                on_progress(f"Stage 5 XMP & Search Index: exported {written}/{len(rows)} items...")
    conflicts_tmp = db.work_dir / "sidecar_conflicts.csv.tmp"
    with conflicts_tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["rel_path"])
        writer.writerows(foreign_rows)
    conflicts_tmp.replace(db.work_dir / "sidecar_conflicts.csv")
    if foreign_rows and on_progress:
        on_progress(f"Stage 5: kept {len(foreign_rows)} existing sidecars from other apps (see sidecar_conflicts.csv).")
    return {"xmp_written": written, "xmp_merged": merged, "xmp_skipped_foreign": len(foreign_rows)}
