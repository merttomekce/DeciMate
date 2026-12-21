/// <reference types="vite/client" />
import { type ProgressHandler, agentRequest, hasPrimary, modelRequest, photoRequest } from "./hostedModels";
import type { Research } from "./research";
import type { Listing } from "./SecondhandPage";

export const demo = import.meta.env.MODE === "demo";
const prefix = "decimate.demo.v1.";

function read<T>(key: string, initial: T): T {
  const value = localStorage.getItem(prefix + key);
  return value ? JSON.parse(value) : initial;
}

function save(key: string, value: unknown) {
  try {
    localStorage.setItem(prefix + key, JSON.stringify(value));
  } catch {
    throw new Error("Browser storage is full or disabled. Free some space or choose a smaller photo.");
  }
}

const examples: Listing[] = [
  { id: "sample-air", title: "Aster Air 14", price: 18500, condition: "Good", brand: "Aster", model_code: "Air 14",
    category: "laptop", attributes: [{name: "Memory", value: "16 GB"}], description: "Small marks on the lid.",
    published: "2026-12-10", mine: false },
  { id: "sample-pro", title: "Aster Pro 15", price: 24800, condition: "Like new", brand: "Aster", model_code: "Pro 15",
    category: "laptop", attributes: [{name: "Memory", value: "32 GB"}], description: "Includes the original charger.",
    published: "2026-12-12", mine: false },
  { id: "sample-tv", title: "Vista 55", price: 16900, condition: "Fair", brand: "Vista", model_code: "V55",
    category: "television", attributes: [{name: "Screen", value: "55 inches"}], description: "Includes the stand.",
    published: "2026-12-11", mine: false },
];

function listings(url: URL, options: RequestInit) {
  const [, , , id, section, action] = url.pathname.split("/");
  const query = url.searchParams;
  const own = read<Listing[]>("offers", []);
  const all = [...own, ...examples];
  const library = read<{saved: string[]; recent: string[]}>("library", {saved: [], recent: []});
  if (id === "library") {
    const items = (ids: string[]) => ids.map(key => all.find(item => item.id === key)).filter(Boolean);
    return Response.json({saved: items(library.saved), recent: items(library.recent)});
  }
  if (section === "library" || options.method === "DELETE") {
    if (action === "view") library.recent = [id, ...library.recent.filter(key => key !== id)].slice(0, 24);
    else library.saved = library.saved.filter(key => key !== id);
    if (action === "save") library.saved.unshift(id);
    if (options.method === "DELETE") {
      save("offers", own.filter(item => item.id !== id));
      library.recent = library.recent.filter(key => key !== id);
    }
    save("library", library);
    return new Response(null, {status: 204});
  }
  if (options.method === "POST") {
    const {offer, photo} = JSON.parse(String(options.body));
    const key = crypto.randomUUID();
    save("offers", [{...offer, id: key, photo, mine: true, published: new Date().toISOString()}, ...own]);
    return Response.json({id: key});
  }
  const items = all.filter(item => (!query.has("listing") || query.get("listing") === item.id)
    && (query.get("mine") !== "true" || item.mine) && (!query.has("category") || query.get("category") === item.category));
  const start = Number(query.get("offset"));
  return Response.json({items: items.slice(start, start + 24), more: items.length > start + 24});
}

async function demoFetch(path: string, options: RequestInit & {onActivity?: ProgressHandler} = {}) {
  const url = new URL(path, location.origin);
  const parts = url.pathname.split("/");
  const area = parts[2];
  if (area === "account") return Response.json({available: false, account: null});
  if (area === "agent-model" && parts[3] !== "research") return modelRequest(url, options);
  if (area === "listings") return parts[3] === "analyze" ? photoRequest(url, options) : listings(url, options);
  const [id, operation, target, command] = parts.slice(area === "agent-model" ? 4 : 3);
  type Saved = Research & { reviews?: unknown[]; reviews_signature?: string | null; state_signature?: string | null };
  const history = read<Saved[]>("history", []);
  const entry = history.find(item => item.id === id);
  const research = entry ? {...entry, agent_steps: undefined, activity: undefined, reviews: undefined, reviews_signature: undefined, state_signature: undefined} : undefined;
  // Older browser saves only have the final list, with no timestamps.
  const savedActivity = entry?.activity ?? (entry?.agent_steps?.length ? {
    steps: entry.agent_steps, current: "", started: 0, finished: 0,
  } : undefined);
  const started = Date.now();
  const persist = (next: Research, reviews = entry?.reviews, reviewsSignature = entry?.reviews_signature,
    stateSignature = entry?.state_signature) =>
    save("history", [{...next, reviews, reviews_signature: reviewsSignature, state_signature: stateSignature},
      ...read<Saved[]>("history", []).filter(item => item.id !== next.id)].slice(0, 20));
  if (area === "agent-model" || (operation === "discover" && research?.mode === "model")) {
    const action = operation ?? "draft";
    const result = await agentRequest(action, options, research, entry?.reviews, entry?.reviews_signature,
      entry?.state_signature, action === "discover" ? options.onActivity : undefined);
    if (action === "analysis") return Response.json(result.value);
    let next = result.value as Research;
    let nextStateSignature = result.state_signature;
    if (action === "discover") {
      const steps = result.steps ?? [];
      options.onActivity?.({steps: [...steps], current: "Reviewing product evidence"});
      try {
        const analysis = await agentRequest("analysis", {}, next, result.reviews, result.reviews_signature,
          result.state_signature);
        const {report, research: analyzed} = analysis.value as import("./agentModel").AgentAnalysisResult;
        next = analyzed;
        nextStateSignature = analysis.state_signature;
        steps.push(...report.specialists.map(({name, status}) => ({name, status})));
        if (report.status === "ready") steps.push({name: "Compatibility", status: "completed"},
          {name: "Decision support", status: "completed"});
      } catch {
        steps.push({name: "Analysis", status: "unavailable"});
      }
      next.activity = {steps, started, turn: next.needs_turns.length, finished: Date.now(), count: next.candidates.length,
        failed: next.discovery_status === "failed", current: ""};
    }
    next.activity ??= savedActivity;
    persist(next, result.reviews, result.reviews_signature, nextStateSignature);
    return Response.json(action === "discover" ? {job: {status: next.discovery_status}, research: next} : next);
  }
  if (options.method === "DELETE" && id && !operation) {
    if (!entry) return Response.json({detail: "Research session not found."}, {status: 404});
    save("history", history.filter(item => item.id !== id));
    return new Response(null, {status: 204});
  }
  if (!options.method || options.method === "GET") {
    if (!id) return Response.json(history.map(item => ({
      id: item.id, request: item.request, category: item.brief.category,
      shortlisted: item.candidates.filter(product => product.on_shortlist).length,
    })));
    if (!research) return Response.json({detail: "Search unavailable in this browser."}, {status: 404});
    if (!operation) return Response.json({...research, activity: savedActivity});
    if (operation === "discovery") return Response.json({job: null, research});
  }
  const action = !id ? "draft" : command ?? operation;
  if (!["draft", "needs-reply", "brief", "discover", "comparison", "decision", "selection", "result-source"].includes(action)) {
    return Response.json({detail: "Live evidence checks require the local app."}, {status: 400});
  }
  const result = await fetch("/api/demo", {
    method: "POST", signal: options.signal, headers: {"Content-Type": "application/json"},
    body: JSON.stringify({research, action, target, payload: options.body ? JSON.parse(String(options.body)) : null}),
  });
  if (!result.ok) return result;
  if (action === "comparison") {
    const comparison = await result.json();
    for (const candidate of comparison.candidates) {
      candidate.review_documents = hasPrimary() ? entry?.reviews?.filter(row => Array.isArray(row) && row[0] === candidate.id
        && typeof row[1] === "object" && row[1] !== null && (row[1] as {kind?: string}).kind === "review").length ?? 0 : 0;
    }
    return Response.json(comparison);
  }
  const next: Research = await result.json();
  next.activity = savedActivity;
  persist(next);
  return Response.json(action === "discover" ? {job: {status: "completed"}, research: next} : next);
}

export const apiFetch = demo ? demoFetch : fetch;
