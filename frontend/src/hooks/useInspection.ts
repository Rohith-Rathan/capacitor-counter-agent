import { useCallback, useEffect, useRef, useState } from "react";
import { InspectionApiError, postInspection } from "../api/client";

export interface CardError {
  message: string;
  code: string;
}

export type CardState<T> =
  | { phase: "idle" }
  | { phase: "selected"; file: File; previewUrl: string }
  | { phase: "analysing"; file: File; previewUrl: string }
  | { phase: "result"; file: File; previewUrl: string; result: T }
  | { phase: "error"; file: File; previewUrl: string; error: CardError };

/**
 * Per-card state machine: idle -> selected -> analysing -> result | error.
 * State is local to the hook instance (no shared/global store), so cards never affect each other.
 */
export function useInspection<T>(endpoint: string) {
  const [state, setState] = useState<CardState<T>>({ phase: "idle" });
  const requestId = useRef(0);
  const abort = useRef<AbortController | null>(null);
  const previewUrl = useRef<string | null>(null);
  // Latest state for analyse() without re-creating it on every render.
  const stateRef = useRef(state);
  stateRef.current = state;

  const cancelInFlight = useCallback(() => {
    requestId.current += 1; // any response from an older request is now stale
    abort.current?.abort();
    abort.current = null;
  }, []);

  const releasePreview = useCallback(() => {
    if (previewUrl.current) URL.revokeObjectURL(previewUrl.current);
    previewUrl.current = null;
  }, []);

  useEffect(
    () => () => {
      cancelInFlight();
      releasePreview();
    },
    [cancelInFlight, releasePreview],
  );

  const selectFile = useCallback(
    (file: File) => {
      cancelInFlight();
      releasePreview();
      const url = URL.createObjectURL(file);
      previewUrl.current = url;
      setState({ phase: "selected", file, previewUrl: url }); // previous result is cleared
    },
    [cancelInFlight, releasePreview],
  );

  const analyse = useCallback(async () => {
    const current = stateRef.current;
    if (current.phase === "idle" || current.phase === "analysing") return;
    const { file, previewUrl: url } = current;

    cancelInFlight();
    const id = requestId.current;
    const controller = new AbortController();
    abort.current = controller;
    setState({ phase: "analysing", file, previewUrl: url });
    try {
      const result = await postInspection<T>(endpoint, file, controller.signal);
      if (id === requestId.current) setState({ phase: "result", file, previewUrl: url, result });
    } catch (err) {
      if (id !== requestId.current) return; // superseded or aborted
      if (err instanceof DOMException && err.name === "AbortError") return;
      const error: CardError =
        err instanceof InspectionApiError
          ? { message: err.message, code: err.code }
          : { message: "Something went wrong. Please try again.", code: "UNKNOWN" };
      setState({ phase: "error", file, previewUrl: url, error });
    }
  }, [cancelInFlight, endpoint]);

  return { state, selectFile, analyse };
}
