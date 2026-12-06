import { WorkspaceSelect } from "./WorkspaceSelect";
import { useEffect, useState } from "react";

import { adminDateFormat, adminError, adminRequest } from "./adminApi";

type Area = "account" | "research" | "model" | "admin";
type Outcome = "ok" | "rejected" | "error";
type LoggedHttpRequest = {
  method: string;
  url: string;
  headers: Record<string, string>;
  body?: unknown;
};
type Event = {
  id: number; at: string; area: Area; action: string; outcome: Outcome;
  status: number; duration_ms: number | null; actor_id: string | null; target_id: string | null;
  http_request?: LoggedHttpRequest | null;
};
type Page = { events: Event[]; next_before: number | null };
export type ActivityScope = { id: string; label: string; filter: "subject" | "target" };

const areas = { account: "Accounts", research: "Research", model: "Models", admin: "Administration" };
const outcomes = { ok: "Succeeded", rejected: "Rejected", error: "Failed" };

function formatHttpRequest(req: LoggedHttpRequest): string {
  const lines = [`${req.method} ${req.url}`];
  for (const [k, v] of Object.entries(req.headers ?? {})) {
    lines.push(`${k}: ${v}`);
  }
  if (req.body !== undefined && req.body !== null) {
    lines.push("", typeof req.body === "string" ? req.body : JSON.stringify(req.body, null, 2));
  }
  return lines.join("\n");
}

function exportEvents(events: Event[]) {
  const rows = [
    ["ID", "Time (UTC)", "Area", "Action", "Outcome", "HTTP status", "Duration (ms)", "Actor ID", "Target ID", "HTTP request"],
    ...events.map((event) => [
      event.id, new Date(event.at).toISOString(), event.area, event.action, event.outcome, event.status,
      event.duration_ms ?? "", event.actor_id ?? "", event.target_id ?? "",
      event.http_request ? `${event.http_request.method} ${event.http_request.url}` : "",
    ]),
  ];
  const csv = rows.map((row) => row.map((field) => '"' + String(field).replaceAll('"', '""') + '"').join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "decimate-activity.csv";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function AdminActivity({ scope, onClearScope }: { scope: ActivityScope | null; onClearScope: () => void }) {
  const [area, setArea] = useState<Area | "">("");
  const [outcome, setOutcome] = useState<Outcome | "">("");
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const params = new URLSearchParams();
  if (area) params.set("area", area);
  if (outcome) params.set("outcome", outcome);
  if (scope) params.set(scope.filter, scope.id);
  const query = params.toString();

  useEffect(() => {
    const controller = new AbortController();
    setPage(null);
    setError("");
    void adminRequest<Page>("activity?" + query, { signal: controller.signal })
      .then((result) => { if (!controller.signal.aborted) setPage(result); })
      .catch((problem) => { if (!controller.signal.aborted) setError(adminError(problem)); });
    return () => controller.abort();
  }, [query, refresh]);

  async function more(before: number) {
    setLoading(true);
    setError("");
    try {
      const next = await adminRequest<Page>("activity?" + query + (query ? "&" : "") + "before=" + before);
      setPage((previous) => previous && ({ ...next, events: [...previous.events, ...next.events] }));
    } catch (problem) {
      setError(adminError(problem));
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="panel admin-section admin-activity" aria-labelledby="admin-activity">
      <div className="section-head"><div><h2 id="admin-activity">Activity log</h2>
        <p className="muted">Operation outcomes from the last 30 days. Times are shown in your local timezone.</p></div>
        <button type="button" disabled={!page?.events.length || loading} onClick={() => page && exportEvents(page.events)}>Export shown events</button>
      </div>
      <div className="admin-filters">
        <div className="admin-filter-field"><label htmlFor="activity-area">Area</label>
        <WorkspaceSelect id="activity-area" value={area} disabled={loading} onValueChange={(value) => setArea(value as Area | "")}>
          <option value="">All areas</option>
          {Object.entries(areas).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </WorkspaceSelect></div>
        <div className="admin-filter-field"><label htmlFor="activity-outcome">Outcome</label>
        <WorkspaceSelect id="activity-outcome" value={outcome} disabled={loading} onValueChange={(value) => setOutcome(value as Outcome | "")}>
          <option value="">All outcomes</option>
          {Object.entries(outcomes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </WorkspaceSelect></div>
        <button type="button" disabled={loading} onClick={() => setRefresh((value) => value + 1)}>Refresh log</button>
      </div>
      {scope && <div className="shortlist-callout"><span>{scope.label}</span><button disabled={loading} onClick={onClearScope}>Clear scope</button></div>}
      {error && <p className="error" role="alert">{error}</p>}
      {!page && !error && <p role="status">Loading activity…</p>}
      {page && !page.events.length && <p className="empty">No events match these filters.</p>}
      {page && page.events.length > 0 && <ul className="admin-list admin-event-list">
        {page.events.map((event) => <li key={event.id}>
          <div><strong>{event.action}</strong>
            <p className="muted">{areas[event.area]} · {adminDateFormat.format(new Date(event.at))}</p>
            {(event.actor_id || event.target_id) && <details className="admin-event-ids">
              <summary>Identifiers</summary>
              <dl><div><dt>Actor</dt><dd>{event.actor_id ?? "Unavailable"}</dd></div>
                <div><dt>Target</dt><dd>{event.target_id ?? "Unavailable"}</dd></div></dl>
            </details>}
            {event.http_request && <details className="admin-event-http">
              <summary>HTTP request · <code>{event.http_request.method} {event.http_request.url}</code></summary>
              <pre className="admin-json-preview">{formatHttpRequest(event.http_request)}</pre>
            </details>}
          </div>
          <div className="admin-event-result">
            <span className={"state " + { ok: "active", rejected: "pending", error: "eliminated" }[event.outcome]}>
              {outcomes[event.outcome]}
            </span>
            <small className="muted">HTTP {event.status}{event.duration_ms !== null && " · " + event.duration_ms + " ms"}</small>
          </div>
        </li>)}
      </ul>}
      {page?.next_before != null && <button type="button" disabled={loading}
        onClick={() => page.next_before !== null && void more(page.next_before)}>{loading ? "Loading…" : "Older events"}</button>}
    </section>
  );
}
