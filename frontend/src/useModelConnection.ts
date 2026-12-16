import { useCallback, useEffect, useRef, useState } from "react";

import { getModelStatus, verifyImages, type ModelRole, type ModelStatus } from "./agentModel";

export function useModelConnection(role: ModelRole = "primary") {
  const [checkingImages, setCheckingImages] = useState(false);
  const [imageError, setImageError] = useState("");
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
        const next = await getModelStatus(controller.signal, role);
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
  }, [attempt, role]);

  const connectionId = model?.connection_id;
  const checkImages = useCallback(async (force = true, signal?: AbortSignal) => {
    if (!connectionId) return;
    setCheckingImages(true);
    setImageError("");
    try {
      const next = await verifyImages(role, connectionId, force, signal);
      if (!signal?.aborted) {
        setModel(current => current?.connection_id === connectionId ? next : current);
      }
    } catch (problem) {
      if (!signal?.aborted) {
        setImageError(problem instanceof Error ? problem.message : "Could not verify image support.");
      }
    } finally {
      if (!signal?.aborted) setCheckingImages(false);
    }
  }, [role, connectionId]);

  useEffect(() => {
    setImageError("");
    setCheckingImages(false);
    if (!connectionId || model?.image_checked) return;
    const controller = new AbortController();
    void checkImages(false, controller.signal);
    return () => controller.abort();
  }, [connectionId, model?.image_checked, checkImages]);

  useEffect(() => {
    if (!model?.expires_at) return;
    const delay = Math.max(0, new Date(model.expires_at).getTime() - Date.now()) + 250;
    const timer = window.setTimeout(retryModelStatus, delay);
    return () => window.clearTimeout(timer);
  }, [model?.expires_at, retryModelStatus]);

  return { role, model, modelError, retryModelStatus, updateModelStatus, checkingImages, checkImages, imageError };
}
