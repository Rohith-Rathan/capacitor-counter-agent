"""CapacitorEngine: bytes-free, framework-free orchestration of locate -> read -> zoom-confirm -> decide.

Imports nothing from FastAPI, upload handling or output adapters (FR-014).

Reading strategy (research D6/D17):
  1. Pass 1 reads the (working-size) frame/ROI and looks for an MFD value. If none is found, the
     image is rotated 90/180/270 degrees and read again, only while time remains in the budget.
  2. Every value found is then re-read from a zoomed crop of the ORIGINAL-resolution pixels around
     the text. The zoomed read provides the final score; if it disagrees the result is conflicting,
     and if it finds nothing the reading is left unverified (-> UNCERTAIN, never PASS).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, replace

import numpy as np

from app.core.config import CapacitorSettings, Thresholds, format_decimal
from app.core.image_input import ValidatedImage
from app.core.schemas import Status
from app.inspections.capacitor import stages as viz
from app.inspections.capacitor.decision import decide
from app.inspections.capacitor.locator import Locator
from app.inspections.capacitor.models import (
    CapacitorCandidate,
    Decision,
    Evidence,
    MfdReading,
)
from app.inspections.capacitor.ocr import (
    OcrEngine,
    crop_box,
    enhance_contrast,
    resize_by,
    rotate_cw,
)
from app.inspections.capacitor.parser import parse_lines

ROTATIONS = (0, 90, 180, 270)
ZOOM_TARGET_TEXT_PX = 64.0  # recogniser works best on text roughly this tall
ZOOM_MAX_UPSCALE = 2.5
ZOOM_MAX_REGIONS = 3
ROI_MIN_SHORT_SIDE = 640  # detector crops are upscaled to at least this (yolo mode)


@dataclass(frozen=True)
class Outcome:
    evidence: Evidence
    decision: Decision
    stages: tuple[viz.Stage, ...] = ()  # steps 4-9, only when inspect(trace=True)


class CapacitorEngine:
    def __init__(self, locator: Locator, ocr: OcrEngine, settings: CapacitorSettings,
                 thresholds: Thresholds):
        self._locator = locator
        self._ocr = ocr
        self._settings = settings
        self._thresholds = thresholds

    # ------------------------------------------------------------------ public
    def inspect(self, image: ValidatedImage, trace: bool = False) -> Outcome:
        """trace=True also records one Stage (time, result, picture) per step for the Image Processing cards."""
        started = time.perf_counter()
        tr = viz.Trace() if trace else None
        candidates = self._locator.locate(image.rgb)
        if tr:
            tr.locate_ms = (time.perf_counter() - started) * 1000
        if self._locator.locator_required:
            candidates = [c for c in candidates
                          if c.score is None or c.score >= self._thresholds.locator_min_confidence]
        evidence = Evidence(
            candidates=candidates,
            readings=[],
            locator_required=self._locator.locator_required,
            capacitor_verified=self._locator.locator_required,
        )
        if tr:
            tr.candidates = list(candidates)
        for index, candidate in enumerate(candidates):
            self._read_candidate(image, candidate, index, started, evidence, tr if index == 0 else None)
        evidence.elapsed_ms = int((time.perf_counter() - started) * 1000)
        decided = time.perf_counter()
        decision = decide(evidence, self._settings.expected_mfd, self._thresholds)
        stages = self._stages(image, tr, evidence, decision, (time.perf_counter() - decided) * 1000) if tr else ()
        return Outcome(evidence=evidence, decision=decision, stages=stages)

    def _stages(self, image: ValidatedImage, tr: viz.Trace, evidence: Evidence, decision: Decision,
                decide_ms: float) -> tuple[viz.Stage, ...]:
        out: list[viz.Stage] = []
        ocr_only = not self._locator.locator_required
        if ocr_only:
            out.append(viz.Stage(4, round(tr.locate_ms, 1), "Whole image used",
                                 "No detector in this mode, so the result is marked 'capacitor not verified'.",
                                 viz.draw_candidates(image.rgb, tr.candidates)))
        else:
            scores = ", ".join(f"{c.score:.2f}" for c in tr.candidates if c.score is not None)
            out.append(viz.Stage(4, round(tr.locate_ms, 1),
                                 f"{len(tr.candidates)} capacitor{'' if len(tr.candidates) == 1 else 's'} located",
                                 f"Green boxes are what YOLO found (confidence {scores or 'n/a'})."
                                 if tr.candidates else "YOLO found no capacitor, so nothing can be read.",
                                 viz.draw_candidates(image.rgb, tr.candidates)))
        if tr.roi is None:
            skipped = "Nothing was located, so there is nothing to read."
            out += [viz.Stage(s, 0, "Skipped", skipped) for s in (5, 6, 7, 8)]
        else:
            h, w = tr.roi.shape[:2]
            out.append(viz.Stage(5, round(tr.prep_ms, 1), f"{w} × {h} px sent to OCR",
                                 "The whole image is used as is: no crop and no contrast boost." if ocr_only else
                                 "Cropped around the capacitor, upscaled and contrast-enhanced for reading.",
                                 viz.thumb(tr.roi)[0]))
            texts = " · ".join(f"'{viz.short(l.text)}'" for l in tr.lines[:8])
            out.append(viz.Stage(6, round(tr.ocr_ms, 1),
                                 f"{len(tr.lines)} text lines, {tr.passes} pass{'' if tr.passes == 1 else 'es'}, "
                                 f"rotated {tr.rotation}°",
                                 f"OCR ran on the {getattr(self._ocr, 'device', 'CPU')}. Green boxes are the text it found."
                                 + (f" Read: {texts}." if texts else
                                                                          " It found no text at all."),
                                 viz.draw_lines(tr.ocr_image, tr.lines) if tr.ocr_image is not None else None))
            if tr.parsed:
                vals = ", ".join(sorted({f"{format_decimal(r.value)} MFD" for r in tr.parsed}))
                what = "; ".join(f"'{viz.short(r.raw_text)}' → {format_decimal(r.value)} MFD "
                                 f"({r.kind.value.lower()}, OCR score {r.score:.2f})" for r in tr.parsed)
                out.append(viz.Stage(7, round(tr.parse_ms, 1), f"MFD found: {vals}",
                                     f"Amber boxes mark the text used: {what}. Voltage, dates and reference numbers "
                                     "are ignored.", viz.draw_readings(tr.ocr_image, tr.lines, tr.parsed)))
                verified = [r for r in evidence.readings if r.verified]
                out.append(viz.Stage(8, round(tr.zoom_ms, 1),
                                     "Confirmed" if verified else "Not confirmed",
                                     ("The closer second read agrees with the first: "
                                      + ", ".join(sorted({f"{format_decimal(r.value)} MFD" for r in verified})) + "."
                                      if verified else "The closer second read did not confirm the value, so it is "
                                                       "not trusted."),
                                     viz.thumb(tr.zoom_crop)[0] if tr.zoom_crop is not None else None))
            else:
                out.append(viz.Stage(7, round(tr.parse_ms, 1), "No MFD value found",
                                     "None of the text was a number attached to MFD or UF, so there is nothing to compare."
                                     + (" Time ran out before every rotation was tried." if evidence.time_budget_hit else ""),
                                     viz.draw_lines(tr.ocr_image, tr.lines) if tr.ocr_image is not None else None))
                out.append(viz.Stage(8, 0, "Skipped", "No value was found, so there is nothing to confirm."))
        label = {Status.PASS: "PASS", Status.FAIL: "FAIL", Status.UNCERTAIN: "REVIEW"}[decision.status]
        shown = f" · {format_decimal(decision.detected_value)} MFD" if decision.detected_value is not None else ""
        out.append(viz.Stage(9, round(decide_ms, 1), f"{label}{shown}", decision.reason))
        return tuple(out)

    # ----------------------------------------------------------------- internals
    def _roi(self, image: ValidatedImage, candidate: CapacitorCandidate):
        """(working ROI, full-resolution ROI, working/full scale) for one candidate."""
        h, w = image.rgb.shape[:2]
        if candidate.box == (0, 0, w, h):
            return image.rgb, image.full, image.scale

        x1, y1, x2, y2 = candidate.box
        pad_x, pad_y = int(0.05 * (x2 - x1)), int(0.05 * (y2 - y1))
        work_box = (max(0, x1 - pad_x), max(0, y1 - pad_y), min(w, x2 + pad_x), min(h, y2 + pad_y))
        work = crop_box(image.rgb, work_box)
        full = crop_box(image.full, tuple(v / image.scale for v in work_box))
        short = min(work.shape[:2])
        if short < ROI_MIN_SHORT_SIDE:
            factor = min(3.0, ROI_MIN_SHORT_SIDE / max(1, short))
            work, full = resize_by(work, factor), resize_by(full, factor)
            scale = work.shape[1] / max(1, full.shape[1])
        else:
            scale = work.shape[1] / max(1, full.shape[1])
        return enhance_contrast(work), enhance_contrast(full), scale

    def _read_candidate(self, image: ValidatedImage, candidate: CapacitorCandidate, index: int,
                        started: float, evidence: Evidence, tr: viz.Trace | None = None) -> None:
        prep = time.perf_counter()
        work, full, roi_scale = self._roi(image, candidate)
        if tr:
            tr.prep_ms, tr.roi = (time.perf_counter() - prep) * 1000, work
        pass_seconds: list[float] = []

        for rotation in ROTATIONS:
            if rotation:
                elapsed = time.perf_counter() - started
                if elapsed + max(pass_seconds) > self._settings.time_budget_s:
                    evidence.time_budget_hit = True
                    return
            t0 = time.perf_counter()
            rotated = rotate_cw(work, rotation)
            lines = self._ocr.read(rotated)
            pass_seconds.append(time.perf_counter() - t0)
            evidence.ocr_passes += 1
            if tr:
                tr.ocr_ms += pass_seconds[-1] * 1000
                tr.passes, tr.rotation, tr.ocr_image, tr.lines = evidence.ocr_passes, rotation, rotated, lines
            parse = time.perf_counter()
            readings = parse_lines([replace(line, rotation=rotation) for line in lines], index)
            if tr:
                tr.parse_ms += (time.perf_counter() - parse) * 1000
            if readings:
                zoom = time.perf_counter()
                if tr:
                    tr.parsed = readings
                evidence.readings.extend(
                    self._zoom_confirm(rotate_cw(full, rotation), roi_scale, readings, evidence, started, tr)
                )
                if tr:
                    tr.zoom_ms = (time.perf_counter() - zoom) * 1000
                return

    def _zoom_confirm(self, full: np.ndarray, roi_scale: float, readings: list[MfdReading],
                      evidence: Evidence, started: float, tr: viz.Trace | None = None) -> list[MfdReading]:
        zoom_cache: dict[tuple, list[MfdReading]] = {}
        out: list[MfdReading] = []
        regions_read = 0
        for reading in sorted(readings, key=lambda r: -r.score):
            key = tuple(round(v) for v in reading.bbox) if reading.bbox else None
            if key is None or (key not in zoom_cache and regions_read >= ZOOM_MAX_REGIONS):
                out.append(replace(reading, verified=False))
                continue
            if key not in zoom_cache:
                targets = {r.value for r in readings if r.bbox is not None
                           and tuple(round(v) for v in r.bbox) == key}
                zoom_cache[key] = self._zoom_read(full, roi_scale, reading, targets, started, evidence, tr)
                regions_read += 1
            confirmed = zoom_cache[key]
            same = [c for c in confirmed if c.value == reading.value and c.kind == reading.kind]
            other = [c for c in confirmed if c not in same]
            if same:
                best = max(same, key=lambda c: c.score)
                out.append(replace(best, bbox=reading.bbox, rotation=reading.rotation,
                                   candidate_index=reading.candidate_index, verified=True))
            else:
                out.append(replace(reading, verified=False))
                out.extend(replace(c, verified=True, rotation=reading.rotation,
                                   candidate_index=reading.candidate_index) for c in other)
        return out

    def _zoom_read(self, full: np.ndarray, roi_scale: float, reading: MfdReading,
                   targets: set, started: float, evidence: Evidence, tr: viz.Trace | None = None) -> list[MfdReading]:
        x0, y0, x1, y1 = (v / roi_scale for v in reading.bbox)
        text_px = max(1.0, min(x1 - x0, y1 - y0))
        pad_x, pad_y = 1.0 * text_px, 0.8 * text_px
        crop = crop_box(full, (x0 - pad_x, y0 - pad_y, x1 + pad_x, y1 + pad_y))
        if crop.size == 0:
            return []
        crop = resize_by(crop, max(1.0, min(ZOOM_MAX_UPSCALE, ZOOM_TARGET_TEXT_PX / text_px)))

        # Text may be vertical or upside-down inside the crop: try the likely orientations first and
        # stop at the first one that CONFIRMS a first-pass value. If none confirms, report what the
        # most likely orientation read, so a genuine disagreement surfaces as a conflict.
        vertical = (y1 - y0) > (x1 - x0)
        orientations = (90, 270, 0, 180) if vertical else (0, 180, 90, 270)
        first_unconfirmed: list[MfdReading] = []
        show = tr is not None and tr.zoom_crop is None  # the picture is the first region's last orientation tried
        for i, rotation in enumerate(orientations):
            if i and time.perf_counter() - started > self._settings.time_budget_s:
                break
            if show:
                tr.zoom_crop = rotate_cw(crop, rotation)
            lines = self._ocr.read(rotate_cw(crop, rotation))
            evidence.ocr_passes += 1
            parsed = [replace(r, bbox=None) for r in parse_lines(
                [replace(line, rotation=reading.rotation) for line in lines], reading.candidate_index)]
            if any(r.value in targets for r in parsed):
                return parsed
            if parsed and not first_unconfirmed:
                first_unconfirmed = parsed
        return first_unconfirmed
