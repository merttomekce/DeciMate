import { useCallback, useEffect, useRef, useState } from "react";

import { getModelStatus, type ModelStatus } from "./agentModel";

export function useModelConnection() {
  const [model, setModel] = useState<ModelStatus | null>(null);
  const [modelError, setModelError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const version = useRef(0);
  const retryModelStatus = useCallback(() => setAttempt((value) => value + 1), []);
  const updateModelStatus = useCallback((next: ModelStatus) => {
    version.current += 1;
    setModel(next);
    setModelError("");
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    async function refresh() {
      const current = ++version.current;
      setModelError("");
      try {
        const next = await getModelStatus(controller.signal);
        if (!controller.signal.aborted && current === version.current) setModel(next);
      } catch (problem) {
        if (!controller.signal.aborted && current === version.current) {
          setModel(null);
          setModelError(problem instanceof Error ? problem.message : "Could not check the model connection.");
        }
      }
    }
    void refresh();
    window.addEventListener("focus", refresh);
    return () => {
      controller.abort();
      window.removeEventListener("focus", refresh);
    };
  }, [attempt]);

  useEffect(() => {
    if (!model?.expires_at) return;
    const delay = Math.max(0, new Date(model.expires_at).getTime() - Date.now()) + 250;
    const timer = window.setTimeout(retryModelStatus, delay);
    return () => window.clearTimeout(timer);
  }, [model?.expires_at, retryModelStatus]);

  return { model, modelError, retryModelStatus, updateModelStatus };
}
