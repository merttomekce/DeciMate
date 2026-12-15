import { spawn } from "node:child_process";
import { resolve } from "node:path";
import { setTimeout as wait } from "node:timers/promises";
import { createServer } from "vite";

const backend = resolve(import.meta.dirname, "../../backend");
const python = resolve(backend, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const api = spawn(python, ["-m", "uvicorn", "decimate_api.main:app", "--host", "127.0.0.1", "--port", "8000"], {
  cwd: backend, stdio: "inherit", windowsHide: true,
});

let web;
const shutdown = new AbortController();
async function stop(code) {
  if (shutdown.signal.aborted) return;
  shutdown.abort();
  process.exitCode = code;
  if (api.pid && api.exitCode === null) api.kill();
  await web?.close();
}
process.once("SIGINT", () => stop(0));
process.once("SIGTERM", () => stop(0));
api.on("error", error => {
  console.error("Cannot start the API. Run uv sync --directory backend --locked from the project root.", error);
  void stop(1);
});
api.once("exit", code => stop(code ?? 1));

async function start() {
  // Wait for FastAPI before checking the browser-facing proxy.
  const deadline = Date.now() + 60000;
  while (true) {
    const response = await fetch("http://127.0.0.1:8000/api/health", { signal: AbortSignal.timeout(1500) })
      .catch(() => null);
    if (response?.ok && (await response.json()).status === "ok") break;
    if (Date.now() > deadline) throw new Error("DeciMate API did not start within 60 seconds.");
    await wait(250, undefined, { signal: shutdown.signal });
  }

  if (shutdown.signal.aborted) return;
  web = await createServer();
  if (shutdown.signal.aborted) return web.close();
  await web.listen();
  const url = web.resolvedUrls.local[0];
  const health = await fetch(new URL("/api/health", url));
  if (!health.ok || (await health.json()).status !== "ok") throw new Error("Vite cannot reach DeciMate API.");
  web.printUrls();
  web.openBrowser();
}

start().catch(error => {
  if (shutdown.signal.aborted) return;
  console.error(error);
  return stop(1);
});
