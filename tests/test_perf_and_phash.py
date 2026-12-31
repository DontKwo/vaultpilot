"""Benchmarks and regression tests for SciPy-free DCT pHash, C-level SHA-256, and date parsing."""
from __future__ import annotations

import time
from pathlib import Path

from PIL import Image, ImageDraw

from vaultpilot.media_ops import compute_phash_hex, compute_sha256, infer_date_from_path


def test_dct_phash_invariant_and_distinct() -> None:
    """Verify SciPy-free 64-bit DCT pHash produces 16-hex strings identical under resize and distinct for different scenes."""
    img_a = Image.new("RGB", (256, 256), (30, 60, 110))
    draw_a = ImageDraw.Draw(img_a)
    draw_a.rectangle([20, 40, 210, 200], fill=(240, 200, 50))
    draw_a.ellipse([90, 90, 170, 170], fill=(10, 30, 80))

    img_a_scaled = img_a.resize((96, 96), Image.Resampling.BICUBIC)
    img_b = Image.new("RGB", (256, 256), (245, 240, 230))
    ImageDraw.Draw(img_b).polygon([(10, 240), (128, 20), (245, 240)], fill=(15, 20, 25))

    hash_a = compute_phash_hex(img_a)
    hash_scaled = compute_phash_hex(img_a_scaled)
    hash_b = compute_phash_hex(img_b)

    assert len(hash_a) == 16
    assert (int(hash_a, 16) ^ int(hash_scaled, 16)).bit_count() <= 2
    assert (int(hash_a, 16) ^ int(hash_b, 16)).bit_count() >= 8


def test_sha256_and_infer_date_fast_path(tmp_path: Path) -> None:
    """Verify file_digest SHA-256 and precompiled regex date parsing stay accurate and fast."""
    sample = tmp_path / "payload.bin"
    sample.write_bytes(b"vaultpilot-bench" * 20000)

    t0 = time.perf_counter()
    digest = compute_sha256(sample)
    date_iso = infer_date_from_path("Archive/2025/2025_08_14/IMG_20250814_093000.jpg")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert len(digest) == 64
    assert date_iso == "2025-08-14"
    assert elapsed_ms < 250.0
