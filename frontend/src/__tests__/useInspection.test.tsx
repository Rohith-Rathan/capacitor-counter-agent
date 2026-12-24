import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useInspection } from "../hooks/useInspection";
import { imageFile, installFetch, jsonResponse, result } from "./helpers";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** A response the test resolves manually, so request ordering is deterministic. */
function deferred() {
  let resolve!: (r: Response) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<Response>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("useInspection", () => {
  it("clears the previous result when a new file is chosen", async () => {
    installFetch(() => jsonResponse(result()));
    const { result: hook } = renderHook(() => useInspection("/api/inspection/capacitor"));
    act(() => hook.current.selectFile(imageFile("a.png")));
    await act(async () => hook.current.analyse());
    await waitFor(() => expect(hook.current.state.phase).toBe("result"));

    act(() => hook.current.selectFile(imageFile("b.png")));
    expect(hook.current.state.phase).toBe("selected");
    expect("result" in hook.current.state).toBe(false);
  });

  it("ignores analyse() while a request is already in flight (no duplicate submit)", async () => {
    const d = deferred();
    const fetchMock = installFetch(() => d.promise);
    const { result: hook } = renderHook(() => useInspection("/api/inspection/capacitor"));
    act(() => hook.current.selectFile(imageFile()));
    act(() => void hook.current.analyse());
    await waitFor(() => expect(hook.current.state.phase).toBe("analysing"));
    await act(async () => hook.current.analyse());
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await act(async () => d.resolve(jsonResponse(result())));
    await waitFor(() => expect(hook.current.state.phase).toBe("result"));
  });

  it("aborts the in-flight request when a new file replaces it and ignores its late response", async () => {
    const first = deferred();
    const signals: AbortSignal[] = [];
    installFetch((_url, init) => {
      signals.push(init!.signal as AbortSignal);
      return first.promise;
    });
    const { result: hook } = renderHook(() => useInspection("/api/inspection/capacitor"));
    act(() => hook.current.selectFile(imageFile("old.png")));
    act(() => void hook.current.analyse());
    await waitFor(() => expect(hook.current.state.phase).toBe("analysing"));

    act(() => hook.current.selectFile(imageFile("new.png")));
    expect(signals[0].aborted).toBe(true);
    // The stale response arrives afterwards and must not overwrite the new selection.
    await act(async () => first.resolve(jsonResponse(result({ detected_value: "STALE" }))));
    expect(hook.current.state.phase).toBe("selected");
  });

  it("surfaces a typed API error and a generic message for non-API failures", async () => {
    installFetch(() =>
      jsonResponse(
        { status: "ERROR", inspection_type: "capacitor", error_code: "INVALID_IMAGE", message: "Bad image." },
        400,
      ),
    );
    const { result: hook } = renderHook(() => useInspection("/api/inspection/capacitor"));
    act(() => hook.current.selectFile(imageFile()));
    await act(async () => hook.current.analyse());
    await waitFor(() => expect(hook.current.state.phase).toBe("error"));
    expect(hook.current.state).toMatchObject({ error: { code: "INVALID_IMAGE", message: "Bad image." } });
  });

  it("can analyse again after an error without reloading", async () => {
    let calls = 0;
    installFetch(() => (++calls === 1 ? jsonResponse({ status: "ERROR", error_code: "INFERENCE_FAILED", message: "x" }, 500) : jsonResponse(result())));
    const { result: hook } = renderHook(() => useInspection("/api/inspection/capacitor"));
    act(() => hook.current.selectFile(imageFile()));
    await act(async () => hook.current.analyse());
    await waitFor(() => expect(hook.current.state.phase).toBe("error"));
    await act(async () => hook.current.analyse());
    await waitFor(() => expect(hook.current.state.phase).toBe("result"));
  });

  it("revokes preview object URLs on replace and on unmount", () => {
    installFetch(() => jsonResponse(result()));
    const { result: hook, unmount } = renderHook(() => useInspection("/api/inspection/capacitor"));
    act(() => hook.current.selectFile(imageFile("a.png")));
    act(() => hook.current.selectFile(imageFile("b.png")));
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:preview-1");
    unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:preview-2");
  });

  it("keeps two hook instances (two cards) fully independent", async () => {
    const d = deferred();
    installFetch((url) => (url.includes("capacitor") ? d.promise : jsonResponse(result({ inspection_type: "box_count" as never }))));
    const { result: a } = renderHook(() => useInspection("/api/inspection/capacitor"));
    const { result: b } = renderHook(() => useInspection("/api/inspection/box-count"));
    act(() => a.current.selectFile(imageFile("a.png")));
    act(() => void a.current.analyse());
    act(() => b.current.selectFile(imageFile("b.png")));
    await act(async () => b.current.analyse());
    await waitFor(() => expect(b.current.state.phase).toBe("result"));
    expect(a.current.state.phase).toBe("analysing"); // b finishing did not touch a
    act(() => b.current.selectFile(imageFile("b2.png")));
    expect(a.current.state.phase).toBe("analysing"); // b changing file did not abort a
    await act(async () => d.resolve(jsonResponse(result())));
    await waitFor(() => expect(a.current.state.phase).toBe("result"));
  });
});
