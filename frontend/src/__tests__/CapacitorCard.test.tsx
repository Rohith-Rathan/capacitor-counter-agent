import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CapacitorCard } from "../features/capacitor/CapacitorCard";
import { CONFIG, imageFile, installFetch, jsonResponse, result, standardHandler } from "./helpers";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function analyse(file = imageFile()) {
  const user = userEvent.setup();
  await user.upload(screen.getByLabelText(/choose image/i), file);
  await user.click(screen.getByRole("button", { name: /analyse image/i }));
  return user;
}

describe("CapacitorCard results", () => {
  it("shows expected value from the config endpoint and no command before a result", async () => {
    installFetch(standardHandler(() => jsonResponse(result())));
    render(<CapacitorCard />);
    expect(await screen.findByText("2.25 MFD")).toBeInTheDocument();
    expect(screen.queryByTestId("command-panel")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /analyse image/i })).toBeDisabled();
  });

  it("renders PASS with PROCEED, detected value, confidence and reason", async () => {
    installFetch(standardHandler(() => jsonResponse(result())));
    render(<CapacitorCard />);
    await screen.findByTestId("expected-value");
    await analyse();
    expect(await screen.findByRole("status", { name: /status: PASS/i })).toBeInTheDocument();
    expect(screen.getByTestId("detected-value")).toHaveTextContent("2.25 MFD");
    expect(screen.getByTestId("analysis-time")).toHaveTextContent("1.2 s"); // processing_ms 1234
    expect(screen.getByTestId("confidence")).toHaveTextContent("0.97");
    expect(screen.getByTestId("reason")).toHaveTextContent(/matches the expected/);
    expect(screen.getByTestId("command-panel")).toHaveTextContent("PROCEED");
    expect(screen.getByTestId("command-panel")).toHaveTextContent(/simulat/i);
  });

  it("renders FAIL with STOP", async () => {
    installFetch(
      standardHandler(() =>
        jsonResponse(result({ status: "FAIL", detected_value: "3 MFD", motor_command: "STOP", reason_code: "MISMATCH",
          reason: "Incorrect capacitor specification: detected 3 MFD, expected 2.25 MFD." })),
      ),
    );
    render(<CapacitorCard />);
    await screen.findByTestId("expected-value");
    await analyse();
    expect(await screen.findByRole("status", { name: /status: FAIL/i })).toBeInTheDocument();
    expect(screen.getByTestId("detected-value")).toHaveTextContent("3 MFD");
    expect(screen.getByTestId("command-panel")).toHaveTextContent("STOP");
  });

  it("renders UNCERTAIN with STOP, 'Not detected' and 'Not available'", async () => {
    installFetch(
      standardHandler(() =>
        jsonResponse(result({ status: "UNCERTAIN", detected_value: null, confidence: null, motor_command: "STOP",
          reason_code: "SPEC_NOT_FOUND", reason: "The printed MFD could not be found or read from this camera view." })),
      ),
    );
    render(<CapacitorCard />);
    await screen.findByTestId("expected-value");
    await analyse();
    expect(await screen.findByRole("status", { name: /status: UNCERTAIN/i })).toBeInTheDocument();
    expect(screen.getByTestId("detected-value")).toHaveTextContent("Not detected");
    expect(screen.getByTestId("confidence")).toHaveTextContent("Not available");
    expect(screen.getByTestId("command-panel")).toHaveTextContent("STOP");
  });

  it("shows the unverified-capacitor and uncalibrated-threshold notices", async () => {
    installFetch(standardHandler(() => jsonResponse(result())));
    render(<CapacitorCard />);
    expect(await screen.findByText(/Capacitor presence is not verified/i)).toBeInTheDocument();
    expect(screen.getByText(/Thresholds not yet calibrated/i)).toBeInTheDocument();
    await analyse();
    expect(await screen.findByText(/presence not verified for this result/i)).toBeInTheDocument();
  });

  it("hides the calibration notice once thresholds are calibrated", async () => {
    installFetch(standardHandler(() => jsonResponse(result()), { ...CONFIG, thresholds_calibrated: true }));
    render(<CapacitorCard />);
    await screen.findByTestId("expected-value");
    await waitFor(() => expect(screen.getByTestId("expected-value")).toHaveTextContent("2.25 MFD"));
    expect(screen.queryByText(/Thresholds not yet calibrated/i)).not.toBeInTheDocument();
  });

  it("never claims a real motor action", async () => {
    installFetch(standardHandler(() => jsonResponse(result())));
    render(<CapacitorCard />);
    await screen.findByTestId("expected-value");
    await analyse();
    expect(await screen.findByTestId("command-panel")).toHaveTextContent(/no real motor or conveyor action/i);
  });
});
