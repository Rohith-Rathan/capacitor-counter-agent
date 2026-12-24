import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BoxCountCard } from "../../features/box-count/BoxCountCard";
import { BOX_CONFIG, boxEnvelope, boxResult, imageFile, installFetch, jsonResponse } from "../helpers";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const route = (post: (n: number) => Response | Promise<Response>) => {
  let n = 0;
  return (url: string, init?: RequestInit) =>
    url.endsWith("/config") ? jsonResponse(BOX_CONFIG) : init?.method === "POST" ? post(++n) : jsonResponse({}, 404);
};

async function upload(file = imageFile("box.png")) {
  const user = userEvent.setup({ applyAccept: false });
  await user.upload(screen.getByLabelText(/choose image/i), file);
  return user;
}

const expectErrorOnly = () => {
  expect(screen.getByText("Inspection error")).toBeInTheDocument();
  expect(screen.queryByTestId("command-panel")).not.toBeInTheDocument();
  expect(screen.queryByRole("status", { name: /status:/i })).not.toBeInTheDocument();
};

describe("BoxCountCard errors", () => {
  it("shows the API message for an invalid image, with no command", async () => {
    installFetch(route(() => jsonResponse(boxEnvelope("INVALID_IMAGE", "The file is not a readable image."), 400)));
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    const user = await upload();
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    expect(await screen.findByText("The file is not a readable image.")).toBeInTheDocument();
    expectErrorOnly();
  });

  it("shows a 503 PIPELINE_PENDING from the server as an error, never as a result", async () => {
    installFetch(
      route(() => jsonResponse(boxEnvelope("PIPELINE_PENDING", "Box segmenter weights not found."), 503)),
    );
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    const user = await upload();
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    expect(await screen.findByText("Box segmenter weights not found.")).toBeInTheDocument();
    expectErrorOnly();
  });

  it("shows a server failure message (500) and no command", async () => {
    installFetch(route(() => jsonResponse(boxEnvelope("INFERENCE_FAILED", "The inspection could not be completed."), 500)));
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    const user = await upload();
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    expect(await screen.findByText("The inspection could not be completed.")).toBeInTheDocument();
    expectErrorOnly();
  });

  it("shows a generic message when the response is not an error envelope", async () => {
    installFetch(route(() => new Response("<html>Bad gateway</html>", { status: 502 })));
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    const user = await upload();
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    expect(await screen.findByText(/unexpected response/i)).toBeInTheDocument();
    expectErrorOnly();
  });

  it("shows a retryable network error, and retrying then succeeds", async () => {
    installFetch(
      route((n) => {
        if (n === 1) throw new TypeError("Failed to fetch");
        return jsonResponse(boxResult());
      }),
    );
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    const user = await upload();
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    expect(await screen.findByText(/could not reach the inspection service/i)).toBeInTheDocument();
    expectErrorOnly();
    await user.click(screen.getByRole("button", { name: /analyse image/i }));
    expect(await screen.findByTestId("command-panel")).toHaveTextContent("PROCEED");
    expect(screen.queryByText("Inspection error")).not.toBeInTheDocument();
  });

  it("rejects an unsupported file type before any request is made", async () => {
    const fetchMock = installFetch(route(() => jsonResponse(boxResult())));
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    await upload(imageFile("notes.gif", "image/gif"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/jpeg|png|webp|supported/i);
    expect(screen.getByRole("button", { name: /analyse image/i })).toBeDisabled();
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
  });

  it("rejects an oversized file before any request is made", async () => {
    const fetchMock = installFetch(route(() => jsonResponse(boxResult())));
    render(<BoxCountCard />);
    await screen.findByTestId("box-expected-value");
    await upload(imageFile("huge.png", "image/png", BOX_CONFIG.max_upload_bytes + 1));
    expect(await screen.findByRole("alert")).toHaveTextContent(/too large|limit|MB/i);
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
  });

  it("shows a message when the configuration endpoint is unreachable", async () => {
    installFetch(() => {
      throw new TypeError("Failed to fetch");
    });
    render(<BoxCountCard />);
    expect(await screen.findByText(/could not reach the inspection service/i)).toBeInTheDocument();
    expect(screen.getByTestId("box-expected-value")).toHaveTextContent("unavailable");
  });
});
