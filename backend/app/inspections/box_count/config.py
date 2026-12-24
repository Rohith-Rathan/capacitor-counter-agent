"""Box-count settings and threshold loading. Rules per data-model.md (BoxCountConfig, BoxThresholds).

Violations raise the shared ConfigError; the caller reports only this pipeline as pending.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from app.core.config import BACKEND_DIR, ConfigError

DEFAULT_BOX_THRESHOLDS_PATH = BACKEND_DIR / "config" / "box_count.thresholds.json"
DEFAULT_BOX_WEIGHTS = BACKEND_DIR / "models" / "box_segmenter_v2.pt"

MAX_EXPECTED_QUANTITY = 1000  # sanity bound, not a business rule
MAX_IMGSZ = 4096


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class BoxCountSettings:
    expected_quantity: int = 50
    imgsz: int = 1280
    max_upload_bytes: int = 10 * 1024 * 1024
    max_pixels: int = 40_000_000
    min_short_side_px: int = 64
    allowed_formats: tuple[str, ...] = ("jpeg", "png", "webp")
    thresholds_path: Path = DEFAULT_BOX_THRESHOLDS_PATH
    weights_path: Path = DEFAULT_BOX_WEIGHTS  # read only by the YOLO detector / cross-check
    detector: str = "yolo"  # YOLO finds the capacitors and OpenCV's grid judges them; BOX_DETECTOR=opencv turns YOLO off
    yolo_crosscheck: bool = True  # on when the weights load; BOX_YOLO_CROSSCHECK=0 turns it off

    def __post_init__(self) -> None:
        if not _is_int(self.expected_quantity) or not 1 <= self.expected_quantity <= MAX_EXPECTED_QUANTITY:
            raise ConfigError(f"expected_quantity must be an integer from 1 to {MAX_EXPECTED_QUANTITY}")
        if not _is_int(self.imgsz) or not 1 <= self.imgsz <= MAX_IMGSZ:
            raise ConfigError(f"imgsz must be an integer from 1 to {MAX_IMGSZ}")
        if min(self.max_upload_bytes, self.max_pixels, self.min_short_side_px) <= 0:
            raise ConfigError("upload limits must be positive")
        if self.detector not in ("opencv", "yolo"):
            raise ConfigError("detector must be 'opencv' or 'yolo'")
        if not self.allowed_formats:
            raise ConfigError("allowed_formats must not be empty")

    @property
    def expected_label(self) -> str:
        return f"{self.expected_quantity} capacitor{'' if self.expected_quantity == 1 else 's'}"


_ENV_INTS = {
    "BOX_EXPECTED_QUANTITY": "expected_quantity",
    "BOX_IMGSZ": "imgsz",
    "BOX_MAX_UPLOAD_BYTES": "max_upload_bytes",
    "BOX_MAX_PIXELS": "max_pixels",
    "BOX_MIN_SHORT_SIDE_PX": "min_short_side_px",
}


def load_box_settings(env: dict | None = None) -> BoxCountSettings:
    env = os.environ if env is None else env
    kwargs: dict = {}
    try:
        for name, field_name in _ENV_INTS.items():
            if name in env:
                kwargs[field_name] = int(env[name])
    except ValueError as exc:
        raise ConfigError(f"invalid environment value: {exc}") from exc
    if "BOX_THRESHOLDS_PATH" in env:
        kwargs["thresholds_path"] = Path(env["BOX_THRESHOLDS_PATH"])
    if "BOX_DETECTOR" in env:
        kwargs["detector"] = env["BOX_DETECTOR"].strip().lower()
    if "BOX_YOLO_CROSSCHECK" in env:
        kwargs["yolo_crosscheck"] = env["BOX_YOLO_CROSSCHECK"].strip().lower() not in ("0", "false", "no", "off")
    if "BOX_SEGMENTER_WEIGHTS" in env:
        kwargs["weights_path"] = Path(env["BOX_SEGMENTER_WEIGHTS"])
    return BoxCountSettings(**kwargs)


# ---------------------------------------------------------------------------------- thresholds
@dataclass(frozen=True)
class DetectionLimits:
    box_min_score: float
    instance_accept_min_score: float
    instance_ambiguous_floor: float
    dedupe_mask_iou: float


@dataclass(frozen=True)
class WireFilterLimits:
    body_min_area_frac: float
    wire_max_aspect_ratio: float
    wire_min_solidity: float


@dataclass(frozen=True)
class ReliabilityLimits:
    overlap_max_ratio: float
    area_low_factor: float
    area_high_factor: float
    min_n_for_size_stats: int
    edge_margin_px: int
    min_body_px: float


@dataclass(frozen=True)
class QualityLimits:
    min_blur_score: float
    max_saturated_fraction: float


@dataclass(frozen=True)
class CellLimits:
    """Per-cell rules of the 5 x 10 grid plan. mm limits derive from the physical box (142 x 284 mm)."""

    cell_mm: float = 28.4
    diameter_mm: float = 28.0
    diameter_tol: float = 0.10   # 25.2 - 30.8 mm
    shift_frac: float = 0.30     # of the expected diameter: 8.4 mm
    occupancy_min: float = 0.50  # of the expected circle area (radius >= 9.9 mm); also the least fill of a found circle
    min_pitch_px: int = 40       # grid spacing check only (one pixel > 0.7 mm is too coarse); not a capacitor size limit
    # REVIEW bands: a measurement this close to a limit, on the passing side, is not trusted (about +-1 px = 0.6 mm).
    # PROVISIONAL: set from repeated measurements on the production camera.
    shift_review_margin_mm: float = 1.9     # shift in (max - margin, max] -> REVIEW
    diameter_review_margin_mm: float = 1.0  # diameter within this of either limit (inside it) -> REVIEW
    overlap_review_ratio: float = 0.90      # centre distance / sum of radii below this: neighbours overlap -> REVIEW

    @property
    def diameter_range_mm(self) -> tuple[float, float]:
        return self.diameter_mm * (1 - self.diameter_tol), self.diameter_mm * (1 + self.diameter_tol)

    @property
    def max_shift_mm(self) -> float:
        return self.shift_frac * self.diameter_mm

    @property
    def min_radius_mm(self) -> float:
        return self.diameter_mm / 2 * self.occupancy_min ** 0.5


_CELL_RULES = {
    "cell_mm": dict(gt=0), "diameter_mm": dict(gt=0), "diameter_tol": dict(gt=0, lt=1), "shift_frac": dict(gt=0, lt=1),
    "occupancy_min": dict(gt=0, le=1), "min_pitch_px": dict(ge=1, integer=True),
    "shift_review_margin_mm": dict(ge=0), "diameter_review_margin_mm": dict(ge=0), "overlap_review_ratio": dict(gt=0, le=1),
}


@dataclass(frozen=True)
class LiveLimits:
    """Live conveyor video: finding, rectifying and tracking the box. Camera/processing settings, no tolerances."""

    locate_width_px: int = 480        # frames are shrunk to this width to find the box; measuring uses the full frame
    min_box_area_frac: float = 0.02   # a top-pixel blob smaller than this share of the frame is not a box
    aspect_min: float = 1.6           # long / short side of the capacitor-top rectangle (nominal 2.0)
    aspect_max: float = 2.5
    canonical_pitch_px: int = 49      # cell pitch of the rectified view (the scale the cell measurement was tuned at)
    inspect_every_n: int = 2          # measure every n-th frame of a box; every frame is still located and tracked
    confirm_hits: int = 2             # detections before a track may be inspected
    max_misses: int = 5               # frames a track survives without a detection before it ends
    gate_frac: float = 0.75           # a detection joins a track if within this share of the box length of its prediction


@dataclass(frozen=True)
class TemporalLimits:
    """How the per-frame cell results of one tracked box combine into its verdict."""

    min_frames: int = 3         # evidence frames needed before PASS can be issued
    max_frames: int = 8         # the verdict is issued once this many evidence frames exist (latency bound)
    fail_min_frames: int = 2    # a cell fails only if a hard failure (missing/misaligned/size) is seen in this many frames...
    fail_frac: float = 0.5      # ...and in at least this share of the evidence frames
    ok_frac: float = 0.75       # a cell is OK only if OK in this share of frames and never hard-failed


_LIVE_RULES = {
    "locate_width_px": dict(ge=64, integer=True), "min_box_area_frac": dict(gt=0, lt=1), "aspect_min": dict(gt=1),
    "aspect_max": dict(gt=1), "canonical_pitch_px": dict(ge=20, integer=True), "inspect_every_n": dict(ge=1, integer=True),
    "confirm_hits": dict(ge=1, integer=True), "max_misses": dict(ge=0, integer=True), "gate_frac": dict(gt=0, le=2),
}
_TEMPORAL_RULES = {
    "min_frames": dict(ge=1, integer=True), "max_frames": dict(ge=1, integer=True),
    "fail_min_frames": dict(ge=1, integer=True), "fail_frac": dict(gt=0, le=1), "ok_frac": dict(gt=0, le=1),
}


@dataclass(frozen=True)
class BoxCalibration:
    date: str
    n_tuning: int
    n_heldout: int
    false_pass_heldout: int
    split_hash: str
    expected_quantity: int
    setup_description: str
    versions: dict


@dataclass(frozen=True)
class BoxThresholds:
    detection: DetectionLimits
    wire_filter: WireFilterLimits
    reliability: ReliabilityLimits
    quality: QualityLimits
    cell: CellLimits = CellLimits()
    live: LiveLimits = LiveLimits()
    temporal: TemporalLimits = TemporalLimits()
    calibrated: bool = False
    calibration: BoxCalibration | None = None
    note: str = ""


def reported_calibrated(thresholds: BoxThresholds, expected_quantity: int) -> bool:
    """thresholds_calibrated as shown to the UI: calibrated AND for this expected quantity."""
    return (thresholds.calibrated and thresholds.calibration is not None
            and thresholds.calibration.expected_quantity == expected_quantity)


def _group(raw: dict, name: str) -> dict:
    group = raw.get(name)
    if not isinstance(group, dict):
        raise ConfigError(f"thresholds group '{name}' is missing or not an object")
    return group


def _num(group: dict, group_name: str, key: str, *, gt=None, ge=None, lt=None, le=None,
         integer: bool = False):
    if key not in group:
        raise ConfigError(f"thresholds key '{group_name}.{key}' is missing")
    value = group[key]
    ok_type = _is_int(value) if integer else (isinstance(value, (int, float)) and not isinstance(value, bool))
    if not ok_type:
        raise ConfigError(f"'{group_name}.{key}' must be {'an integer' if integer else 'a number'}")
    if ((gt is not None and not value > gt) or (ge is not None and not value >= ge)
            or (lt is not None and not value < lt) or (le is not None and not value <= le)):
        raise ConfigError(f"'{group_name}.{key}' is out of range (value {value})")
    return value if integer else float(value)


def _optional_group(raw: dict, name: str, rules: dict, cls):
    """An optional thresholds group: absent keys keep the dataclass defaults; unknown keys and bad values are errors."""
    g = raw.get(name, {})
    if not isinstance(g, dict):
        raise ConfigError(f"thresholds group '{name}' must be an object")
    if unknown := set(g) - set(rules):
        raise ConfigError(f"unknown '{name}' keys: {sorted(unknown)}")
    return cls(**{k: _num(g, name, k, **rules[k]) for k in g})


def _parse_calibration(raw) -> BoxCalibration | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError("'calibration' must be an object or null")
    try:
        calibration = BoxCalibration(**raw)
    except TypeError as exc:
        raise ConfigError(f"'calibration' metadata is incomplete or has unknown fields: {exc}") from exc
    if not _is_int(calibration.expected_quantity) or calibration.expected_quantity <= 0:
        raise ConfigError("'calibration.expected_quantity' must be a positive integer")
    return calibration


def load_box_thresholds(path: Path = DEFAULT_BOX_THRESHOLDS_PATH) -> BoxThresholds:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"thresholds file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"thresholds file is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("thresholds file must contain a JSON object")

    d = _group(raw, "detection")
    accept = _num(d, "detection", "instance_accept_min_score", gt=0, le=1)
    detection = DetectionLimits(
        box_min_score=_num(d, "detection", "box_min_score", gt=0, le=1),
        instance_accept_min_score=accept,
        instance_ambiguous_floor=_num(d, "detection", "instance_ambiguous_floor", gt=0, lt=accept),
        dedupe_mask_iou=_num(d, "detection", "dedupe_mask_iou", gt=0, le=1),
    )
    w = _group(raw, "wire_filter")
    wire_filter = WireFilterLimits(
        body_min_area_frac=_num(w, "wire_filter", "body_min_area_frac", gt=0, le=1),
        wire_max_aspect_ratio=_num(w, "wire_filter", "wire_max_aspect_ratio", gt=0),
        wire_min_solidity=_num(w, "wire_filter", "wire_min_solidity", gt=0, le=1),
    )
    r = _group(raw, "reliability")
    reliability = ReliabilityLimits(
        overlap_max_ratio=_num(r, "reliability", "overlap_max_ratio", gt=0, le=1),
        area_low_factor=_num(r, "reliability", "area_low_factor", gt=0, lt=1),
        area_high_factor=_num(r, "reliability", "area_high_factor", gt=1),
        min_n_for_size_stats=_num(r, "reliability", "min_n_for_size_stats", ge=2, integer=True),
        edge_margin_px=_num(r, "reliability", "edge_margin_px", ge=0, integer=True),
        min_body_px=_num(r, "reliability", "min_body_px", ge=0),
    )
    q = _group(raw, "quality")
    quality = QualityLimits(
        min_blur_score=_num(q, "quality", "min_blur_score", ge=0),
        max_saturated_fraction=_num(q, "quality", "max_saturated_fraction", ge=0, le=1),
    )

    cell = _optional_group(raw, "cell", _CELL_RULES, CellLimits)
    if cell.shift_review_margin_mm >= cell.max_shift_mm:
        raise ConfigError("'cell.shift_review_margin_mm' must be smaller than the allowed shift")
    if cell.diameter_review_margin_mm >= cell.diameter_mm * cell.diameter_tol:
        raise ConfigError("'cell.diameter_review_margin_mm' must be smaller than the diameter tolerance")

    live = _optional_group(raw, "live", _LIVE_RULES, LiveLimits)
    if live.aspect_min >= live.aspect_max:
        raise ConfigError("'live.aspect_min' must be smaller than 'live.aspect_max'")
    temporal = _optional_group(raw, "temporal", _TEMPORAL_RULES, TemporalLimits)
    if temporal.min_frames > temporal.max_frames or temporal.fail_min_frames > temporal.max_frames:
        raise ConfigError("'temporal.min_frames' and 'temporal.fail_min_frames' must not exceed 'temporal.max_frames'")

    calibrated = raw.get("calibrated", False)
    if not isinstance(calibrated, bool):
        raise ConfigError("'calibrated' must be true or false")
    calibration = _parse_calibration(raw.get("calibration"))
    if calibrated:
        if calibration is None:
            raise ConfigError("calibrated=true requires calibration metadata")
        if calibration.false_pass_heldout != 0:
            raise ConfigError("calibrated=true requires false_pass_heldout == 0")

    return BoxThresholds(detection=detection, wire_filter=wire_filter, reliability=reliability,
                         quality=quality, cell=cell, live=live, temporal=temporal, calibrated=calibrated, calibration=calibration,
                         note=str(raw.get("note", "")))
