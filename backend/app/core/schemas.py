"""API schemas. Generic base (reusable by other inspections) + capacitor models.

Invariants (data-model.md): motor_command == PROCEED iff status == PASS; errors never carry a command.
"""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Status(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNCERTAIN = "UNCERTAIN"


class MotorCommand(str, Enum):
    PROCEED = "PROCEED"
    STOP = "STOP"


class ErrorCode(str, Enum):
    INVALID_IMAGE = "INVALID_IMAGE"
    UNSUPPORTED_TYPE = "UNSUPPORTED_TYPE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    INVALID_REQUEST = "INVALID_REQUEST"
    PIPELINE_PENDING = "PIPELINE_PENDING"
    INFERENCE_FAILED = "INFERENCE_FAILED"


ERROR_HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.INVALID_IMAGE: 400,
    ErrorCode.FILE_TOO_LARGE: 413,
    ErrorCode.UNSUPPORTED_TYPE: 415,
    ErrorCode.INVALID_REQUEST: 422,
    ErrorCode.INFERENCE_FAILED: 500,
    ErrorCode.PIPELINE_PENDING: 503,
}


class InspectionError(BaseModel):
    """Error envelope. Deliberately has no motor_command field."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ERROR"] = "ERROR"
    inspection_type: str
    error_code: ErrorCode
    message: str
    control_mode: Literal["SIMULATED"] = "SIMULATED"


class BaseInspectionResult(BaseModel):
    """PRD section 6 contract, independent of the inspection type."""

    inspection_id: str
    inspection_type: str
    status: Status
    expected_value: str
    detected_value: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    reason: str
    motor_command: MotorCommand
    control_mode: Literal["SIMULATED"] = "SIMULATED"

    @model_validator(mode="after")
    def _check_invariants(self):
        if (self.motor_command == MotorCommand.PROCEED) != (self.status == Status.PASS):
            raise ValueError("motor_command must be PROCEED if and only if status is PASS")
        if self.status in (Status.PASS, Status.FAIL) and self.detected_value is None:
            raise ValueError("PASS and FAIL require a detected_value")
        return self


class ReasonCode(str, Enum):
    MATCH = "MATCH"
    MISMATCH = "MISMATCH"
    NO_CAPACITOR = "NO_CAPACITOR"
    SPEC_NOT_FOUND = "SPEC_NOT_FOUND"
    CONFLICTING_READINGS = "CONFLICTING_READINGS"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    AMBIGUOUS_READING = "AMBIGUOUS_READING"
    TIME_BUDGET_EXCEEDED = "TIME_BUDGET_EXCEEDED"


STATUS_FOR_REASON: dict[ReasonCode, Status] = {
    ReasonCode.MATCH: Status.PASS,
    ReasonCode.MISMATCH: Status.FAIL,
    ReasonCode.NO_CAPACITOR: Status.UNCERTAIN,
    ReasonCode.SPEC_NOT_FOUND: Status.UNCERTAIN,
    ReasonCode.CONFLICTING_READINGS: Status.UNCERTAIN,
    ReasonCode.LOW_CONFIDENCE: Status.UNCERTAIN,
    ReasonCode.AMBIGUOUS_READING: Status.UNCERTAIN,
    ReasonCode.TIME_BUDGET_EXCEEDED: Status.UNCERTAIN,
}


class ConfidenceDetail(BaseModel):
    locator: float | None = None
    ocr: float | None = None


class StageCard(BaseModel):
    """One Image Processing card: a pipeline step, how long it took, what it produced and a picture of it."""

    step: int = Field(ge=1)
    title: str
    detail: str
    time_ms: float = Field(ge=0)
    headline: str
    observation: str
    image: str | None = None  # data: URL of a small JPEG, None when the step has nothing to draw


class CapacitorInspectionResult(BaseInspectionResult):
    inspection_type: Literal["capacitor"] = "capacitor"
    reason_code: ReasonCode
    confidence_detail: ConfidenceDetail | None = None
    capacitor_verified: bool
    thresholds_calibrated: bool
    processing_ms: int = Field(ge=0)
    stages: list[StageCard] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_reason(self):
        if STATUS_FOR_REASON[self.reason_code] != self.status:
            raise ValueError("reason_code is inconsistent with status")
        return self


class CapacitorConfigView(BaseModel):
    expected_value: str
    locator_mode: Literal["yolo", "ocr_only"]
    pipeline_ready: bool
    pending: list[str]
    thresholds_calibrated: bool
    max_upload_bytes: int
    allowed_formats: list[str]


# ---------------------------------------------------------------------------------------------
# Spec 002 (packing box quantity). Add-only: nothing above this line is changed.
# Rules per specs/002-box-quantity-detection/data-model.md (InspectionResult, Invariants 2-4, 7).
# ---------------------------------------------------------------------------------------------

class BoxReasonCode(str, Enum):
    CELLS_OK = "CELLS_OK"  # every cell OK
    CELL_MISSING = "CELL_MISSING"  # a FAIL is reported by its most severe cell class: missing > misaligned > size
    CELL_MISALIGNED = "CELL_MISALIGNED"
    CELL_SIZE_ANOMALY = "CELL_SIZE_ANOMALY"
    COUNT_EXCESS = "COUNT_EXCESS"  # v2: more white-capped capacitors than expected
    CELL_REVIEW = "CELL_REVIEW"  # no cell clearly fails, but some are near a limit or overlap a neighbour: UNCERTAIN
    DETECTOR_DISAGREE = "DETECTOR_DISAGREE"  # OpenCV and YOLO disagree on whether the count is right: UNCERTAIN
    # reliability flags, declared in decision order: the first raised one becomes reason_code
    IMAGE_QUALITY = "IMAGE_QUALITY"
    LOW_RESOLUTION = "LOW_RESOLUTION"
    BOX_NOT_FOUND = "BOX_NOT_FOUND"
    BOX_NOT_FULLY_VISIBLE = "BOX_NOT_FULLY_VISIBLE"
    BODY_CUT_OFF = "BODY_CUT_OFF"
    AMBIGUOUS_DETECTIONS = "AMBIGUOUS_DETECTIONS"
    OVERLAP_OCCLUSION = "OVERLAP_OCCLUSION"
    INCONSISTENT_BODY_SIZE = "INCONSISTENT_BODY_SIZE"


BOX_FLAG_ORDER: tuple[BoxReasonCode, ...] = (
    BoxReasonCode.IMAGE_QUALITY,
    BoxReasonCode.LOW_RESOLUTION,
    BoxReasonCode.BOX_NOT_FOUND,
    BoxReasonCode.BOX_NOT_FULLY_VISIBLE,
    BoxReasonCode.BODY_CUT_OFF,
    BoxReasonCode.AMBIGUOUS_DETECTIONS,
    BoxReasonCode.OVERLAP_OCCLUSION,
    BoxReasonCode.INCONSISTENT_BODY_SIZE,
)

STATUS_FOR_BOX_REASON: dict[BoxReasonCode, Status] = {
    BoxReasonCode.CELLS_OK: Status.PASS,
    BoxReasonCode.CELL_MISSING: Status.FAIL,
    BoxReasonCode.CELL_MISALIGNED: Status.FAIL,
    BoxReasonCode.CELL_SIZE_ANOMALY: Status.FAIL,
    BoxReasonCode.COUNT_EXCESS: Status.FAIL,
    BoxReasonCode.CELL_REVIEW: Status.UNCERTAIN,
    BoxReasonCode.DETECTOR_DISAGREE: Status.UNCERTAIN,
    **{flag: Status.UNCERTAIN for flag in BOX_FLAG_ORDER},
}


class BoxCell(BaseModel):
    """One grid cell. row/col are 1-based; box is normalised 0-1 relative to the EXIF-oriented image
    (the found circle, or the nominal cell when nothing was found)."""

    row: int = Field(ge=1)
    col: int = Field(ge=1)
    status: Literal["OK", "MISSING", "MISALIGNED", "SIZE_ANOMALY", "REVIEW"]
    diameter_mm: float | None = None
    shift_mm: float | None = None
    box: tuple[float, float, float, float]

    @model_validator(mode="after")
    def _check(self):
        if any(not 0 <= v <= 1 for v in self.box):
            raise ValueError("box coordinates must be normalised to 0..1")
        return self


class DetectorVerdict(BaseModel):
    """What one detector concluded on its own, so the UI can show who said PASS / FAIL / REVIEW and why."""

    detector: Literal["opencv", "yolo"]
    status: Status
    count: int | None = Field(default=None, ge=0)
    reason: str


class BoxCountInspectionResult(BaseInspectionResult):
    inspection_type: Literal["box_count"] = "box_count"
    expected_count: int = Field(ge=1)
    detected_count: int | None = Field(default=None, ge=0)
    reason_code: BoxReasonCode
    reliable: bool
    reliability_flags: list[BoxReasonCode] = Field(default_factory=list)
    cells: list[BoxCell] = Field(default_factory=list)
    cell_counts: dict[str, int] = Field(default_factory=dict)
    detector_verdicts: list[DetectorVerdict] = Field(default_factory=list)
    stages: list[StageCard] = Field(default_factory=list)
    thresholds_calibrated: bool
    processing_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def _check_box_invariants(self):
        flags = self.reliability_flags
        if any(f not in BOX_FLAG_ORDER for f in flags):
            raise ValueError("reliability_flags may only contain reliability flags")
        if self.reliable != (not flags):
            raise ValueError("reliable must be false if and only if a flag is raised")
        if STATUS_FOR_BOX_REASON[self.reason_code] != self.status:
            raise ValueError("reason_code is inconsistent with status")
        if flags:
            if self.status != Status.UNCERTAIN:
                raise ValueError("any raised flag requires status UNCERTAIN")
            if self.reason_code != next(f for f in BOX_FLAG_ORDER if f in flags):
                raise ValueError("reason_code must be the first raised flag in decision order")
        if self.status in (Status.PASS, Status.FAIL):
            if self.detected_count is None:
                raise ValueError("PASS and FAIL require a detected_count")
            if (self.cell_counts.get("OK", 0) == self.expected_count) != (self.status == Status.PASS):
                raise ValueError("PASS if and only if every expected cell is OK")
        return self


class BoxCountConfigView(BaseModel):
    expected_value: str
    detector: str
    expected_count: int = Field(ge=1)
    pipeline_ready: bool
    pending: list[str]
    thresholds_calibrated: bool
    max_upload_bytes: int
    allowed_formats: list[str]
