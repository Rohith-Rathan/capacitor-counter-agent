// Typed client matching specs/001-capacitor-spec-detection/contracts/capacitor-inspection.openapi.yaml

export type InspectionStatus = "PASS" | "FAIL" | "UNCERTAIN";
export type MotorCommand = "PROCEED" | "STOP";

export interface BaseInspectionResult {
  inspection_id: string;
  inspection_type: string;
  status: InspectionStatus;
  expected_value: string;
  detected_value: string | null;
  confidence: number | null;
  reason: string;
  motor_command: MotorCommand;
  control_mode: "SIMULATED";
  thresholds_calibrated: boolean;
  processing_ms: number;
}

export interface CapacitorResult extends BaseInspectionResult {
  inspection_type: "capacitor";
  reason_code: string;
  confidence_detail: { locator: number | null; ocr: number | null } | null;
  capacitor_verified: boolean;
  stages?: StageCard[];
}

export interface CapacitorConfigView {
  expected_value: string;
  locator_mode: "yolo" | "ocr_only";
  pipeline_ready: boolean;
  pending: string[];
  thresholds_calibrated: boolean;
  max_upload_bytes: number;
  allowed_formats: string[];
}

export type BoxReasonCode =
  | "CELLS_OK"
  | "CELL_MISSING"
  | "CELL_MISALIGNED"
  | "CELL_SIZE_ANOMALY"
  | "CELL_REVIEW"
  | "COUNT_EXCESS"
  | "DETECTOR_DISAGREE"
  | "IMAGE_QUALITY"
  | "LOW_RESOLUTION"
  | "BOX_NOT_FOUND"
  | "BOX_NOT_FULLY_VISIBLE"
  | "BODY_CUT_OFF"
  | "AMBIGUOUS_DETECTIONS"
  | "OVERLAP_OCCLUSION"
  | "INCONSISTENT_BODY_SIZE";

export type CellStatus = "OK" | "MISSING" | "MISALIGNED" | "SIZE_ANOMALY" | "REVIEW";

export interface BoxCell {
  /** 1-based grid position */
  row: number;
  col: number;
  status: CellStatus;
  diameter_mm: number | null;
  shift_mm: number | null;
  /** x1,y1,x2,y2 normalised 0-1 to the EXIF-oriented image (the found circle, or the nominal cell when missing) */
  box: [number, number, number, number];
}

export interface StageCard {
  step: number;
  title: string;
  detail: string;
  time_ms: number;
  headline: string;
  observation: string;
  /** data: URL of a small JPEG, or null when the step has nothing to draw */
  image: string | null;
}

export interface DetectorVerdict {
  detector: "opencv" | "yolo";
  status: InspectionStatus;
  count: number | null;
  reason: string;
}

// Matches specs/002-box-quantity-detection/contracts/box-count-inspection.openapi.yaml
export interface BoxCountResult extends BaseInspectionResult {
  inspection_type: "box_count";
  expected_count: number;
  detected_count: number | null;
  reason_code: BoxReasonCode;
  reliable: boolean;
  reliability_flags: BoxReasonCode[];
  cells: BoxCell[];
  cell_counts: Partial<Record<CellStatus, number>>;
  detector_verdicts?: DetectorVerdict[];
  stages?: StageCard[];
}

export interface BoxCountConfigView {
  expected_value: string;
  detector?: string;
  expected_count: number;
  pipeline_ready: boolean;
  pending: string[];
  thresholds_calibrated: boolean;
  max_upload_bytes: number;
  allowed_formats: string[];
}

export class InspectionApiError extends Error {
  constructor(
    message: string,
    public code: string,
    public httpStatus: number | null,
  ) {
    super(message);
    this.name = "InspectionApiError";
  }
}

const NETWORK_MESSAGE =
  "Could not reach the inspection service. Check that it is running, then try again.";

async function readError(res: Response): Promise<InspectionApiError> {
  try {
    const body = await res.json();
    if (body && body.status === "ERROR" && typeof body.message === "string") {
      return new InspectionApiError(body.message, String(body.error_code), res.status);
    }
  } catch {
    /* fall through to the generic message */
  }
  return new InspectionApiError(
    "The inspection service returned an unexpected response.",
    "UNEXPECTED_RESPONSE",
    res.status,
  );
}

export async function postInspection<T>(
  endpoint: string,
  file: File,
  signal?: AbortSignal,
): Promise<T> {
  const form = new FormData();
  form.append("image", file);
  let res: Response;
  try {
    res = await fetch(endpoint, { method: "POST", body: form, signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new InspectionApiError(NETWORK_MESSAGE, "NETWORK", null);
  }
  if (!res.ok) throw await readError(res);
  return (await res.json()) as T;
}

export async function getConfig<T>(endpoint: string, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(endpoint, { signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new InspectionApiError(NETWORK_MESSAGE, "NETWORK", null);
  }
  if (!res.ok) throw await readError(res);
  return (await res.json()) as T;
}
