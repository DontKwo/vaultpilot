"""SQLite checkpoint state and FTS5 full-text media index."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any, Iterator


def utc_now_iso() -> str:
    # Return UTC ISO-8601 timestamp string.
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def wait_if_paused_or_stopped(db: "ArchiveDatabase", poll_sec: float = 0.5) -> bool:
    # Pause cleanly when paused flag is set; return True if stop_requested.
    while True:
        ctrl = db.get_control()
        if ctrl.get("stop_requested"):
            return True
        if not ctrl.get("paused"):
            return False
        time.sleep(poll_sec)


class ArchiveDatabase:
    """Manages pipeline checkpoints (pipeline.db) and FTS5 search (archive_index.db)."""

    def __init__(self, work_dir: Path) -> None:
        self.work_dir = work_dir
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.pipeline_path = self.work_dir / "pipeline.db"
        self.index_path = self.work_dir / "archive_index.db"
        self._lock = threading.RLock()
        self._init_pipeline_db()
        self._init_index_db()

    def _connect(self, path: Path) -> sqlite3.Connection:
        conn = sqlite3.connect(str(path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    @contextmanager
    def _tx(self, path: Path) -> Iterator[sqlite3.Connection]:
        # Commit/rollback transaction and close SQLite connection cleanly on block exit.
        conn = self._connect(path)
        try:
            yield conn
            conn.commit()
        except sqlite3.Error:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def batch_pipeline(self) -> Iterator[sqlite3.Connection]:
        # Hold a single committed transaction across bulk pipeline loops for high throughput.
        with self._lock, self._tx(self.pipeline_path) as conn:
            yield conn

    def _migrate_media_items_columns(self, conn: sqlite3.Connection) -> None:
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(media_items)").fetchall()}
        if "mtime_ns" not in existing:
            conn.execute("ALTER TABLE media_items ADD COLUMN mtime_ns INTEGER NOT NULL DEFAULT 0")
        if "phash_hex" not in existing:
            conn.execute("ALTER TABLE media_items ADD COLUMN phash_hex TEXT NOT NULL DEFAULT ''")
        if "xmp_dirty" not in existing:
            conn.execute("ALTER TABLE media_items ADD COLUMN xmp_dirty INTEGER NOT NULL DEFAULT 0")
        if "transcript_segments_json" not in existing:
            conn.execute("ALTER TABLE media_items ADD COLUMN transcript_segments_json TEXT NOT NULL DEFAULT '[]'")
        if "media_meta_json" not in existing:
            conn.execute("ALTER TABLE media_items ADD COLUMN media_meta_json TEXT NOT NULL DEFAULT '{}'")

    def _init_pipeline_db(self) -> None:
        with self._lock, self._tx(self.pipeline_path) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS media_items (
                    rel_path TEXT PRIMARY KEY,
                    sha256 TEXT NOT NULL DEFAULT '',
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    mtime_ns INTEGER NOT NULL DEFAULT 0,
                    media_type TEXT NOT NULL DEFAULT 'unknown',
                    date_iso TEXT NOT NULL DEFAULT '',
                    date_source TEXT NOT NULL DEFAULT '',
                    dup_group TEXT NOT NULL DEFAULT '',
                    phash_hex TEXT NOT NULL DEFAULT '',
                    people_json TEXT NOT NULL DEFAULT '[]',
                    transcript_text TEXT NOT NULL DEFAULT '',
                    transcript_segments_json TEXT NOT NULL DEFAULT '[]',
                    media_meta_json TEXT NOT NULL DEFAULT '{}',
                    vlm_json TEXT NOT NULL DEFAULT '',
                    audited INTEGER NOT NULL DEFAULT 0,
                    dated INTEGER NOT NULL DEFAULT 0,
                    duped INTEGER NOT NULL DEFAULT 0,
                    transcribed INTEGER NOT NULL DEFAULT 0,
                    captioned INTEGER NOT NULL DEFAULT 0,
                    xmp_written INTEGER NOT NULL DEFAULT 0,
                    xmp_dirty INTEGER NOT NULL DEFAULT 0,
                    corrupt_flag INTEGER NOT NULL DEFAULT 0,
                    last_error_code TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS pipeline_control (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    current_stage TEXT NOT NULL DEFAULT 'idle',
                    paused INTEGER NOT NULL DEFAULT 0,
                    stop_requested INTEGER NOT NULL DEFAULT 0,
                    avg_vlm_ms REAL NOT NULL DEFAULT 0.0,
                    updated_at TEXT NOT NULL DEFAULT ''
                );
                INSERT OR IGNORE INTO pipeline_control (id, current_stage, paused, stop_requested, updated_at)
                VALUES (1, 'idle', 0, 0, '');
                """
            )
            self._migrate_media_items_columns(conn)

    def _init_index_db(self) -> None:
        expected_cols = {
            "rel_path",
            "year",
            "month",
            "day",
            "people",
            "summary",
            "detailed_description",
            "tags",
            "ocr_text",
            "transcript",
            "media_type",
            "setting",
            "event_type",
        }
        with self._lock, self._tx(self.index_path) as conn:
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(media_fts)").fetchall()}
            if cols and cols != expected_cols:
                conn.execute("DROP TABLE IF EXISTS media_fts")
            conn.executescript(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS media_fts USING fts5(
                    rel_path,
                    year,
                    month,
                    day,
                    people,
                    summary,
                    detailed_description,
                    tags,
                    ocr_text,
                    transcript,
                    media_type,
                    setting,
                    event_type,
                    tokenize='porter unicode61'
                );
                """
            )

    def upsert_audit_item(
        self,
        rel_path: str,
        sha256: str,
        size_bytes: int,
        media_type: str,
        corrupt: bool,
        mtime_ns: int = 0,
        last_error_code: str = "",
        media_meta_json: str = "{}",
        conn: sqlite3.Connection | None = None,
    ) -> str:
        # Insert, update, or migrate audited row across renames without losing AI work on identical bytes.
        now = utc_now_iso()
        corrupt_int = 1 if corrupt else 0
        meta_str = media_meta_json or "{}"

        def _apply(active_conn: sqlite3.Connection) -> str:
            existing = active_conn.execute("SELECT sha256 FROM media_items WHERE rel_path = ?", (rel_path,)).fetchone()
            if existing:
                if existing["sha256"] == sha256 and sha256:
                    active_conn.execute(
                        "UPDATE media_items SET audited = 1, mtime_ns = ?, corrupt_flag = ?, last_error_code = ?, media_meta_json = ?, updated_at = ? WHERE rel_path = ?",
                        (mtime_ns, corrupt_int, last_error_code, meta_str, now, rel_path),
                    )
                    return "unchanged"
                transcribed_val = 0 if media_type == "video" else 1
                active_conn.execute(
                    """
                    UPDATE media_items
                    SET sha256 = ?, size_bytes = ?, mtime_ns = ?, media_type = ?, audited = 1,
                        corrupt_flag = ?, dated = 0, duped = 0, phash_hex = '',
                        transcribed = ?, captioned = 0, xmp_dirty = 1, media_meta_json = ?, last_error_code = ?, updated_at = ?
                    WHERE rel_path = ?
                    """,
                    (sha256, size_bytes, mtime_ns, media_type, corrupt_int, transcribed_val, meta_str, last_error_code, now, rel_path),
                )
                return "modified"

            if sha256 and not corrupt:
                donor = active_conn.execute(
                    """
                    SELECT phash_hex, people_json, transcript_text, transcript_segments_json, vlm_json, transcribed, captioned
                    FROM media_items
                    WHERE sha256 = ? AND corrupt_flag = 0
                    ORDER BY captioned DESC, transcribed DESC
                    LIMIT 1
                    """,
                    (sha256,),
                ).fetchone()
                if donor and (donor["captioned"] or donor["transcribed"] or donor["phash_hex"] or donor["people_json"] != "[]"):
                    active_conn.execute(
                        """
                        INSERT INTO media_items (
                            rel_path, sha256, size_bytes, mtime_ns, media_type, phash_hex,
                            people_json, transcript_text, transcript_segments_json, media_meta_json, vlm_json,
                            audited, dated, duped, transcribed, captioned, xmp_written, xmp_dirty, corrupt_flag, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, ?, ?, 0, 1, 0, ?)
                        """,
                        (
                            rel_path,
                            sha256,
                            size_bytes,
                            mtime_ns,
                            media_type,
                            str(donor["phash_hex"] or ""),
                            str(donor["people_json"] or "[]"),
                            str(donor["transcript_text"] or ""),
                            str(donor["transcript_segments_json"] or "[]"),
                            meta_str,
                            str(donor["vlm_json"] or ""),
                            int(donor["transcribed"] or 0),
                            int(donor["captioned"] or 0),
                            now,
                        ),
                    )
                    return "moved"

            active_conn.execute(
                """
                INSERT INTO media_items (rel_path, sha256, size_bytes, mtime_ns, media_type, media_meta_json, audited, corrupt_flag, last_error_code, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (rel_path, sha256, size_bytes, mtime_ns, media_type, meta_str, corrupt_int, last_error_code, now),
            )
            return "new"

        if conn is not None:
            return _apply(conn)
        with self._lock, self._tx(self.pipeline_path) as own:
            return _apply(own)

    def refresh_file_fingerprint(
        self,
        rel_path: str,
        sha256: str,
        size_bytes: int,
        mtime_ns: int,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        # Update file size, mtime, and SHA-256 after local EXIF writes so next audit stays cached.
        sql = "UPDATE media_items SET sha256 = ?, size_bytes = ?, mtime_ns = ?, updated_at = ? WHERE rel_path = ?"
        params = (sha256, size_bytes, mtime_ns, utc_now_iso(), rel_path)
        if conn is not None:
            conn.execute(sql, params)
            return
        with self._lock, self._tx(self.pipeline_path) as own:
            own.execute(sql, params)

    def prune_missing_items(self, seen_rel_paths: set[str]) -> dict[str, int]:
        # Remove deleted or moved-away paths from pipeline.db and archive_index.db after full Stage 0 walk.
        with self._lock, self._tx(self.pipeline_path) as conn:
            rows = conn.execute("SELECT rel_path, sha256 FROM media_items").fetchall()
            present_hashes = {str(r["sha256"]) for r in rows if str(r["rel_path"]) in seen_rel_paths and r["sha256"]}
            missing = [(str(r["rel_path"]), str(r["sha256"])) for r in rows if str(r["rel_path"]) not in seen_rel_paths]
            if not missing:
                return {"pruned": 0, "renamed_moved": 0, "deleted": 0}
            moved = sum(1 for _, sha in missing if sha and sha in present_hashes)
            deleted = len(missing) - moved
            missing_rows = [(path,) for path, _ in missing]
            conn.executemany("DELETE FROM media_items WHERE rel_path = ?", missing_rows)

        with self._lock, self._tx(self.index_path) as idx_conn:
            idx_conn.executemany("DELETE FROM media_fts WHERE rel_path = ?", missing_rows)

        return {"pruned": len(missing_rows), "renamed_moved": moved, "deleted": deleted}

    def set_date_info(
        self,
        rel_path: str,
        date_iso: str,
        date_source: str,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        # Persist normalized date metadata and mark XMP dirty for Stage 5 export.
        sql = "UPDATE media_items SET date_iso = ?, date_source = ?, dated = 1, xmp_dirty = 1, updated_at = ? WHERE rel_path = ?"
        params = (date_iso, date_source, utc_now_iso(), rel_path)
        if conn is not None:
            conn.execute(sql, params)
            return
        with self._lock, self._tx(self.pipeline_path) as own:
            own.execute(sql, params)

    def set_dup_info(
        self,
        rel_path: str,
        dup_group: str,
        phash_hex: str = "",
        conn: sqlite3.Connection | None = None,
    ) -> None:
        # Persist duplicate group marker, cached perceptual hash, and mark duped=1.
        sql = "UPDATE media_items SET dup_group = ?, phash_hex = CASE WHEN ? != '' THEN ? ELSE phash_hex END, duped = 1, updated_at = ? WHERE rel_path = ?"
        params = (dup_group, phash_hex, phash_hex, utc_now_iso(), rel_path)
        if conn is not None:
            conn.execute(sql, params)
            return
        with self._lock, self._tx(self.pipeline_path) as own:
            own.execute(sql, params)

    def set_whisper_result(
        self,
        rel_path: str,
        transcript_text: str,
        error_code: str = "",
        segments: list[dict[str, Any]] | None = None,
    ) -> None:
        # Mark transcribed=1 cleanly and store timestamped cue segments alongside plain transcript text.
        done_flag = 0 if error_code else 1
        dirty_flag = 1 if not error_code else 0
        seg_payload = json.dumps(segments or [])
        with self._lock, self._tx(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE media_items SET transcript_text = ?, transcript_segments_json = ?, transcribed = ?, xmp_dirty = CASE WHEN ? = 1 THEN 1 ELSE xmp_dirty END, last_error_code = ?, updated_at = ? WHERE rel_path = ?",
                (transcript_text, seg_payload, done_flag, dirty_flag, error_code, utc_now_iso(), rel_path),
            )

    def set_media_meta(
        self,
        rel_path: str,
        meta: dict[str, Any],
        conn: sqlite3.Connection | None = None,
    ) -> None:
        # Store technical width, height, duration, codec, and camera details for instant viewer inspection.
        sql = "UPDATE media_items SET media_meta_json = ?, updated_at = ? WHERE rel_path = ?"
        params = (json.dumps(meta), utc_now_iso(), rel_path)
        if conn is not None:
            conn.execute(sql, params)
            return
        with self._lock, self._tx(self.pipeline_path) as own:
            own.execute(sql, params)

    def set_people_json(self, rel_path: str, people: list[str]) -> None:
        # Store recognized face names JSON list and mark XMP dirty.
        with self._lock, self._tx(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE media_items SET people_json = ?, xmp_dirty = 1, updated_at = ? WHERE rel_path = ?",
                (json.dumps(people), utc_now_iso(), rel_path),
            )

    def update_people_diff(self, rel_path: str, people: list[str], mark_recaption: bool = True) -> None:
        # Update changed Immich face labels and optionally requeue item for differential VLM captioning.
        with self._lock, self._tx(self.pipeline_path) as conn:
            if mark_recaption:
                conn.execute(
                    "UPDATE media_items SET people_json = ?, xmp_dirty = 1, captioned = 0, updated_at = ? WHERE rel_path = ?",
                    (json.dumps(people), utc_now_iso(), rel_path),
                )
            else:
                conn.execute(
                    "UPDATE media_items SET people_json = ?, xmp_dirty = 1, updated_at = ? WHERE rel_path = ?",
                    (json.dumps(people), utc_now_iso(), rel_path),
                )

    def get_people_state_map(self) -> dict[str, list[str]]:
        # Return rel_path -> saved people list for detecting differential Immich face-name updates.
        with self._lock, self._tx(self.pipeline_path) as conn:
            rows = conn.execute("SELECT rel_path, people_json FROM media_items WHERE corrupt_flag = 0").fetchall()
            out: dict[str, list[str]] = {}
            for row in rows:
                try:
                    out[str(row["rel_path"])] = sorted(str(p) for p in json.loads(row["people_json"] or "[]") if str(p))
                except (json.JSONDecodeError, TypeError):
                    out[str(row["rel_path"])] = []
            return out

    def set_vlm_result(self, rel_path: str, vlm_json: str) -> None:
        # Persist structured VLM JSON output, clear error code, and mark XMP dirty.
        with self._lock, self._tx(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE media_items SET vlm_json = ?, captioned = 1, xmp_dirty = 1, last_error_code = '', updated_at = ? WHERE rel_path = ?",
                (vlm_json, utc_now_iso(), rel_path),
            )

    def set_xmp_done(self, rel_path: str, conn: sqlite3.Connection | None = None) -> None:
        # Mark XMP sidecar export clean and complete.
        sql = "UPDATE media_items SET xmp_written = 1, xmp_dirty = 0, updated_at = ? WHERE rel_path = ?"
        params = (utc_now_iso(), rel_path)
        if conn is not None:
            conn.execute(sql, params)
            return
        with self._lock, self._tx(self.pipeline_path) as own:
            own.execute(sql, params)

    def set_error_code(self, rel_path: str, error_code: str) -> None:
        # Record non-fatal stage error code without halting batch run.
        with self._lock, self._tx(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE media_items SET last_error_code = ?, updated_at = ? WHERE rel_path = ?",
                (error_code, utc_now_iso(), rel_path),
            )

    def clear_retryable_errors(self) -> int:
        # Clear recorded error codes so failed Whisper/VLM items retry cleanly.
        with self._lock, self._tx(self.pipeline_path) as conn:
            cur = conn.execute(
                "UPDATE media_items SET last_error_code = '', updated_at = ? WHERE last_error_code != '' AND corrupt_flag = 0",
                (utc_now_iso(),),
            )
            return int(cur.rowcount or 0)

    def get_item(self, rel_path: str) -> dict[str, Any] | None:
        # Fetch one row by relative archive path.
        with self._lock, self._tx(self.pipeline_path) as conn:
            row = conn.execute("SELECT * FROM media_items WHERE rel_path = ?", (rel_path,)).fetchone()
            return dict(row) if row else None

    def get_audit_index(self) -> dict[str, dict[str, Any]]:
        # Return lightweight rel_path -> {sha256, size_bytes, mtime_ns, corrupt_flag} lookup map.
        with self._lock, self._tx(self.pipeline_path) as conn:
            rows = conn.execute("SELECT rel_path, sha256, size_bytes, mtime_ns, corrupt_flag FROM media_items").fetchall()
            return {str(r["rel_path"]): dict(r) for r in rows}

    def list_pending_dates(self) -> list[dict[str, Any]]:
        # Return healthy items awaiting date normalization.
        with self._lock, self._tx(self.pipeline_path) as conn:
            rows = conn.execute("SELECT * FROM media_items WHERE dated = 0 AND corrupt_flag = 0 ORDER BY rel_path").fetchall()
            return [dict(row) for row in rows]

    def list_healthy_items(self) -> list[dict[str, Any]]:
        # Return all non-corrupt items ordered by relative path.
        with self._lock, self._tx(self.pipeline_path) as conn:
            rows = conn.execute("SELECT * FROM media_items WHERE corrupt_flag = 0 ORDER BY rel_path").fetchall()
            return [dict(row) for row in rows]

    def list_pending_whisper(self) -> list[dict[str, Any]]:
        # Return un-transcribed non-corrupt video rows.
        with self._lock, self._tx(self.pipeline_path) as conn:
            rows = conn.execute(
                "SELECT * FROM media_items WHERE media_type = 'video' AND transcribed = 0 AND corrupt_flag = 0 ORDER BY rel_path"
            ).fetchall()
            return [dict(row) for row in rows]

    def list_pending_vlm(self) -> list[dict[str, Any]]:
        # Return non-corrupt items awaiting VLM captioning.
        with self._lock, self._tx(self.pipeline_path) as conn:
            rows = conn.execute("SELECT * FROM media_items WHERE captioned = 0 AND corrupt_flag = 0 ORDER BY rel_path").fetchall()
            return [dict(row) for row in rows]

    def list_exportable_items(self, force_all: bool = False) -> list[dict[str, Any]]:
        # Return enriched items needing initial or updated XMP sidecar and FTS5 export.
        with self._lock, self._tx(self.pipeline_path) as conn:
            if force_all:
                rows = conn.execute(
                    "SELECT * FROM media_items WHERE corrupt_flag = 0 AND last_error_code != 'video_keyframe_empty' AND (captioned = 1 OR transcribed = 1 OR dated = 1) ORDER BY rel_path"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM media_items WHERE corrupt_flag = 0 AND last_error_code != 'video_keyframe_empty' AND (captioned = 1 OR transcribed = 1 OR dated = 1) AND (xmp_written = 0 OR xmp_dirty = 1) ORDER BY rel_path"
                ).fetchall()
            return [dict(row) for row in rows]

    def list_tracked_video_paths(self) -> list[str]:
        # Return relative paths of tracked video items in pipeline.db.
        with self._lock, self._tx(self.pipeline_path) as conn:
            rows = conn.execute("SELECT rel_path FROM media_items WHERE media_type = 'video' ORDER BY rel_path").fetchall()
            return [str(r["rel_path"]) for r in rows]

    def mark_sidecars_removed(self, rel_paths: list[str]) -> None:
        # Reset sidecar export flags after undo removal so subsequent runs re-export cleanly.
        if not rel_paths:
            return
        now = utc_now_iso()
        with self._lock, self._tx(self.pipeline_path) as conn:
            conn.executemany(
                "UPDATE media_items SET xmp_written = 0, xmp_dirty = 1, updated_at = ? WHERE rel_path = ?",
                [(now, rel) for rel in rel_paths],
            )

    def set_control_stage(self, stage: str) -> None:
        # Update active pipeline stage label.
        with self._lock, self._tx(self.pipeline_path) as conn:
            conn.execute("UPDATE pipeline_control SET current_stage = ?, updated_at = ? WHERE id = 1", (stage, utc_now_iso()))

    def set_control_flags(self, paused: int, stop_requested: int) -> None:
        # Update pause and stop request flags cleanly.
        with self._lock, self._tx(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE pipeline_control SET paused = ?, stop_requested = ?, updated_at = ? WHERE id = 1",
                (paused, stop_requested, utc_now_iso()),
            )

    def set_control_avg_vlm_ms(self, avg_vlm_ms: float) -> None:
        # Update rolling VLM latency average for ETA telemetry.
        with self._lock, self._tx(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE pipeline_control SET avg_vlm_ms = ?, updated_at = ? WHERE id = 1",
                (avg_vlm_ms, utc_now_iso()),
            )

    def reset_control_idle(self) -> None:
        # Reset singleton control row to idle.
        with self._lock, self._tx(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE pipeline_control SET current_stage = 'idle', paused = 0, stop_requested = 0, updated_at = ? WHERE id = 1",
                (utc_now_iso(),),
            )

    def get_control(self) -> dict[str, Any]:
        # Return current pipeline control state.
        with self._lock, self._tx(self.pipeline_path) as conn:
            row = conn.execute("SELECT * FROM pipeline_control WHERE id = 1").fetchone()
            return dict(row) if row else {"current_stage": "idle", "paused": 0, "stop_requested": 0, "avg_vlm_ms": 0.0}

    def get_sanitized_metrics(self) -> dict[str, Any]:
        # Compute numeric aggregate progress and error code counts without exposing paths or content.
        with self._lock, self._tx(self.pipeline_path) as conn:
            counts_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(audited), 0) AS audited,
                    COALESCE(SUM(dated), 0) AS dated,
                    COALESCE(SUM(duped), 0) AS duped,
                    COALESCE(SUM(transcribed), 0) AS transcribed,
                    COALESCE(SUM(captioned), 0) AS captioned,
                    COALESCE(SUM(xmp_written), 0) AS xmp_written,
                    COALESCE(SUM(corrupt_flag), 0) AS corrupt
                FROM media_items
                """
            ).fetchone()
            err_rows = conn.execute(
                "SELECT last_error_code, COUNT(*) AS cnt FROM media_items WHERE last_error_code != '' GROUP BY last_error_code"
            ).fetchall()
        control = self.get_control()
        return {
            "stage": control.get("current_stage", "idle"),
            "paused": bool(control.get("paused", 0)),
            "avg_vlm_ms": round(float(control.get("avg_vlm_ms", 0.0)), 1),
            "counts": dict(counts_row) if counts_row else {},
            "error_histogram": {str(r["last_error_code"]): int(r["cnt"]) for r in err_rows},
        }

    def upsert_fts_entry(
        self,
        rel_path: str,
        date_iso: str,
        people: list[str],
        vlm_data: dict[str, Any],
        transcript: str,
        media_type: str = "",
    ) -> None:
        # Replace FTS5 row for rel_path with latest structured metadata.
        parts = date_iso.split("-") if date_iso else []
        year = parts[0] if len(parts) >= 1 and len(parts[0]) == 4 else ""
        month = parts[1] if len(parts) >= 2 else ""
        day = parts[2][:2] if len(parts) >= 3 else ""
        summary = str(vlm_data.get("summary", ""))
        detailed = str(vlm_data.get("detailed_description", ""))
        tags = ", ".join(str(t) for t in vlm_data.get("tags", []))
        ocr_text = " ".join(str(x) for x in vlm_data.get("ocr_text", []))
        setting = str(vlm_data.get("setting", ""))
        event_type = str(vlm_data.get("event_type", ""))
        people_str = ", ".join(people)
        inferred_type = media_type or ("video" if transcript else "image")
        with self._lock, self._tx(self.index_path) as conn:
            conn.execute("DELETE FROM media_fts WHERE rel_path = ?", (rel_path,))
            conn.execute(
                """
                INSERT INTO media_fts (
                    rel_path, year, month, day, people, summary, detailed_description, tags, ocr_text, transcript, media_type, setting, event_type
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (rel_path, year, month, day, people_str, summary, detailed, tags, ocr_text, transcript, inferred_type, setting, event_type),
            )

    def _safe_json_obj(self, raw: Any, default: Any) -> Any:
        try:
            parsed = json.loads(str(raw or ""))
            return parsed if isinstance(parsed, type(default)) else default
        except (json.JSONDecodeError, TypeError):
            return default

    def get_item_detail(self, rel_path: str) -> dict[str, Any] | None:
        # Return parsed metadata, people, VLM fields, technical media_meta, and timestamped transcript cues.
        row = self.get_item(rel_path)
        fts_row: sqlite3.Row | None = None
        with self._lock, self._tx(self.index_path) as conn:
            fts_row = conn.execute("SELECT * FROM media_fts WHERE rel_path = ?", (rel_path,)).fetchone()
        if not row and not fts_row:
            return None
        vlm = self._safe_json_obj(row.get("vlm_json") if row else "{}", {})
        people = self._safe_json_obj(row.get("people_json") if row else "[]", [])
        segments = self._safe_json_obj(row.get("transcript_segments_json") if row else "[]", [])
        media_meta = self._safe_json_obj(row.get("media_meta_json") if row else "{}", {})
        if not vlm and fts_row:
            tags_raw = [t.strip() for t in str(fts_row["tags"] or "").split(",") if t.strip()]
            vlm = {
                "summary": str(fts_row["summary"] or ""),
                "detailed_description": str(fts_row["detailed_description"] or ""),
                "tags": tags_raw,
                "ocr_text": [x.strip() for x in str(fts_row["ocr_text"] or "").splitlines() if x.strip()],
                "setting": str(fts_row["setting"] or ""),
                "event_type": str(fts_row["event_type"] or ""),
            }
        if not people and fts_row and fts_row["people"]:
            people = [p.strip() for p in str(fts_row["people"]).split(",") if p.strip()]
        date_iso = str(row.get("date_iso") or "") if row else ""
        if not date_iso and fts_row and fts_row["year"]:
            date_iso = "-".join(p for p in (str(fts_row["year"]), str(fts_row["month"]), str(fts_row["day"])) if p)
        return {
            "rel_path": rel_path,
            "media_type": str(row.get("media_type") if row else (fts_row["media_type"] if fts_row else "image")),
            "date_iso": date_iso,
            "date_source": str(row.get("date_source") or "") if row else "",
            "size_bytes": int(row.get("size_bytes") or 0) if row else 0,
            "sha256": str(row.get("sha256") or "") if row else "",
            "dup_group": str(row.get("dup_group") or "") if row else "",
            "people": people,
            "vlm": vlm,
            "transcript_text": str(row.get("transcript_text") or "") if row else str(fts_row["transcript"] if fts_row else ""),
            "transcript_segments": segments,
            "media_meta": media_meta,
        }

    def update_item_user_metadata(
        self,
        rel_path: str,
        people: list[str] | None = None,
        tags: list[str] | None = None,
        summary: str | None = None,
        detailed_description: str | None = None,
        event_type: str | None = None,
    ) -> dict[str, Any]:
        # Save manual people, tag, caption, or event edits immediately to pipeline.db and FTS5 index.
        detail = self.get_item_detail(rel_path)
        if detail is None:
            raise ValueError(f"Unknown archive item: {rel_path}")
        next_people = sorted({p.strip() for p in people if p.strip()}) if people is not None else list(detail["people"])
        next_vlm = dict(detail["vlm"])
        if tags is not None:
            next_vlm["tags"] = [t.strip().lower() for t in tags if t.strip()]
        if summary is not None:
            next_vlm["summary"] = summary.strip()
        if detailed_description is not None:
            next_vlm["detailed_description"] = detailed_description.strip()
        if event_type is not None:
            next_vlm["event_type"] = event_type.strip() or "everyday"
        with self._lock, self._tx(self.pipeline_path) as conn:
            row = conn.execute("SELECT rel_path FROM media_items WHERE rel_path = ?", (rel_path,)).fetchone()
            if row:
                conn.execute(
                    "UPDATE media_items SET people_json = ?, vlm_json = ?, xmp_dirty = 1, updated_at = ? WHERE rel_path = ?",
                    (json.dumps(next_people), json.dumps(next_vlm), utc_now_iso(), rel_path),
                )
        self.upsert_fts_entry(
            rel_path,
            detail["date_iso"],
            next_people,
            next_vlm,
            detail["transcript_text"],
            media_type=detail["media_type"],
        )
        updated = self.get_item_detail(rel_path)
        assert updated is not None
        return updated

    def list_library_items_for_export(self) -> list[dict[str, Any]]:
        # Collect every healthy item and FTS record cleanly for generating portable offline viewers.
        with self._lock, self._tx(self.pipeline_path) as conn:
            pipe_rows = {
                str(r["rel_path"]): dict(r)
                for r in conn.execute("SELECT * FROM media_items WHERE corrupt_flag = 0 ORDER BY rel_path").fetchall()
            }
        with self._lock, self._tx(self.index_path) as idx_conn:
            fts_rows = {str(r["rel_path"]): dict(r) for r in idx_conn.execute("SELECT * FROM media_fts").fetchall()}
        all_paths = sorted(set(pipe_rows) | set(fts_rows))
        items: list[dict[str, Any]] = []
        for rel in all_paths:
            detail = self.get_item_detail(rel)
            if detail:
                items.append(detail)
        return items

    def get_search_facets(self) -> dict[str, Any]:
        # Return local UI dropdown years, indexed total, distinct people, and top tags.
        with self._lock, self._tx(self.index_path) as conn:
            yrs = [str(r["year"]) for r in conn.execute("SELECT DISTINCT year FROM media_fts WHERE year != '' ORDER BY year DESC").fetchall()]
            total_row = conn.execute("SELECT COUNT(*) AS cnt FROM media_fts").fetchone()
            facet_rows = conn.execute("SELECT people, tags, media_type, transcript FROM media_fts").fetchall()
        people_set: set[str] = set()
        tag_counts: dict[str, int] = {}
        video_with_transcript = 0
        for row in facet_rows:
            for person in str(row["people"] or "").split(","):
                cleaned_p = person.strip()
                if cleaned_p:
                    people_set.add(cleaned_p)
            for tag in str(row["tags"] or "").split(","):
                cleaned_t = tag.strip().lower()
                if cleaned_t:
                    tag_counts[cleaned_t] = tag_counts.get(cleaned_t, 0) + 1
            if row["media_type"] == "video" and str(row["transcript"] or "").strip():
                video_with_transcript += 1
        top_tags = [tok for tok, _ in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:40]]
        return {
            "years": yrs,
            "indexed": int(total_row["cnt"]) if total_row else 0,
            "people": sorted(people_set, key=str.casefold),
            "tags": top_tags,
            "videos_transcribed": video_with_transcript,
        }

    def search_fts(
        self,
        query: str,
        limit: int = 50,
        year: str = "",
        media_type: str = "",
        person: str = "",
        tag: str = "",
    ) -> list[dict[str, Any]]:
        # Execute crash-safe FTS5 search supporting natural tokens and year, type, person, and tag filters.
        tokens = re.findall(r"\w+", query)
        if query.strip() and not tokens:
            return []
        clauses: list[str] = []
        if tokens:
            clauses.append(" AND ".join(f'"{tok}"' for tok in tokens))
        if year.strip().isdigit():
            clauses.append(f'year : "{year.strip()}"')
        if media_type.strip() in {"image", "video"}:
            clauses.append(f'media_type : "{media_type.strip()}"')
        person_tokens = re.findall(r"\w+", person)
        if person_tokens:
            clauses.append(" AND ".join(f'people : "{tok}"' for tok in person_tokens))
        tag_tokens = re.findall(r"\w+", tag)
        if tag_tokens:
            clauses.append(" AND ".join(f'tags : "{tok}"' for tok in tag_tokens))
        if not clauses:
            with self._lock, self._tx(self.index_path) as conn:
                rows = conn.execute(
                    """
                    SELECT rel_path, year, month, day, people, summary, tags, ocr_text,
                           substr(transcript, 1, 240) AS transcript_snippet, media_type, setting, event_type, 0.0 AS rank
                    FROM media_fts
                    ORDER BY year DESC, month DESC, day DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
                return [dict(row) for row in rows]
        fts_query = " AND ".join(clauses)
        with self._lock, self._tx(self.index_path) as conn:
            rows = conn.execute(
                """
                SELECT rel_path, year, month, day, people, summary, tags, ocr_text,
                       substr(transcript, 1, 240) AS transcript_snippet, media_type, setting, event_type,
                       bm25(media_fts) AS rank
                FROM media_fts
                WHERE media_fts MATCH ?
                ORDER BY rank
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
            return [dict(row) for row in rows]
