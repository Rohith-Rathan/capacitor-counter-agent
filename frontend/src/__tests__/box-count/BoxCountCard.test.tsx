import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BoxCountCard } from "../../features/box-count/BoxCountCard";
import { BOX_CONFIG, boxResult, imageFile, installFetch, jsonResponse, standardHandler } from "../helpers";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const handler = (post: () => Response) => standardHandler(post, BOX_CONFIG as never);

async function analyse(file = imageFile("box.png")) {
  const user = userEvent.setup();
  await user.upload(screen.getByLabelText(/choose image/i), file);
  await user.click(screen.getByRole("button", { name: /analyse image/i }));
  return user;
}

describe("BoxCountCard results", () => {
  it("shows the expected quantity from config and no command before a result", async () => {
    installFetch(handler(() => jsonResponse(boxResult())));
    render(<BoxCountCard />);
    expect(await screen.findByText("50 capacitors")).toBeInTheDocument();
    expect(screen.queryByTestId("command-panel")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /analyse image/i })).toBeDisabled();
    expect(screen.getByText(/counts only those with a white, round cap/i)).toBeInTheDocument();
  });

  it("renders PASS with PROCEED, cell counts, reason and the simulation notice", async () => {
    const fetchMock = installFetch(handler(() => jsonResponse(boxResult())));
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    await analyse();
    expect(await screen.findByRole("status", { name: /status: PASS/i })).toBeInTheDocument();
    expect(screen.getByTestId("box-detected-value")).toHaveTextContent("50 of 50");
    expect(screen.getByTestId("box-cell-counts")).toHaveTextContent("Not available"); // boxResult() carries no cells
    expect(screen.getByTestId("box-reason")).toHaveTextContent(/All 50 cells OK/);
    expect(screen.getByTestId("command-panel")).toHaveTextContent("PROCEED");
    expect(screen.getByTestId("command-panel")).toHaveTextContent(/simulation only/i);
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST")!;
    expect(String(post[0])).toBe("/api/inspection/box-count");
    expect((post[1]!.body as FormData).get("image")).toBeInstanceOf(File);
  });

  it("draws one circle per cell, coloured by status, and none before a result", async () => {
    installFetch(
      handler(() =>
        jsonResponse(boxResult({
          cells: [
            { row: 1, col: 1, status: "OK", diameter_mm: 28, shift_mm: 0.4, box: [0.1, 0.1, 0.2, 0.2] },
            { row: 1, col: 2, status: "MISALIGNED", diameter_mm: 28, shift_mm: 9, box: [0.5, 0.5, 0.6, 0.6] },
          ],
          cell_counts: { OK: 1, MISSING: 0, MISALIGNED: 1, SIZE_ANOMALY: 0 },
        })),
      ),
    );
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText(/choose image/i), imageFile("box.png"));
    expect(screen.queryByTestId("cells-overlay")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    const overlay = await screen.findByTestId("cells-overlay");
    const circles = overlay.querySelectorAll("ellipse");
    expect(circles).toHaveLength(2);
    expect(circles[0].getAttribute("stroke")).toBe("#16a34a");
    expect(circles[1].getAttribute("stroke")).toBe("#d97706");
    expect(screen.getByTestId("box-cell-counts")).toHaveTextContent("OK 1 · missing 0 · misaligned 1 · size anomaly 0 · review 0");
  });

  it("names the OpenCV detector and draws a missing cell as a red filled circle", async () => {
    installFetch(
      standardHandler(
        () => jsonResponse(boxResult({
          status: "FAIL", motor_command: "STOP", reason_code: "CELL_MISSING",
          cells: [{ row: 5, col: 3, status: "MISSING", diameter_mm: null, shift_mm: null, box: [0.1, 0.1, 0.2, 0.2] }],
          cell_counts: { OK: 49, MISSING: 1, MISALIGNED: 0, SIZE_ANOMALY: 0 },
        })),
        { ...BOX_CONFIG, detector: "opencv" } as never,
      ),
    );
    render(<BoxCountCard />);
    expect(await screen.findByTestId("box-detector")).toHaveTextContent(/OpenCV 5 × 10 cell grid/);
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText(/choose image/i), imageFile("box.png"));
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    const circle = (await screen.findByTestId("cells-overlay")).querySelector("ellipse")!;
    expect(circle.getAttribute("stroke")).toBe("#dc2626");
    expect(circle.getAttribute("fill")).toBe("#dc262640");
  });

  it("shows the Image Processing cards with time and observation", async () => {
    const stage = (step: number, image: string | null) => ({
      step, title: `Step title ${step}`, detail: "what it does", time_ms: 12.5, headline: "done", observation: "look here", image,
    });
    installFetch(handler(() => jsonResponse(boxResult({ stages: [stage(4, "data:image/jpeg;base64,AAAA"), stage(9, null)] }))));
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    await analyse();
    const section = await screen.findByTestId("processing-stages");
    expect(section).toHaveTextContent("Image Processing");
    expect(screen.getByTestId("stage-4")).toHaveTextContent(/4\. Step title 4.*Time taken: 12\.5 ms.*Observation: look here/);
    expect(screen.getByTestId("stage-4").querySelector("img")).not.toBeNull();
    expect(screen.getByTestId("stage-9").querySelector("img")).toBeNull();
  });

  it("shows who said what when OpenCV and YOLO disagree", async () => {
    const body = boxResult({
      status: "UNCERTAIN",
      reason_code: "DETECTOR_DISAGREE",
      reason: "OpenCV and YOLO disagree: check the box manually.",
      detector_verdicts: [
        { detector: "opencv", status: "PASS", count: 50, reason: "All 50 cells OK." },
        { detector: "yolo", status: "FAIL", count: 47, reason: "YOLO counted 47 of 50 capacitors." },
      ],
    });
    installFetch(handler(() => jsonResponse(body)));
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    await analyse();
    const table = await screen.findByTestId("box-verdicts");
    expect(table).toHaveTextContent(/OpenCV\s*PASS\s*50/);
    expect(table).toHaveTextContent(/YOLO\s*FAIL\s*47/);
    expect(screen.getByTestId("box-reason")).toHaveTextContent(/disagree/);
  });

  it("renders FAIL with STOP when a cell is bad", async () => {
    installFetch(
      handler(() =>
        jsonResponse(boxResult({ status: "FAIL", detected_value: "48 capacitors", detected_count: 48,
          motor_command: "STOP", reason_code: "CELL_MISSING", reason: "Only 48 of 50 cells OK: 2 missing (r1c1, r1c2)." })),
      ),
    );
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    await analyse();
    expect(await screen.findByRole("status", { name: /status: FAIL/i })).toBeInTheDocument();
    expect(screen.getByTestId("box-detected-value")).toHaveTextContent("48 of 50");
    expect(screen.getByTestId("command-panel")).toHaveTextContent("STOP");
  });

  it("renders UNCERTAIN with STOP and a blue review circle when a cell is near a limit", async () => {
    installFetch(
      handler(() =>
        jsonResponse(boxResult({
          status: "UNCERTAIN", motor_command: "STOP", reason_code: "CELL_REVIEW",
          reason: "Only 49 of 50 cells OK: 1 to review (r2c2).",
          cells: [{ row: 2, col: 2, status: "REVIEW", diameter_mm: 28, shift_mm: 7.5, box: [0.1, 0.1, 0.2, 0.2] }],
          cell_counts: { OK: 49, MISSING: 0, MISALIGNED: 0, SIZE_ANOMALY: 0, REVIEW: 1 },
        })),
      ),
    );
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    await analyse();
    expect(await screen.findByRole("status", { name: /status: UNCERTAIN/i })).toBeInTheDocument();
    expect(screen.getByTestId("box-cell-counts")).toHaveTextContent("review 1");
    expect((await screen.findByTestId("cells-overlay")).querySelector("ellipse")!.getAttribute("stroke")).toBe("#0284c7");
    expect(screen.getByTestId("command-panel")).toHaveTextContent("STOP");
  });

  it("renders UNCERTAIN with STOP and 'Not available' when no count or cells exist", async () => {
    installFetch(
      handler(() =>
        jsonResponse(boxResult({ status: "UNCERTAIN", detected_value: null, detected_count: null, confidence: null,
          motor_command: "STOP", reason_code: "BOX_NOT_FOUND", reason: "The packing grid could not be found.", cell_counts: {} })),
      ),
    );
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    await analyse();
    expect(await screen.findByRole("status", { name: /status: UNCERTAIN/i })).toBeInTheDocument();
    expect(screen.getByTestId("box-detected-value")).toHaveTextContent("Not available");
    expect(screen.getByTestId("box-cell-counts")).toHaveTextContent("Not available");
    expect(screen.getByTestId("command-panel")).toHaveTextContent("STOP");
  });

  it("shows a loading state while analysing and disables the button", async () => {
    let release!: (r: Response) => void;
    installFetch(handler(() => new Promise<Response>((r) => (release = r)) as never));
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    await analyse();
    expect(await screen.findByRole("status", { name: "" })).toHaveTextContent(/analysing the image/i);
    expect(screen.getByRole("button", { name: /analysing/i })).toBeDisabled();
    release(jsonResponse(boxResult()));
    expect(await screen.findByTestId("command-panel")).toBeInTheDocument();
  });

  it("clears the previous result when a new image is chosen, then allows another run", async () => {
    installFetch(handler(() => jsonResponse(boxResult())));
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    const user = await analyse();
    await screen.findByTestId("command-panel");
    await user.upload(screen.getByLabelText(/choose image/i), imageFile("second.png"));
    expect(screen.queryByTestId("command-panel")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    expect(await screen.findByTestId("command-panel")).toBeInTheDocument();
  });
});

describe("BoxCountCard pending pipeline", () => {
  it("shows a pending banner; Analyse shows the server's 503 as an error, never a result or command", async () => {
    installFetch((_url, init) =>
      init?.method === "POST"
        ? jsonResponse({ status: "ERROR", inspection_type: "box_count", error_code: "PIPELINE_PENDING",
            message: "Box segmenter weights not found." }, 503)
        : jsonResponse({ ...BOX_CONFIG, pipeline_ready: false, pending: ["box_segmentation_weights"] }),
    );
    render(<BoxCountCard />);
    expect(await screen.findByText(/inspection is pending/i)).toHaveTextContent("box_segmentation_weights");
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText(/choose image/i), imageFile("box.png"));
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    expect(await screen.findByText("Box segmenter weights not found.")).toBeInTheDocument();
    expect(screen.getByText("Inspection error")).toBeInTheDocument();
    expect(screen.queryByTestId("command-panel")).not.toBeInTheDocument();
    expect(screen.queryByTestId("box-detected-value")).not.toBeInTheDocument();
  });
});
