import { vi } from "vitest";
import type { BoxCountConfigView, BoxCountResult, CapacitorConfigView, CapacitorResult } from "../api/client";

export const CONFIG: CapacitorConfigView = {
  expected_value: "2.25 MFD",
  locator_mode: "ocr_only",
  pipeline_ready: true,
  pending: [],
  thresholds_calibrated: false,
  max_upload_bytes: 10 * 1024 * 1024,
  allowed_formats: ["jpeg", "png", "webp"],
};

export function result(overrides: Partial<CapacitorResult> = {}): CapacitorResult {
  return {
    inspection_id: "INS-20261222T154300-a3f1",
    inspection_type: "capacitor",
    status: "PASS",
    expected_value: "2.25 MFD",
    detected_value: "2.25 MFD",
    confidence: 0.97,
    reason: "Detected 2.25 MFD, which matches the expected 2.25 MFD.",
    motor_command: "PROCEED",
    control_mode: "SIMULATED",
    reason_code: "MATCH",
    confidence_detail: { locator: null, ocr: 0.97 },
    capacitor_verified: false,
    thresholds_calibrated: false,
    processing_ms: 1234,
    ...overrides,
  };
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

export function imageFile(name = "cap.png", type = "image/png", size = 1000): File {
  const file = new File(["x"], name, { type });
  Object.defineProperty(file, "size", { value: size });
  return file;
}

/** Install jsdom shims + a fetch mock. `handler` receives (url, init) and returns a Response. */
export function installFetch(handler: (url: string, init?: RequestInit) => Promise<Response> | Response) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => handler(String(input), init));
  vi.stubGlobal("fetch", fetchMock);
  let n = 0;
  URL.createObjectURL = vi.fn(() => `blob:preview-${++n}`);
  URL.revokeObjectURL = vi.fn();
  return fetchMock;
}

export function standardHandler(post: () => Promise<Response> | Response, config = CONFIG) {
  return (url: string, init?: RequestInit) =>
    url.endsWith("/config") ? jsonResponse(config) : init?.method === "POST" ? post() : jsonResponse({}, 404);
}

export const BOX_CONFIG: BoxCountConfigView = {
  expected_value: "50 capacitors",
  expected_count: 50,
  pipeline_ready: true,
  pending: [],
  thresholds_calibrated: false,
  max_upload_bytes: 10 * 1024 * 1024,
  allowed_formats: ["jpeg", "png", "webp"],
};

export function boxResult(overrides: Partial<BoxCountResult> = {}): BoxCountResult {
  return {
    inspection_id: "INS-20261222T154300-b4c2",
    inspection_type: "box_count",
    status: "PASS",
    expected_value: "50 capacitors",
    detected_value: "50 capacitors",
    confidence: null,
    reason: "All 50 cells OK: 50 capacitors present, centred and the right size.",
    motor_command: "PROCEED",
    control_mode: "SIMULATED",
    expected_count: 50,
    detected_count: 50,
    reason_code: "CELLS_OK",
    reliable: true,
    reliability_flags: [],
    cells: [],
    cell_counts: { OK: 50, MISSING: 0, MISALIGNED: 0, SIZE_ANOMALY: 0 },
    thresholds_calibrated: false,
    processing_ms: 900,
    ...overrides,
  };
}

export const boxEnvelope = (error_code: string, message: string) => ({
  status: "ERROR",
  inspection_type: "box_count",
  error_code,
  message,
  control_mode: "SIMULATED",
});
