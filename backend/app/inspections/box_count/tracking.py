"""Lightweight box tracker for the conveyor: nearest-prediction association with constant velocity (pure).

A box is a large, rigid object that moves smoothly on a belt, so no appearance model or ML is needed: each track
predicts where its box centre will be at the frame's timestamp, and a detection joins the nearest track whose
prediction is within `gate_frac` of a box length. A detection that joins no track starts a new one, so two boxes are
never merged; a track that stops being detected coasts on its prediction for `max_misses` frames and then ends.
Tracks carry the evidence collected for their own box only.

shortcut: greedy nearest matching, fine while boxes are spaced further apart than one gate; use the Hungarian
algorithm if boxes ever ride nose to tail.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.inspections.box_count.config import LiveLimits
from app.inspections.box_count.locate import BoxFind, Vec
from app.inspections.box_count.models import Cell


@dataclass
class Track:
    id: int
    find: BoxFind
    t: float
    velocity: Vec = (0.0, 0.0)   # frame pixels per second
    hits: int = 1
    misses: int = 0
    frames_seen: int = 0
    evidence: list[list[Cell]] = field(default_factory=list)
    done: bool = False           # verdict already issued; kept only so the same box is not tracked again

    def predict(self, t: float) -> Vec:
        dt = t - self.t
        return self.find.centre[0] + self.velocity[0] * dt, self.find.centre[1] + self.velocity[1] * dt


class BoxTracker:
    def __init__(self, live: LiveLimits):
        self._live = live
        self._next_id = 1
        self.tracks: list[Track] = []

    def update(self, finds: list[BoxFind], t: float) -> tuple[list[Track], list[Track]]:
        """(tracks matched or started this frame, tracks that ended this frame)."""
        pairs = sorted(((math.dist(tr.predict(t), f.centre), i, j) for i, tr in enumerate(self.tracks)
                        for j, f in enumerate(finds)), key=lambda p: p[0])
        used_t: set[int] = set()
        used_f: set[int] = set()
        seen: list[Track] = []
        for d, i, j in pairs:
            tr, f = self.tracks[i], finds[j]
            if i in used_t or j in used_f or d > self._live.gate_frac * max(tr.find.long_px, f.long_px):
                continue
            used_t.add(i)
            used_f.add(j)
            dt = t - tr.t
            if f.complete and tr.find.complete and dt > 0:  # a clipped box's centre is biased: not used for speed
                v = ((f.centre[0] - tr.find.centre[0]) / dt, (f.centre[1] - tr.find.centre[1]) / dt)
                tr.velocity = v if tr.hits < 2 else tuple(0.5 * a + 0.5 * b for a, b in zip(tr.velocity, v))
            tr.find, tr.t, tr.hits, tr.misses = f, t, tr.hits + 1, 0
            seen.append(tr)
        for j, f in enumerate(finds):
            if j not in used_f:
                tr = Track(self._next_id, f, t)
                self._next_id += 1
                self.tracks.append(tr)
                seen.append(tr)
        for i, tr in enumerate(self.tracks):
            if i not in used_t and tr not in seen:
                tr.misses += 1
        ended = [tr for tr in self.tracks if tr.misses > self._live.max_misses]
        self.tracks = [tr for tr in self.tracks if tr.misses <= self._live.max_misses]
        return seen, ended
