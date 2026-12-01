"""SQLite checkpoint state and FTS5 full-text media index."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any


def utc_now_iso() -> str:
    # Return UTC ISO-8601 timestamp string.
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class ArchiveDatabase:
    """Manages pipeline checkpoints (pipeline.db) and FTS5 search (archive_index.db)."""

    def __init__(self, work_dir: Path) -> None:
        self.work_dir = work_dir
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.pipeline_path = self.work_dir / "pipeline.db"
        self.index_path = self.work_dir / "archive_index.db"
        self._init_pipeline_db()
        self._init_index_db()

    def _connect(self, path: Path) -> sqlite3.Connection:
        conn = sqlite3.connect(str(path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_pipeline_db(self) -> None:
        with self._connect(self.pipeline_path) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS media_items (
                    rel_path TEXT PRIMARY KEY,
                    sha256 TEXT NOT NULL DEFAULT '',
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    media_type TEXT NOT NULL DEFAULT 'unknown',
                    date_iso TEXT NOT NULL DEFAULT '',
                    date_source TEXT NOT NULL DEFAULT '',
                    dup_group TEXT NOT NULL DEFAULT '',
                    people_json TEXT NOT NULL DEFAULT '[]',
                    transcript_text TEXT NOT NULL DEFAULT '',
                    vlm_json TEXT NOT NULL DEFAULT '',
                    audited INTEGER NOT NULL DEFAULT 0,
                    dated INTEGER NOT NULL DEFAULT 0,
                    duped INTEGER NOT NULL DEFAULT 0,
                    transcribed INTEGER NOT NULL DEFAULT 0,
                    captioned INTEGER NOT NULL DEFAULT 0,
                    xmp_written INTEGER NOT NULL DEFAULT 0,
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

    def _init_index_db(self) -> None:
        with self._connect(self.index_path) as conn:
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
                    tokenize='porter unicode61'
                );
                """
            )

    def upsert_audit_item(self, rel_path: str, sha256: str, size_bytes: int, media_type: str, corrupt: bool) -> None:
        # Insert or refresh audited item without resetting downstream progress if hash matches.
        now = utc_now_iso()
        with self._connect(self.pipeline_path) as conn:
            existing = conn.execute("SELECT sha256 FROM media_items WHERE rel_path = ?", (rel_path,)).fetchone()
            if existing and existing["sha256"] == sha256 and sha256:
                conn.execute(
                    "UPDATE media_items SET audited = 1, corrupt_flag = ?, updated_at = ? WHERE rel_path = ?",
                    (1 if corrupt else 0, now, rel_path),
                )
                return
            conn.execute(
                """
                INSERT INTO media_items (rel_path, sha256, size_bytes, media_type, audited, corrupt_flag, updated_at)
                VALUES (?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    sha256 = excluded.sha256,
                    size_bytes = excluded.size_bytes,
                    media_type = excluded.media_type,
                    audited = 1,
                    corrupt_flag = excluded.corrupt_flag,
                    updated_at = excluded.updated_at
                """,
                (rel_path, sha256, size_bytes, media_type, 1 if corrupt else 0, now),
            )

    def set_date_info(self, rel_path: str, date_iso: str, date_source: str) -> None:
        # Persist normalized date metadata and mark dated=1.
        with self._connect(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE media_items SET date_iso = ?, date_source = ?, dated = 1, updated_at = ? WHERE rel_path = ?",
                (date_iso, date_source, utc_now_iso(), rel_path),
            )

    def set_dup_info(self, rel_path: str, dup_group: str) -> None:
        # Persist duplicate group marker and mark duped=1.
        with self._connect(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE media_items SET dup_group = ?, duped = 1, updated_at = ? WHERE rel_path = ?",
                (dup_group, utc_now_iso(), rel_path),
            )

    def set_whisper_result(self, rel_path: str, transcript_text: str, error_code: str = "") -> None:
        # Persist video Whisper transcript and completion status.
        with self._connect(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE media_items SET transcript_text = ?, transcribed = 1, last_error_code = ?, updated_at = ? WHERE rel_path = ?",
                (transcript_text, error_code, utc_now_iso(), rel_path),
            )

    def set_people_json(self, rel_path: str, people: list[str]) -> None:
        # Store recognized face names JSON list for an item.
        with self._connect(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE media_items SET people_json = ?, updated_at = ? WHERE rel_path = ?",
                (json.dumps(people), utc_now_iso(), rel_path),
            )

    def set_vlm_result(self, rel_path: str, vlm_json: str) -> None:
        # Persist structured VLM JSON output and clear error code.
        with self._connect(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE media_items SET vlm_json = ?, captioned = 1, last_error_code = '', updated_at = ? WHERE rel_path = ?",
                (vlm_json, utc_now_iso(), rel_path),
            )

    def set_xmp_done(self, rel_path: str) -> None:
        # Mark XMP sidecar export as complete.
        with self._connect(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE media_items SET xmp_written = 1, updated_at = ? WHERE rel_path = ?",
                (utc_now_iso(), rel_path),
            )

    def set_error_code(self, rel_path: str, error_code: str) -> None:
        # Record non-fatal stage error code without halting batch run.
        with self._connect(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE media_items SET last_error_code = ?, updated_at = ? WHERE rel_path = ?",
                (error_code, utc_now_iso(), rel_path),
            )

    def get_item(self, rel_path: str) -> dict[str, Any] | None:
        # Fetch one row by relative archive path.
        with self._connect(self.pipeline_path) as conn:
            row = conn.execute("SELECT * FROM media_items WHERE rel_path = ?", (rel_path,)).fetchone()
            return dict(row) if row else None

    def list_pending_dates(self) -> list[dict[str, Any]]:
        # Return healthy items awaiting date normalization.
        with self._connect(self.pipeline_path) as conn:
            rows = conn.execute("SELECT * FROM media_items WHERE dated = 0 AND corrupt_flag = 0 ORDER BY rel_path").fetchall()
            return [dict(row) for row in rows]

    def list_healthy_items(self) -> list[dict[str, Any]]:
        # Return all non-corrupt items ordered by relative path.
        with self._connect(self.pipeline_path) as conn:
            rows = conn.execute("SELECT * FROM media_items WHERE corrupt_flag = 0 ORDER BY rel_path").fetchall()
            return [dict(row) for row in rows]

    def list_pending_whisper(self) -> list[dict[str, Any]]:
        # Return un-transcribed non-corrupt video rows.
        with self._connect(self.pipeline_path) as conn:
            rows = conn.execute(
                "SELECT * FROM media_items WHERE media_type = 'video' AND transcribed = 0 AND corrupt_flag = 0 ORDER BY rel_path"
            ).fetchall()
            return [dict(row) for row in rows]

    def list_pending_vlm(self) -> list[dict[str, Any]]:
        # Return non-corrupt items awaiting VLM captioning.
        with self._connect(self.pipeline_path) as conn:
            rows = conn.execute("SELECT * FROM media_items WHERE captioned = 0 AND corrupt_flag = 0 ORDER BY rel_path").fetchall()
            return [dict(row) for row in rows]

    def list_exportable_items(self) -> list[dict[str, Any]]:
        # Return enriched items ready for XMP sidecar and FTS5 export.
        with self._connect(self.pipeline_path) as conn:
            rows = conn.execute(
                "SELECT * FROM media_items WHERE corrupt_flag = 0 AND (captioned = 1 OR transcribed = 1 OR dated = 1) ORDER BY rel_path"
            ).fetchall()
            return [dict(row) for row in rows]

    def set_control_stage(self, stage: str) -> None:
        # Update active pipeline stage label.
        with self._connect(self.pipeline_path) as conn:
            conn.execute("UPDATE pipeline_control SET current_stage = ?, updated_at = ? WHERE id = 1", (stage, utc_now_iso()))

    def set_control_flags(self, paused: int, stop_requested: int) -> None:
        # Update pause and stop request flags cleanly.
        with self._connect(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE pipeline_control SET paused = ?, stop_requested = ?, updated_at = ? WHERE id = 1",
                (paused, stop_requested, utc_now_iso()),
            )

    def set_control_avg_vlm_ms(self, avg_vlm_ms: float) -> None:
        # Update rolling VLM latency average for ETA telemetry.
        with self._connect(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE pipeline_control SET avg_vlm_ms = ?, updated_at = ? WHERE id = 1",
                (avg_vlm_ms, utc_now_iso()),
            )

    def reset_control_idle(self) -> None:
        # Reset singleton control row to idle.
        with self._connect(self.pipeline_path) as conn:
            conn.execute(
                "UPDATE pipeline_control SET current_stage = 'idle', paused = 0, stop_requested = 0, updated_at = ? WHERE id = 1",
                (utc_now_iso(),),
            )

    def get_control(self) -> dict[str, Any]:
        # Return current pipeline control state.
        with self._connect(self.pipeline_path) as conn:
            row = conn.execute("SELECT * FROM pipeline_control WHERE id = 1").fetchone()
            return dict(row) if row else {"current_stage": "idle", "paused": 0, "stop_requested": 0, "avg_vlm_ms": 0.0}

    def get_sanitized_metrics(self) -> dict[str, Any]:
        # Compute numeric aggregate progress and error code counts without exposing paths or content.
        with self._connect(self.pipeline_path) as conn:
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
        people_str = ", ".join(people)
        with self._connect(self.index_path) as conn:
            conn.execute("DELETE FROM media_fts WHERE rel_path = ?", (rel_path,))
            conn.execute(
                """
                INSERT INTO media_fts (
                    rel_path, year, month, day, people, summary, detailed_description, tags, ocr_text, transcript
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (rel_path, year, month, day, people_str, summary, detailed, tags, ocr_text, transcript),
            )

    def search_fts(self, query: str, limit: int = 50) -> list[dict[str, Any]]:
        # Execute safe FTS5 search supporting multi-term queries such as 'car 2005'.
        cleaned = " ".join(tok for tok in query.replace('"', " ").split() if tok)
        if not cleaned:
            return []
        fts_query = " AND ".join(f'"{tok}"' for tok in cleaned.split())
        with self._connect(self.index_path) as conn:
            rows = conn.execute(
                """
                SELECT rel_path, year, month, day, people, summary, tags, ocr_text,
                       bm25(media_fts) AS rank
                FROM media_fts
                WHERE media_fts MATCH ?
                ORDER BY rank
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
            return [dict(row) for row in rows]
