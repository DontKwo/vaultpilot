"""Tests for search result thumbnails and safe path guards."""
import io
from pathlib import Path
from PIL import Image
import pytest
import urllib.error
import urllib.request

from vaultpilot.config import AppConfig, save_config
from vaultpilot.gui.server import start_local_server
from vaultpilot.media_ops import render_thumbnail


def _seed_thumb_archive(tmp_path: Path) -> tuple[Path, Path]:
    archive = tmp_path / "archive"
    (archive / "2019").mkdir(parents=True)
    Image.new("RGB", (400, 300), color=(40, 120, 200)).save(archive / "2019" / "a.jpg", format="JPEG")
    (archive / "note.txt").write_text("hello", encoding="utf-8")
    outside = tmp_path / "outside.jpg"
    Image.new("RGB", (100, 100), color=(200, 40, 40)).save(outside, format="JPEG")
    return archive, outside


def test_render_thumbnail_valid_image(tmp_path: Path) -> None:
    archive, _ = _seed_thumb_archive(tmp_path)
    data = render_thumbnail(str(archive), "2019/a.jpg")
    assert data is not None and data.startswith(b"\xff\xd8")
    with Image.open(io.BytesIO(data)) as img:
        assert img.width <= 256


@pytest.mark.parametrize("rel_kind", ["../outside.jpg", "ABS_OUTSIDE", "note.txt", "missing.jpg", ""])
def test_render_thumbnail_rejects_invalid_paths(tmp_path: Path, rel_kind: str) -> None:
    archive, outside = _seed_thumb_archive(tmp_path)
    rel = str(outside) if rel_kind == "ABS_OUTSIDE" else rel_kind
    assert render_thumbnail(str(archive), rel) is None


def test_http_thumb_endpoint_and_cross_site_guard(tmp_path: Path) -> None:
    archive, _ = _seed_thumb_archive(tmp_path)
    cfg_path = tmp_path / "config.yaml"
    save_config(AppConfig(archive_dir=str(archive), work_dir=str(tmp_path / "work")), cfg_path)
    server, url, api = start_local_server(config_path=cfg_path)
    token = str(getattr(api, "api_token", ""))
    try:
        # Unauthenticated /thumb request is refused
        with pytest.raises(urllib.error.HTTPError) as missing_exc:
            urllib.request.urlopen(f"{url}/thumb?rel=2019/a.jpg", timeout=10)
        assert missing_exc.value.code == 403

        with urllib.request.urlopen(f"{url}/thumb?rel=2019/a.jpg&token={token}", timeout=10) as resp:
            assert resp.status == 200
            assert resp.headers.get("Content-Type") == "image/jpeg"
        req = urllib.request.Request(
            f"{url}/thumb?rel=2019/a.jpg&token={token}",
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req, timeout=10)
        assert exc_info.value.code == 403
    finally:
        server.shutdown()
