import { useEffect, useState } from "react";

type ApiStatus = "checking" | "connected" | "unavailable";

const statusText: Record<ApiStatus, string> = {
  checking: "Checking API connection…",
  connected: "API connected",
  unavailable: "API unavailable. Start the backend and reload this page.",
};

export function App() {
  const [status, setStatus] = useState<ApiStatus>("checking");

  useEffect(() => {
    const request = new AbortController();

    async function checkApi() {
      try {
        const response = await fetch("/api/health", {
          signal: request.signal,
          cache: "no-store",
        });
        if (!response.ok) {
          throw new Error(`Health endpoint returned ${response.status}`);
        }

        const health: unknown = await response.json();
        const isHealthy =
          typeof health === "object" &&
          health !== null &&
          "status" in health &&
          health.status === "ok";
        setStatus(isHealthy ? "connected" : "unavailable");
      } catch {
        if (!request.signal.aborted) {
          setStatus("unavailable");
        }
      }
    }

    void checkApi();
    return () => request.abort();
  }, []);

  return (
    <main>
      <h1>DeciMate</h1>
      <p role="status">{statusText[status]}</p>
    </main>
  );
}
