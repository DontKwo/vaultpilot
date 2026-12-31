"""Model-based test: bucketed clustering equals the all-pairs reference, and scales."""
import random
import time

import pytest

from vaultpilot.media_ops import _cluster_visual_phashes


def _reference(entries: list[tuple[str, str]], max_distance: int = 4) -> list[list[tuple[str, str]]]:
    parsed = [(rel, hstr, int(hstr, 16)) for rel, hstr in entries]
    used = [False] * len(parsed)
    clusters: list[list[tuple[str, str]]] = []
    for idx, (item_rel, item_hex, item_bits) in enumerate(parsed):
        if used[idx]:
            continue
        group = [(item_rel, item_hex)]
        for other_idx in range(idx + 1, len(parsed)):
            if not used[other_idx] and (item_bits ^ parsed[other_idx][2]).bit_count() <= max_distance:
                used[other_idx] = True
                group.append((parsed[other_idx][0], parsed[other_idx][1]))
        if len(group) > 1:
            used[idx] = True
            clusters.append(group)
    return clusters


def _mutate_bits(base: int, generator: random.Random) -> int:
    variant = base
    for bit_idx in generator.sample(range(64), generator.randint(1, 7)):
        variant ^= 1 << bit_idx
    return variant


def _random_entries(seed: int, base_count: int) -> list[tuple[str, str]]:
    generator = random.Random(seed)
    values: list[int] = []
    for _ in range(base_count):
        base = generator.getrandbits(64)
        values.append(base)
        for _ in range(generator.randint(0, 3)):
            values.append(_mutate_bits(base, generator))
    generator.shuffle(values)
    return [(f"file_{idx}.jpg", f"{hash_val:016x}") for idx, hash_val in enumerate(values)]


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_bucketed_clusters_equal_all_pairs_reference(seed: int) -> None:
    entries = _random_entries(seed, base_count=300)
    assert _cluster_visual_phashes(entries) == _reference(entries)


def test_twenty_thousand_hashes_cluster_quickly() -> None:
    entries = _random_entries(99, base_count=8000)
    started = time.monotonic()
    clusters = _cluster_visual_phashes(entries)
    assert time.monotonic() - started < 20
    assert isinstance(clusters, list)
