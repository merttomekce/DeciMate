import type { ModelInput, ModelRole, ModelStatus } from "./agentModel";
import type { Research } from "./research";

type Session = { input: ModelInput; status: ModelStatus; deadline: number };
type Call = { system: string; prompt: string; max_tokens: number };
export type AgentStep = { name: string; status: string };
export type Progress = { current: string; steps: AgentStep[] };
export type ProgressHandler = (progress: Progress) => void;
type Step = { steps?: AgentStep[]; value?: unknown; call?: Call; reviews?: unknown[]; reviews_signature?: string | null; state_signature?: string | null; detail?: string };

// This module is scoped to one tab. Never serialize the session with research or listings.
const sessions: Partial<Record<ModelRole, Session>> = {};
let separate = false;

function active(role: ModelRole) {
  const current = sessions[role];
  if (current && current.deadline <= Date.now()) delete sessions[role];
  return sessions[role];
}


function endpoint(raw: string) {
  const url = new URL(raw);
  if (!["127.0.0.1", "localhost", "[::1]"].includes(url.hostname) || !["http:", "https:"].includes(url.protocol)
    || url.username || url.password || url.search || url.hash || !/^\/[\w/-]*$/.test(url.pathname)) {
    throw new Error("Use a loopback endpoint such as http://127.0.0.1:11434.");
  }
  const base = url.href.replace(/\/+$/, "");
  return base.endsWith("/v1") ? base : base + "/v1";
}

async function local(input: Extract<ModelInput, {mode: "local"}>, call?: Call, photo?: string, signal?: AbortSignal) {
  const headers: Record<string, string> = {};
  if (input.api_key) headers.Authorization = "Bearer " + input.api_key;
  if (call) headers["Content-Type"] = "application/json";
  const timeout = AbortSignal.timeout(call ? 120000 : 12000);
  const response = await fetch(endpoint(input.base_url) + (call ? "/chat/completions" : "/models"), {
    method: call ? "POST" : "GET", headers, cache: "no-store", credentials: "omit", redirect: "error",
    referrerPolicy: "no-referrer", signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    body: call ? JSON.stringify({model: input.model, stream: false, max_tokens: call.max_tokens, messages: [
      {role: "system", content: call.system},
      {role: "user", content: photo ? [{type: "text", text: call.prompt},
        {type: "image_url", image_url: {url: "data:image/jpeg;base64," + photo}}] : call.prompt},
    ]}) : undefined,
  }).catch(() => {
    throw new Error("Cannot reach the local model. Allow local network access and enable CORS for " + location.origin + ".");
  });
  if (!response.ok) {
    if (photo && [400, 422].includes(response.status) &&
      /does not support (image|vision|multimodal)|image inputs? (is|are) not supported/i.test(await response.text())) {
      throw new Error("Image input unsupported.");
    }
    throw new Error("Local model request failed (" + response.status + "). Check the endpoint and key.");
  }
  const raw = await response.text();
  const data = JSON.parse(input.api_key ? raw.replaceAll(input.api_key, "[redacted]") : raw);
  if (!call) {
    const models = (data.data ?? []).flatMap((item: {id?: string; capabilities?: {vision?: boolean}}) =>
      typeof item.id === "string" && item.id ? [{id: item.id, label: item.id, image_input: item.capabilities?.vision}] : []);
    return {models, provider: null, needs_provider: false};
  }
  const text = data.choices?.[0]?.message?.content;
  if (typeof text !== "string" || !text.trim()) throw new Error("The local model returned no text.");
  return text;
}

async function readDiscovery(stream: ReadableStream<Uint8Array>, report: ProgressHandler): Promise<Step> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const {value, done} = await reader.read();
      if (done) throw new Error("Search stopped before the results arrived. Please retry.");
      buffer += decoder.decode(value, {stream: true});
      let end;
      while ((end = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, end).trim();
        buffer = buffer.slice(end + 1);
        if (!line) continue;
        const event = JSON.parse(line);
        if (event.detail) throw new Error(event.detail);
        if (event.result) return event.result;
        report({current: event.current, steps: event.steps});
      }
    }
  } finally {
    reader.releaseLock();
  }
}

async function send(body: object, signal?: AbortSignal, report?: ProgressHandler): Promise<Step> {
  const response = await fetch("/api/hosted", {
    method: "POST", headers: {"Content-Type": "application/json", "X-Decimate-Client": "workspace",
      Accept: report ? "application/x-ndjson" : "application/json"},
    redirect: "error", cache: "no-store", body: JSON.stringify(body), signal,
  });
  if (report && response.ok && response.body && response.headers.get("content-type")?.includes("application/x-ndjson")) {
    return readDiscovery(response.body, report);
  }
  const answer = await response.json().catch(() => null);
  if (!response.ok || !answer) throw new Error(answer?.detail || "Model request failed. Try again.");
  return answer;
}

async function run(input: ModelInput, action: string, payload: Record<string, unknown>, signal?: AbortSignal,
  research?: Research, reviews?: unknown[], session?: Session, reviewsSignature?: string | null,
  stateSignature?: string | null, report?: ProgressHandler) {
  const photo = typeof payload.photo === "string" ? payload.photo : undefined;
  const answers: string[] = [];
  let steps: AgentStep[] = [];
  const stream = report && ((progress: Progress) => {
    steps = progress.steps;
    report(progress);
  });
  for (;;) {
    if (session && (session.deadline <= Date.now() || !Object.values(sessions).includes(session))) {
      throw new Error("The model session ended. Reconnect in Settings.");
    }
    const step = await send({action, research, reviews, reviews_signature: reviewsSignature,
      state_signature: stateSignature, answers,
      payload: photo && input.mode === "local" ? {} : payload,
      cloud: input.mode === "cloud" ? input : undefined}, signal, stream);
    if (!step.call) return step;
    if (action === "needs-reply" && step.reviews && step.reviews_signature) {
      reviews = step.reviews;
      reviewsSignature = step.reviews_signature;
    }
    if (input.mode !== "local" || answers.length >= 24) throw new Error("The model call limit was reached.");
    report?.({current: "Waiting for your local model", steps});
    const reply = await local(input, step.call, photo, signal);
    if (typeof reply !== "string") throw new Error("No completion returned.");
    answers.push(reply);
  }
}

function parsed(text: unknown) {
  try { return JSON.parse(String(text)); } catch { return null; }
}

export async function modelRequest(url: URL, options: RequestInit) {
  const role = url.searchParams.get("role") === "vision" ? "vision" : "primary";
  const signal = options.signal ?? undefined;
  const current = active(role);
  const session = "/api/agent-model/session";
  if (options.method === "DELETE") {
    delete sessions[role];
    if (role === "vision") separate = false;
    return Response.json({connected: false, selected: false});
  }
  if (!options.method || options.method === "GET") {
    return Response.json(current?.status ?? {connected: false, selected: role === "vision" && separate});
  }
  if (url.pathname.endsWith("/models") || url.pathname === session) {
    const input: ModelInput = JSON.parse(String(options.body));
    if (input.mode === "local") {
      input.base_url = endpoint(input.base_url);
      if (current?.input.mode === "local" && current.input.base_url === input.base_url) input.api_key ||= current.input.api_key;
    }
    if (input.mode === "cloud" && current?.input.mode === "cloud" && input.provider === current.input.provider) {
      input.api_key ||= current.input.api_key;
    }
    if (url.pathname.endsWith("/models")) {
      return Response.json(input.mode === "local" ? await local(input, undefined, undefined, signal)
        : (await send({action: "catalog", cloud: input}, signal)).value);
    }
    const result = await run(input, "test", {}, signal);
    const deadline = Date.now() + 1800000;
    const status: ModelStatus = {connected: true, selected: true, connection_id: crypto.randomUUID(),
      expires_at: new Date(deadline).toISOString(), mode: input.mode, model: input.model, has_api_key: !!input.api_key,
      provider: input.mode === "cloud" ? input.provider : null, image_checked: false, image_support: "unknown",
      json_verified: parsed(result.value)?.status === "OK"};
    sessions[role] = {input, status, deadline};
    if (role === "vision") separate = true;
    window.setTimeout(() => active(role), 1800100);
    return Response.json(status);
  }
  if (!current) throw new Error("Reconnect in Model settings.");
  const {status, input} = current;
  if (url.pathname.endsWith("/test")) {
    const result = await run(input, "test", {}, signal);
    status.json_verified = parsed(result.value)?.status === "OK";
  } else if (url.pathname.endsWith("/vision")) {
    if (status.connection_id !== url.searchParams.get("connection_id")) throw new Error("Model changed.");
    if (status.image_checked && url.searchParams.get("force") !== "true") return Response.json(status);
    status.image_support = "unknown";
    const {photo, expected} = (await send({action: "challenge"}, signal)).value as {photo: string; expected: string[]};
    try {
      const objects = parsed((await run(input, "vision", {photo}, signal, undefined, undefined, current)).value)?.objects;
      if (Array.isArray(objects) && objects.length === 3 && objects.every((s, i) =>
        typeof s === "string" && s.trim().toLowerCase() === expected[i])) {
        status.image_support = "supported";
        status.json_verified = true;
      }
    } catch (error) {
      if (error instanceof Error && error.message === "Image input unsupported.") status.image_support = "unsupported";
    }
    status.image_checked = true;
  }
  if (current !== active(role)) throw new Error("Connection changed. Check the model again.");
  return Response.json(status);
}

export async function photoRequest(url: URL, options: RequestInit) {
  const session = active(separate ? "vision" : "primary");
  if (!session || session.status.image_support !== "supported" ||
    url.searchParams.get("connection_id") !== session.status.connection_id) throw new Error("Check your vision model in Settings.");
  const result = await run(session.input, "photo", JSON.parse(String(options.body)), options.signal ?? undefined,
    undefined, undefined, session);
  return Response.json(result.value);
}

export async function agentRequest(action: string, options: RequestInit, state?: Research,
  reviews?: unknown[], reviewsSignature?: string | null, stateSignature?: string | null, report?: ProgressHandler) {
  const session = active("primary");
  if (!session) throw new Error("Reconnect the primary model in Settings.");
  return run(session.input, action, options.body ? JSON.parse(String(options.body)) : {}, options.signal ?? undefined,
    state, reviews, session, reviewsSignature, stateSignature, report);
}
