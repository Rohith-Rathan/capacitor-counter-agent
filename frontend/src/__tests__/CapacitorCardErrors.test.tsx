import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CapacitorCard } from "../features/capacitor/CapacitorCard";
import { CONFIG, imageFile, installFetch, jsonResponse, standardHandler } from "./helpers";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const envelope = (error_code: string, message: string) => ({
  status: "ERROR",
  inspection_type: "capacitor",
  error_code,
  message,
});

async function upload(file = imageFile()) {
  const user = userEvent.setup({ applyAccept: false });
  await user.upload(screen.getByLabelText(/choose image/i), file);
  return user;
}

describe("CapacitorCard errors", () => {
  it("shows the API error message and no command panel", async () => {
    installFetch(standardHandler(() => jsonResponse(envelope("INVALID_IMAGE", "The file is not a readable image."), 400)));
    render(<CapacitorCard />);
    await screen.findByText("2.25 MFD");
    const user = await upload();
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    expect(await screen.findByText("The file is not a readable image.")).toBeInTheDocument();
    expect(screen.getByText("Inspection error")).toBeInTheDocument();
    expect(screen.queryByTestId("command-panel")).not.toBeInTheDocument();
    expect(screen.queryByRole("status", { name: /status:/i })).not.toBeInTheDocument();
  });

  it("shows a generic retryable message on network failure, and retry works", async () => {
    let calls = 0;
    installFetch((url, init) => {
      if (url.endsWith("/config")) return jsonResponse(CONFIG);
      if (init?.method === "POST" && ++calls === 1) throw new TypeError("Failed to fetch");
      return jsonResponse({
        inspection_id: "INS-1", inspection_type: "capacitor", status: "PASS", expected_value: "2.25 MFD",
        detected_value: "2.25 MFD", confidence: 0.97, reason: "ok", motor_command: "PROCEED",
        control_mode: "SIMULATED", reason_code: "MATCH", confidence_detail: { locator: null, ocr: 0.97 },
        capacitor_verified: false, thresholds_calibrated: false, processing_ms: 5,
      });
    });
    render(<CapacitorCard />);
    await screen.findByText("2.25 MFD");
    const user = await upload();
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    expect(await screen.findByText(/Could not reach the inspection service/i)).toBeInTheDocument();
    expect(screen.queryByTestId("command-panel")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    expect(await screen.findByRole("status", { name: /status: PASS/i })).toBeInTheDocument();
  });

  it("does not leak a stack trace or raw body for an unexpected response", async () => {
    installFetch(standardHandler(() => new Response("<html>Traceback (most recent call last)</html>", { status: 502 })));
    render(<CapacitorCard />);
    await screen.findByText("2.25 MFD");
    const user = await upload();
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    expect(await screen.findByText(/unexpected response/i)).toBeInTheDocument();
    expect(screen.queryByText(/Traceback/)).not.toBeInTheDocument();
  });

  it("pre-check blocks an unsupported type without calling the API", async () => {
    const fetchMock = installFetch(standardHandler(() => jsonResponse({})));
    render(<CapacitorCard />);
    await screen.findByText("2.25 MFD");
    await upload(imageFile("a.gif", "image/gif"));
    expect(await screen.findByText(/Unsupported file type/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /analyse image/i })).toBeDisabled();
    expect(fetchMock.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(0);
  });

  it("pre-check blocks an oversize file", async () => {
    installFetch(standardHandler(() => jsonResponse({})));
    render(<CapacitorCard />);
    await screen.findByText("2.25 MFD");
    await upload(imageFile("big.png", "image/png", 11 * 1024 * 1024));
    expect(await screen.findByText(/too large/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /analyse image/i })).toBeDisabled();
  });

  it("pending pipeline shows the integration message and disables Analyse", async () => {
    installFetch(standardHandler(() => jsonResponse({}), { ...CONFIG, pipeline_ready: false, pending: ["capacitor_detector_weights"] }));
    render(<CapacitorCard />);
    expect(await screen.findByText(/pending: required integration not available/i)).toBeInTheDocument();
    expect(screen.getByText(/capacitor_detector_weights/)).toBeInTheDocument();
    await upload();
    expect(screen.getByRole("button", { name: /analyse image/i })).toBeDisabled();
  });

  it("shows a config-unavailable message when the backend is down", async () => {
    installFetch(() => {
      throw new TypeError("Failed to fetch");
    });
    render(<CapacitorCard />);
    expect(await screen.findByText("unavailable")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(/Could not reach the inspection service/i);
  });
});
