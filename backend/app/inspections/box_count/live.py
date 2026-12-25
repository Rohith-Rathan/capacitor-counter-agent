"""Live conveyor inspection: locate -> track -> rectify -> measure (existing engine) -> combine frames -> verdict.

Framework-free and camera-free: the caller feeds (frame, timestamp) pairs from any source (camera, video file, test
generator) and gets back the verdicts that became final on that call. Per frame it locates every box (cheap, reduced
resolution) and updates the tracker. A track's frame is measured only when the box is wholly in view, big enough in the
camera's own pixels (rectifying must not invent resolution), every `inspect_every_n`-th frame, until `max_frames`
evidence frames exist. A track's verdict is final when it has that many frames or when the box leaves; evidence never
crosses from one track to another.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from app.core.image_input import ValidatedImage
from app.core.schemas import BoxReasonCode as F
from app.inspections.box_count.config import BoxThresholds
from app.inspections.box_count.engine_v1 import BoxCountEngine
from app.inspections.box_count.grid_segmenter import Grid, GridLayout
from app.inspections.box_count.locate import locate_boxes, rectify, tops_extent_cells
from app.inspections.box_count.temporal import TrackVerdict, aggregate
from app.inspections.box_count.tracking import BoxTracker, Track


@dataclass(frozen=True)
class FinalVerdict:
    track_id: int
    verdict: TrackVerdict
    ended_by: str  # "enough_frames" | "box_left"


@dataclass(frozen=True)
class FrameReport:
    verdicts: list[FinalVerdict]
    tracks: int          # boxes currently tracked
    inspected: int       # boxes measured in this frame
    elapsed_ms: float


def live_layout(thresholds: BoxThresholds) -> GridLayout:
    """Grid search layout for rectified crops: the pitch is known (canonical_pitch_px), so only a narrow range is tried."""
    layout = GridLayout()
    sc, _ = tops_extent_cells(layout, thresholds.cell.diameter_mm / thresholds.cell.cell_mm)
    share = 1 / (sc + 2)  # one pitch as a share of the crop's short side
    return GridLayout(pitch_frac=(0.9 * share, 1.1 * share))


class LiveInspector:
    def __init__(self, engine: BoxCountEngine, thresholds: BoxThresholds):
        self._engine = engine
        self._th = thresholds
        self._tracker = BoxTracker(thresholds.live)
        self._layout = engine.layout
        cell = thresholds.cell
        self._d_over_cell = cell.diameter_mm / cell.cell_mm

    def _measure(self, tr: Track, rgb: np.ndarray) -> list | None:
        """Cells of this box in this frame, or None if the frame is no evidence (too small, blurred, grid not found)."""
        live, lim = self._th.live, self._th.cell
        short_cells, _ = tops_extent_cells(self._layout, self._d_over_cell)
        if tr.find.short_px / short_cells < lim.min_pitch_px:  # the camera's own resolution, before rectifying
            return None
        crop = rectify(rgb, tr.find, self._layout, self._d_over_cell, live.canonical_pitch_px)
        p = live.canonical_pitch_px  # top-left capacitor centre: one pitch of margin plus half a capacitor
        hint = Grid(p + p * self._d_over_cell / 2, p + p * self._d_over_cell / 2, p, p)
        out = self._engine.inspect(ValidatedImage(rgb=crop, width=crop.shape[1], height=crop.shape[0], format="png"), hint)
        if not out.cells or out.flags & {F.IMAGE_QUALITY, F.BOX_NOT_FOUND, F.LOW_RESOLUTION, F.BOX_NOT_FULLY_VISIBLE}:
            return None
        return out.cells

    def process(self, rgb: np.ndarray, t: float) -> FrameReport:
        started = time.perf_counter()
        live, temporal = self._th.live, self._th.temporal
        ref = next(iter(self._tracker.tracks), None)
        margin = self._th.reliability.edge_margin_px
        finds = locate_boxes(rgb, self._layout, live, margin, ref.find.axis if ref else None)
        seen, ended = self._tracker.update(finds, t)
        verdicts: list[FinalVerdict] = []
        inspected = 0
        for tr in seen:
            tr.frames_seen += 1
            if tr.done or tr.hits < live.confirm_hits or not tr.find.complete or tr.frames_seen % live.inspect_every_n:
                continue
            cells = self._measure(tr, rgb)
            inspected += 1
            if cells is not None:
                tr.evidence.append(cells)
            if len(tr.evidence) >= temporal.max_frames:
                tr.done = True
                verdicts.append(FinalVerdict(tr.id, aggregate(tr.evidence, temporal), "enough_frames"))
        verdicts += [FinalVerdict(tr.id, aggregate(tr.evidence, temporal), "box_left") for tr in ended if not tr.done]
        return FrameReport(verdicts, len(self._tracker.tracks), inspected, (time.perf_counter() - started) * 1000)

    def flush(self) -> list[FinalVerdict]:
        """End of stream: every box still tracked gets its verdict from the evidence so far."""
        out = [FinalVerdict(tr.id, aggregate(tr.evidence, self._th.temporal), "box_left")
               for tr in self._tracker.tracks if not tr.done]
        self._tracker.tracks = []
        return out
