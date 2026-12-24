"""Settings and threshold loading. Rules per data-model.md (InspectionConfig, Thresholds)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_THRESHOLDS_PATH = BACKEND_DIR / "config" / "capacitor.thresholds.json"
DEFAULT_YOLO_WEIGHTS = BACKEND_DIR / "models" / "capacitor_detector.pt"

LOCATOR_MODES = ("ocr_only", "yolo")


class ConfigError(ValueError):
    """Invalid configuration; the affected pipeline reports itself as pending."""


@dataclass(frozen=True)
class CapacitorSettings:
    expected_mfd: Decimal = Decimal("2.25")
    locator_mode: str = "ocr_only"
    max_upload_bytes: int = 10 * 1024 * 1024
    max_pixels: int = 40_000_000
    min_short_side_px: int = 64
    allowed_formats: tuple[str, ...] = ("jpeg", "png", "webp")
    time_budget_s: float = 30.0
    max_long_edge: int = 1280
    max_full_edge: int = 3200
    ocr_det_model: str = "PP-OCRv6_small_det"
    ocr_rec_model: str = "PP-OCRv6_small_rec"
    ocr_cpu_threads: int = field(default_factory=lambda: min(8, os.cpu_count() or 4))
    thresholds_path: Path = DEFAULT_THRESHOLDS_PATH
    yolo_weights: Path = DEFAULT_YOLO_WEIGHTS

    def __post_init__(self) -> None:
        if self.expected_mfd <= 0:
            raise ConfigError("expected_mfd must be positive")
        if self.locator_mode not in LOCATOR_MODES:
            raise ConfigError(f"locator_mode must be one of {LOCATOR_MODES}")
        if self.max_upload_bytes <= 0 or self.max_pixels <= 0 or self.min_short_side_px <= 0:
            raise ConfigError("upload limits must be positive")
        if self.time_budget_s <= 0:
            raise ConfigError("time_budget_s must be positive")
        if not self.allowed_formats:
            raise ConfigError("allowed_formats must not be empty")

    @property
    def expected_label(self) -> str:
        return f"{format_decimal(self.expected_mfd)} MFD"


@dataclass(frozen=True)
class Calibration:
    date: str
    n_tuning: int
    n_heldout: int
    false_pass_heldout: int
    sample_set_sha: str
    versions: dict
    locator_mode: str


@dataclass(frozen=True)
class Thresholds:
    locator_min_confidence: float
    ocr_min_confidence: float
    near_miss_min_confidence: float
    calibrated: bool = False
    calibration: Calibration | None = None
    note: str = field(default="", compare=False)


def format_decimal(value: Decimal) -> str:
    """2.250 -> '2.25', 3 -> '3' (no exponent, no trailing zeros)."""
    text = format(value.normalize(), "f")
    return text


def load_settings(env: dict | None = None) -> CapacitorSettings:
    env = os.environ if env is None else env
    kwargs: dict = {}
    try:
        if "CAP_EXPECTED_MFD" in env:
            kwargs["expected_mfd"] = Decimal(env["CAP_EXPECTED_MFD"])
        if "CAP_LOCATOR_MODE" in env:
            kwargs["locator_mode"] = env["CAP_LOCATOR_MODE"]
        if "CAP_MAX_UPLOAD_BYTES" in env:
            kwargs["max_upload_bytes"] = int(env["CAP_MAX_UPLOAD_BYTES"])
        if "CAP_MAX_PIXELS" in env:
            kwargs["max_pixels"] = int(env["CAP_MAX_PIXELS"])
        if "CAP_MIN_SHORT_SIDE_PX" in env:
            kwargs["min_short_side_px"] = int(env["CAP_MIN_SHORT_SIDE_PX"])
        if "CAP_OCR_DET_MODEL" in env:
            kwargs["ocr_det_model"] = env["CAP_OCR_DET_MODEL"]
        if "CAP_OCR_REC_MODEL" in env:
            kwargs["ocr_rec_model"] = env["CAP_OCR_REC_MODEL"]
        if "CAP_TIME_BUDGET_S" in env:
            kwargs["time_budget_s"] = float(env["CAP_TIME_BUDGET_S"])
        if "CAP_THRESHOLDS_PATH" in env:
            kwargs["thresholds_path"] = Path(env["CAP_THRESHOLDS_PATH"])
        if "CAP_YOLO_WEIGHTS" in env:
            kwargs["yolo_weights"] = Path(env["CAP_YOLO_WEIGHTS"])
    except (InvalidOperation, ValueError) as exc:
        raise ConfigError(f"invalid environment value: {exc}") from exc
    return CapacitorSettings(**kwargs)


def _validate_thresholds(t: Thresholds) -> None:
    if not (0 < t.locator_min_confidence <= 1):
        raise ConfigError("locator_min_confidence must be in (0, 1]")
    if not (0 < t.ocr_min_confidence <= 1):
        raise ConfigError("ocr_min_confidence must be in (0, 1]")
    if not (t.ocr_min_confidence <= t.near_miss_min_confidence <= 1):
        raise ConfigError("near_miss_min_confidence must satisfy ocr_min_confidence <= near_miss <= 1")
    if t.calibrated:
        if t.calibration is None:
            raise ConfigError("calibrated=true requires calibration metadata")
        if t.calibration.false_pass_heldout != 0:
            raise ConfigError("calibrated=true requires false_pass_heldout == 0")


def load_thresholds(path: Path = DEFAULT_THRESHOLDS_PATH) -> Thresholds:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"thresholds file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"thresholds file is not valid JSON: {exc}") from exc
    try:
        cal_raw = raw.get("calibration")
        calibration = Calibration(**cal_raw) if cal_raw else None
        thresholds = Thresholds(
            locator_min_confidence=float(raw["locator_min_confidence"]),
            ocr_min_confidence=float(raw["ocr_min_confidence"]),
            near_miss_min_confidence=float(raw["near_miss_min_confidence"]),
            calibrated=bool(raw.get("calibrated", False)),
            calibration=calibration,
            note=str(raw.get("note", "")),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ConfigError(f"thresholds file is malformed: {exc}") from exc
    _validate_thresholds(thresholds)
    return thresholds
