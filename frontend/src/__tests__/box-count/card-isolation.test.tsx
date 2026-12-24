import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Dashboard } from "../../pages/Dashboard";
import { BOX_CONFIG, boxResult, CONFIG, imageFile, installFetch, jsonResponse, result } from "../helpers";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function routes(opts: { box?: () => Response; cap?: () => Response } = {}) {
  return (url: string, init?: RequestInit) => {
    if (url === "/api/inspection/capacitor/config") return jsonResponse(CONFIG);
    if (url === "/api/inspection/box-count/config") return jsonResponse(BOX_CONFIG);
    if (init?.method === "POST" && url === "/api/inspection/capacitor")
      return (opts.cap ?? (() => jsonResponse(result())))();
    if (init?.method === "POST" && url === "/api/inspection/box-count")
      return (opts.box ?? (() => jsonResponse(boxResult({ status: "FAIL", detected_count: 48, detected_value: "48 capacitors",
        motor_command: "STOP", reason_code: "CELL_MISSING", reason: "48 counted." }))))();
    return jsonResponse({}, 404);
  };
}

const card = (name: RegExp) => within(screen.getByRole("region", { name }));

async function run(name: RegExp, user: ReturnType<typeof userEvent.setup>, file: File) {
  const c = card(name);
  await user.upload(c.getByLabelText(/choose image/i), file);
  await user.click(c.getByRole("button", { name: /analyse image/i }));
}

describe("Dashboard", () => {
  it("shows the POC / Simulation Mode banner and both cards", async () => {
    installFetch(routes());
    render(<Dashboard />);
    expect(screen.getByRole("note")).toHaveTextContent(/POC \/ SIMULATION MODE/i);
    expect(screen.getByRole("region", { name: /capacitor specification/i })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: /packing box quantity/i })).toBeInTheDocument();
    expect(await screen.findByText("50 capacitors")).toBeInTheDocument();
    expect(await screen.findByText("2.25 MFD")).toBeInTheDocument();
  });

  it("keeps each card's result independent: running one never changes the other", async () => {
    installFetch(routes());
    render(<Dashboard />);
    await screen.findByText("50 capacitors");
    const user = userEvent.setup();

    await run(/packing box quantity/i, user, imageFile("box.png"));
    expect(await card(/packing box quantity/i).findByRole("status", { name: /status: FAIL/i })).toBeInTheDocument();
    expect(card(/capacitor specification/i).queryByTestId("command-panel")).not.toBeInTheDocument();

    await run(/capacitor specification/i, user, imageFile("cap.png"));
    expect(await card(/capacitor specification/i).findByRole("status", { name: /status: PASS/i })).toBeInTheDocument();

    // Box card still shows its own FAIL/STOP; capacitor card shows its own PASS/PROCEED.
    expect(card(/packing box quantity/i).getByRole("status", { name: /status: FAIL/i })).toBeInTheDocument();
    expect(card(/packing box quantity/i).getByTestId("command-panel")).toHaveTextContent("STOP");
    expect(card(/capacitor specification/i).getByTestId("command-panel")).toHaveTextContent("PROCEED");
  });

  it("an error in one card does not touch the other card's result", async () => {
    installFetch(routes({ box: () => jsonResponse({ status: "ERROR", inspection_type: "box_count",
      error_code: "PIPELINE_PENDING", message: "Box segmenter weights not found." }, 503) }));
    render(<Dashboard />);
    await screen.findByText("50 capacitors");
    const user = userEvent.setup();

    await run(/capacitor specification/i, user, imageFile("cap.png"));
    await card(/capacitor specification/i).findByTestId("command-panel");
    await run(/packing box quantity/i, user, imageFile("box.png"));

    expect(await card(/packing box quantity/i).findByText("Box segmenter weights not found.")).toBeInTheDocument();
    expect(card(/packing box quantity/i).queryByTestId("command-panel")).not.toBeInTheDocument();
    expect(card(/capacitor specification/i).getByTestId("command-panel")).toHaveTextContent("PROCEED");
    expect(card(/capacitor specification/i).queryByText("Inspection error")).not.toBeInTheDocument();
  });

  it("choosing a new image in one card clears only that card's result", async () => {
    installFetch(routes());
    render(<Dashboard />);
    await screen.findByText("50 capacitors");
    const user = userEvent.setup();
    await run(/capacitor specification/i, user, imageFile("cap.png"));
    await run(/packing box quantity/i, user, imageFile("box.png"));
    await card(/packing box quantity/i).findByTestId("command-panel");
    await card(/capacitor specification/i).findByTestId("command-panel");

    await user.upload(card(/packing box quantity/i).getByLabelText(/choose image/i), imageFile("box2.png"));
    expect(card(/packing box quantity/i).queryByTestId("command-panel")).not.toBeInTheDocument();
    expect(card(/capacitor specification/i).getByTestId("command-panel")).toBeInTheDocument();
  });

  it("a double click on Analyse issues exactly one request", async () => {
    let release!: (r: Response) => void;
    const base = routes();
    const fetchMock = installFetch((url, init) =>
      init?.method === "POST" ? new Promise<Response>((r) => (release = r)) : base(url, init));
    render(<Dashboard />);
    await screen.findByText("50 capacitors");
    const user = userEvent.setup();
    const c = card(/packing box quantity/i);
    await user.upload(c.getByLabelText(/choose image/i), imageFile("box.png"));
    await user.dblClick(c.getByRole("button", { name: /analyse/i })); // request stays in flight
    release(jsonResponse(boxResult()));
    await c.findByTestId("command-panel");
    const posts = fetchMock.mock.calls.filter(([u, init]) => init?.method === "POST" && String(u).endsWith("box-count"));
    expect(posts).toHaveLength(1);
  });
});
