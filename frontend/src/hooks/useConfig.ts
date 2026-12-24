import { useEffect, useState } from "react";
import { getConfig } from "../api/client";

export function useConfig<T>(endpoint: string) {
  const [config, setConfig] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getConfig<T>(endpoint, controller.signal)
      .then((c) => {
        setConfig(c);
        setError(null);
      })
      .catch((e) => {
        if (e instanceof DOMException && e.name === "AbortError") return;
        setError(e instanceof Error ? e.message : "Could not load configuration.");
      });
    return () => controller.abort();
  }, [endpoint]);

  return { config, error };
}
