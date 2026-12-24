"""Calibration pieces shared by every inspection's calibrate script (capacitor, box count).

Pure helpers only: gates, the 95% bound, a seeded stratified (optionally grouped) split,
reproducible hashing and version capture. Inspection-specific scoring stays in each script.
"""
from __future__ import annotations

import hashlib
import platform
import random
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Callable, Hashable, Iterable, Sequence, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class Gates:
    min_negatives: int = 30
    min_positives: int = 30
    holdout_fraction: float = 0.4
    seed: int = 1234


def rule_of_three_upper_bound(n_negatives: int) -> float | None:
    """95% upper bound on the false-PASS rate when 0 false PASS were seen in n negatives."""
    return 3.0 / n_negatives if n_negatives > 0 else None


def stratified_split(
    items: Sequence[T],
    *,
    stratum_of: Callable[[T], Hashable],
    order_key: Callable[[T], object],
    fraction: float,
    seed: int,
    group_of: Callable[[T], Hashable] | None = None,
) -> tuple[list[T], list[T]]:
    """Seeded stratified split into (tuning, held_out); reproducible regardless of input order.

    Items sharing `group_of` (e.g. the same physical box) always land on the same side, so images of
    one box never appear in both splits. Strata are taken from the first item of each group.
    """
    units: dict[Hashable, list[T]] = {}
    for n, item in enumerate(sorted(items, key=order_key)):
        units.setdefault(group_of(item) if group_of else ("__item__", n), []).append(item)
    strata: dict[Hashable, list[list[T]]] = {}
    for unit in units.values():
        strata.setdefault(stratum_of(unit[0]), []).append(unit)
    tuning: list[T] = []
    held: list[T] = []
    for key in sorted(strata, key=repr):
        group_units = strata[key]
        random.Random(f"{seed}:{key!r}").shuffle(group_units)
        n_held = round(len(group_units) * fraction)
        for unit in group_units[:n_held]:
            held.extend(unit)
        for unit in group_units[n_held:]:
            tuning.extend(unit)
    return tuning, held


def sha_of_files(entries: Iterable[tuple[str, str, Path]]) -> str:
    """Hash (name, label text, file bytes) triples in name order: identifies a labelled sample set."""
    h = hashlib.sha256()
    for name, text, path in sorted(entries, key=lambda e: e[0]):
        h.update(name.encode())
        h.update(text.encode())
        h.update(hashlib.sha256(Path(path).read_bytes()).digest())
    return h.hexdigest()


def runtime_versions(packages: Iterable[str]) -> dict:
    versions = {"python": platform.python_version()}
    for pkg in packages:
        try:
            versions[pkg] = metadata.version(pkg)
        except Exception:
            versions[pkg] = "unknown"
    return versions
