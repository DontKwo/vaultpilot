"""Table-driven tests for non-ASCII search queries."""
from pathlib import Path

import pytest

from vaultpilot.db import ArchiveDatabase


@pytest.mark.parametrize(
    ("query", "expected"),
    [("niños", ["a.jpg"]), ("cumpleaños", ["a.jpg"]), ("CUMPLEAÑOS", ["a.jpg"]), ("fiesta niños", ["a.jpg"]), ("日本", []), ("!!!", []), ("", ["a.jpg"])],
)
def test_search_handles_non_ascii_queries(tmp_path: Path, query: str, expected: list[str]) -> None:
    db = ArchiveDatabase(tmp_path / "work")
    db.upsert_fts_entry("a.jpg", "2019-07-04", [], {"summary": "Fiesta de cumpleaños", "tags": ["niños"]}, "", media_type="image")
    assert [row["rel_path"] for row in db.search_fts(query)] == expected
