"""Combine the per-frame cell results of ONE tracked box into its verdict (pure, deterministic, no I/O).

Per cell, over the evidence frames (frames where a grid was found and the image was usable):
  hard failure (MISSING / MISALIGNED / SIZE_ANOMALY) in >= fail_min_frames frames AND >= fail_frac of them -> FAIL
  any hard failure seen, but not confirmed                                                              -> REVIEW
  OK in >= ok_frac of the frames, no hard failure                                                       -> OK
  otherwise                                                                                              -> REVIEW
Box: any FAIL cell -> FAIL; fewer than min_frames evidence frames -> UNCERTAIN; every cell OK -> PASS; else UNCERTAIN.

So a defect is never averaged away: one good frame cannot cancel repeated hard failures, and a cell that failed even
once keeps the box out of PASS. A wire hiding a capacitor in one or two frames costs a PASS (UNCERTAIN), never a
false FAIL. PASS also needs min_frames of evidence, never one lucky frame.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from app.core.schemas import Status
from app.inspections.box_count.config import TemporalLimits
from app.inspections.box_count.models import MISALIGNED, MISSING, OK, REVIEW, SIZE_ANOMALY, Cell

HARD = (MISSING, MISALIGNED, SIZE_ANOMALY)


@dataclass(frozen=True)
class TrackVerdict:
    status: Status
    reason: str
    frames: int                      # evidence frames used
    cells: dict[tuple[int, int], str]  # (row, col) -> OK / REVIEW / a hard-failure class


def aggregate(frames: list[list[Cell]], lim: TemporalLimits) -> TrackVerdict:
    n = len(frames)
    if n == 0:
        return TrackVerdict(Status.UNCERTAIN, "No usable frame of this box was inspected.", 0, {})
    per_cell: dict[tuple[int, int], list[str]] = {}
    for cells in frames:
        for c in cells:
            per_cell.setdefault((c.row, c.col), []).append(c.status)
    verdict: dict[tuple[int, int], str] = {}
    for key, seen in per_cell.items():
        hard = Counter(s for s in seen if s in HARD)
        n_hard = sum(hard.values())
        if n_hard >= lim.fail_min_frames and n_hard / len(seen) >= lim.fail_frac:
            verdict[key] = hard.most_common(1)[0][0]
        elif n_hard == 0 and seen.count(OK) / len(seen) >= lim.ok_frac:
            verdict[key] = OK
        else:
            verdict[key] = REVIEW
    failed = sorted(k for k, s in verdict.items() if s in HARD)
    review = sorted(k for k, s in verdict.items() if s == REVIEW)
    where = lambda keys: ", ".join(f"r{r}c{c}" for r, c in keys[:5]) + (f" +{len(keys) - 5} more" if len(keys) > 5 else "")
    if failed:
        return TrackVerdict(Status.FAIL, f"Over {n} frames, repeatedly failed: {where(failed)}.", n, verdict)
    if n < lim.min_frames:
        return TrackVerdict(Status.UNCERTAIN, f"Only {n} usable frame(s); {lim.min_frames} are needed before PASS.", n, verdict)
    if review:
        return TrackVerdict(Status.UNCERTAIN, f"Over {n} frames, not confirmed OK: {where(review)}.", n, verdict)
    return TrackVerdict(Status.PASS, f"All {len(verdict)} cells OK in at least {int(lim.ok_frac * 100)}% of {n} frames.", n, verdict)
