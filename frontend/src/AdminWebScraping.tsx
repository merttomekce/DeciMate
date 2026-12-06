import { FormEvent, useCallback, useEffect, useState } from "react";

import { adminDateFormat, adminError, adminRequest } from "./adminApi";

type SourceConfigRecord = {
  id: string;
  key: string;
  name: string;
  base_url: string;
  adapter: string;
  enabled: boolean;
  categories: string[];
  access_method: string;
  config: Record<string, unknown>;
  notes: string;
  is_default: boolean;
  availability: string;
  availability_detail: string;
  blocked_until: string | null;
  last_success_at: string | null;
  last_attempt_at: string | null;
  last_error: string | null;
  consecutive_failures: number;
  last_test_at: string | null;
  last_test_ok: boolean | null;
  last_test_report: Record<string, unknown> | null;
};

type AdapterMetadata = {
  key: string;
  name: string;
  description: string;
  access_method: string;
  supports_categories: boolean;
  supports_keyword_search: boolean;
  requires_credentials: boolean;
};

type ScrapeJobRow = {
  id: string;
  research_id: string;
  category: string;
  status: string;
  progress_message: string;
  queries: string[];
  sources_planned: unknown[];
  sources_skipped: unknown[];
  candidates_created: number;
  candidates_updated: number;
  conflicts_flagged: number;
  error: string | null;
  started_at: string;
  finished_at: string | null;
};

type ScrapeRunRow = {
  id: string;
  job_id: string;
  research_id: string;
  source_id: string;
  source_key: string;
  purpose: string;
  status: string;
  method: string;
  requests_made: number;
  products_discovered: number;
  products_extracted: number;
  extraction_failures: number;
  validation_summary: Record<string, unknown>;
  detail: Record<string, unknown>;
  error: string | null;
  started_at: string;
  finished_at: string | null;
};

type AgentEventRow = {
  id: string;
  job_id: string;
  research_id: string;
  seq: number;
  step: string;
  agent_name: string;
  parent_step: string | null;
  status: string;
  input_data: Record<string, unknown>;
  output_data: Record<string, unknown>;
  tools_called: unknown[];
  sources_retrieved: unknown[];
  validation: Record<string, unknown>;
  error: string | null;
  started_at: string;
  finished_at: string | null;
  duration_ms: number | null;
};

function availabilityStateClass(availability: string): string {
  if (availability === "operational") return "state active";
  if (availability === "untested" || availability === "credentials_required") return "state pending";
  return "state eliminated";
}

function executionStateClass(status: string): string {
  if (status === "completed" || status === "operational") return "state active";
  if (status === "running" || status === "queued" || status === "skipped") return "state pending";
  return "state eliminated";
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "Never";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return adminDateFormat.format(parsed);
}

function parseCategories(raw: string): string[] {
  return raw
    .split(",")
    .map((item) => item.trim().toLowerCase())
    .filter(Boolean);
}

export function AdminWebScraping() {
  const [sources, setSources] = useState<SourceConfigRecord[]>([]);
  const [adapters, setAdapters] = useState<AdapterMetadata[]>([]);
  const [jobs, setJobs] = useState<ScrapeJobRow[]>([]);
  const [runs, setRuns] = useState<ScrapeRunRow[]>([]);
  const [events, setEvents] = useState<AgentEventRow[]>([]);
  const [selectedRun, setSelectedRun] = useState<ScrapeRunRow | null>(null);

  const [loading, setLoading] = useState(true);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [newName, setNewName] = useState("");
  const [newBaseUrl, setNewBaseUrl] = useState("");
  const [newAdapter, setNewAdapter] = useState("generic");
  const [newCategories, setNewCategories] = useState("television,laptop,smartphone,headphones");
  const [newNotes, setNewNotes] = useState("");
  const [newEnabled, setNewEnabled] = useState(true);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editBaseUrl, setEditBaseUrl] = useState("");
  const [editAdapter, setEditAdapter] = useState("generic");
  const [editCategories, setEditCategories] = useState("");
  const [editNotes, setEditNotes] = useState("");

  const [testCategory, setTestCategory] = useState("television");
  const [filterResearchId, setFilterResearchId] = useState("");
  const [filterSourceId, setFilterSourceId] = useState("");
  const [filterJobId, setFilterJobId] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const execParams = new URLSearchParams();
      if (filterResearchId.trim()) execParams.set("research_id", filterResearchId.trim());
      if (filterSourceId.trim()) execParams.set("source_id", filterSourceId.trim());
      const eventParams = new URLSearchParams();
      if (filterResearchId.trim()) eventParams.set("research_id", filterResearchId.trim());
      if (filterJobId.trim()) eventParams.set("job_id", filterJobId.trim());

      const execQuery = execParams.toString() ? `?${execParams.toString()}` : "";
      const eventQuery = eventParams.toString() ? `?${eventParams.toString()}` : "";

      const [sourcesRes, execRes, eventsRes] = await Promise.all([
        adminRequest<{ sources: SourceConfigRecord[]; adapters: AdapterMetadata[] }>("scraping/sources"),
        adminRequest<{ jobs: ScrapeJobRow[]; runs: ScrapeRunRow[] }>(`scraping/executions${execQuery}`),
        adminRequest<{ events: AgentEventRow[] }>(`scraping/agent-events${eventQuery}`),
      ]);
      setSources(sourcesRes.sources);
      setAdapters(sourcesRes.adapters);
      setJobs(execRes.jobs);
      setRuns(execRes.runs);
      setEvents(eventsRes.events);
    } catch (err) {
      setError(adminError(err));
    } finally {
      setLoading(false);
    }
  }, [filterResearchId, filterSourceId, filterJobId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function handleAddSource(event: FormEvent) {
    event.preventDefault();
    setBusyKey("add-source");
    setError(null);
    setNotice(null);
    try {
      const created = await adminRequest<SourceConfigRecord>("scraping/sources", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: newName.trim(),
          base_url: newBaseUrl.trim(),
          adapter: newAdapter,
          categories: parseCategories(newCategories),
          notes: newNotes.trim(),
          enabled: newEnabled,
        }),
      });
      setNewName("");
      setNewBaseUrl("");
      setNewNotes("");
      setNotice(`Added source "${created.name}". Run Test Availability before relying on it.`);
      await loadAll();
    } catch (err) {
      setError(adminError(err));
    } finally {
      setBusyKey(null);
    }
  }

  function startEdit(src: SourceConfigRecord) {
    setEditingId(src.id);
    setEditName(src.name);
    setEditBaseUrl(src.base_url);
    setEditAdapter(src.adapter);
    setEditCategories(src.categories.join(", "));
    setEditNotes(src.notes);
  }

  async function handleSaveEdit(sourceId: string) {
    setBusyKey(`edit-${sourceId}`);
    setError(null);
    setNotice(null);
    try {
      await adminRequest<SourceConfigRecord>(`scraping/sources/${encodeURIComponent(sourceId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: editName.trim(),
          base_url: editBaseUrl.trim(),
          adapter: editAdapter,
          categories: parseCategories(editCategories),
          notes: editNotes.trim(),
        }),
      });
      setEditingId(null);
      setNotice("Source configuration updated.");
      await loadAll();
    } catch (err) {
      setError(adminError(err));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleToggleEnabled(src: SourceConfigRecord) {
    setBusyKey(`toggle-${src.id}`);
    setError(null);
    setNotice(null);
    try {
      await adminRequest<SourceConfigRecord>(`scraping/sources/${encodeURIComponent(src.id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: !src.enabled }),
      });
      await loadAll();
    } catch (err) {
      setError(adminError(err));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleClearCooldown(src: SourceConfigRecord) {
    setBusyKey(`cooldown-${src.id}`);
    setError(null);
    setNotice(null);
    try {
      await adminRequest<SourceConfigRecord>(`scraping/sources/${encodeURIComponent(src.id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ clear_cooldown: true }),
      });
      setNotice(`Cleared cooldown for "${src.name}".`);
      await loadAll();
    } catch (err) {
      setError(adminError(err));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleTestSource(src: SourceConfigRecord) {
    setBusyKey(`test-${src.id}`);
    setError(null);
    setNotice(null);
    try {
      const result = await adminRequest<{ source: SourceConfigRecord; report: Record<string, unknown> }>(
        `scraping/sources/${encodeURIComponent(src.id)}/test`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ category: testCategory.trim() || "television" }),
        },
      );
      setNotice(
        `Tested "${src.name}": status=${result.source.availability} (${result.source.availability_detail || "completed"}).`,
      );
      await loadAll();
    } catch (err) {
      setError(adminError(err));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleInspectRun(runId: string) {
    setBusyKey(`run-${runId}`);
    setError(null);
    try {
      const detail = await adminRequest<ScrapeRunRow>(`scraping/executions/${encodeURIComponent(runId)}`);
      setSelectedRun(detail);
    } catch (err) {
      setError(adminError(err));
    } finally {
      setBusyKey(null);
    }
  }

  return (
    <div className="admin-scraping">
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && <p className="notice">{notice}</p>}

      <section className="panel admin-section" aria-labelledby="scraping-sources-heading">
        <div className="section-head">
          <div>
            <h2 id="scraping-sources-heading">Configured Website Sources</h2>
            <p className="muted">
              Manage allowed product discovery sources, check availability against robots/rate policies, and register new
              adapters.
            </p>
          </div>
          <div className="actions">
            <label>
              <span className="muted">Test category </span>
              <input
                type="text"
                value={testCategory}
                onChange={(e) => setTestCategory(e.target.value)}
                aria-label="Test category"
              />
            </label>
            <button type="button" onClick={() => void loadAll()} disabled={loading}>
              Refresh
            </button>
          </div>
        </div>

        <ul className="admin-list">
          {sources.map((src) => {
            const report = src.last_test_report as
              | {
                  listings_found?: number;
                  http_status?: number;
                  error?: string;
                  sample_products?: { name: string; price?: number | null; url?: string }[];
                }
              | null;
            return (
              <li key={src.id} className="admin-item">
                <div className="section-head">
                  <div>
                    <strong>{src.name}</strong>{" "}
                    <span className="muted">
                      ({src.key} · adapter: {src.adapter} · {src.access_method})
                    </span>
                    <div className="muted">
                      <a href={src.base_url} target="_blank" rel="noreferrer">
                        {src.base_url}
                      </a>
                      {src.categories.length > 0 && ` · Categories: ${src.categories.join(", ")}`}
                    </div>
                  </div>
                  <div className="actions">
                    <span className={src.enabled ? "state active" : "state pending"}>
                      {src.enabled ? "Enabled" : "Disabled"}
                    </span>
                    <span className={availabilityStateClass(src.availability)}>{src.availability}</span>
                  </div>
                </div>

                {src.availability_detail && <p className="muted">{src.availability_detail}</p>}
                <p className="muted">
                  Last success: {formatDate(src.last_success_at)} · Last test: {formatDate(src.last_test_at)} · Failures:{" "}
                  {src.consecutive_failures}
                  {src.blocked_until ? ` · Cooldown until: ${formatDate(src.blocked_until)}` : ""}
                </p>
                {src.last_error && (
                  <p className="error" role="status">
                    Last error: {src.last_error}
                  </p>
                )}
                {src.notes && <p className="muted">Notes: {src.notes}</p>}

                {report && (
                  <details>
                    <summary>
                      Last test report (HTTP {report.http_status ?? "—"}, listings: {report.listings_found ?? 0})
                    </summary>
                    {report.error && <p className="error">{report.error}</p>}
                    {report.sample_products && report.sample_products.length > 0 && (
                      <ul>
                        {report.sample_products.map((item, idx) => (
                          <li key={idx}>
                            {item.name} {item.price ? `· ${item.price} TRY` : ""}
                            {item.url && (
                              <>
                                {" "}
                                (
                                <a href={item.url} target="_blank" rel="noreferrer">
                                  link
                                </a>
                                )
                              </>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                  </details>
                )}

                {editingId === src.id ? (
                  <div className="pending-evidence-form">
                    <div className="pending-evidence-grid">
                      <label>
                        Name
                        <input value={editName} onChange={(e) => setEditName(e.target.value)} />
                      </label>
                      <label>
                        Base URL
                        <input value={editBaseUrl} onChange={(e) => setEditBaseUrl(e.target.value)} />
                      </label>
                      <label>
                        Adapter
                        <select value={editAdapter} onChange={(e) => setEditAdapter(e.target.value)}>
                          {adapters.map((a) => (
                            <option key={a.key} value={a.key}>
                              {a.name} ({a.key})
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Categories (comma-separated)
                        <input value={editCategories} onChange={(e) => setEditCategories(e.target.value)} />
                      </label>
                      <label>
                        Notes
                        <input value={editNotes} onChange={(e) => setEditNotes(e.target.value)} />
                      </label>
                    </div>
                    <div className="actions">
                      <button
                        type="button"
                        className="primary"
                        disabled={busyKey === `edit-${src.id}`}
                        onClick={() => void handleSaveEdit(src.id)}
                      >
                        Save
                      </button>
                      <button type="button" onClick={() => setEditingId(null)}>
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="actions">
                    <button
                      type="button"
                      disabled={busyKey === `test-${src.id}`}
                      onClick={() => void handleTestSource(src)}
                    >
                      {busyKey === `test-${src.id}` ? "Testing…" : "Test Availability"}
                    </button>
                    <button
                      type="button"
                      disabled={busyKey === `toggle-${src.id}`}
                      onClick={() => void handleToggleEnabled(src)}
                    >
                      {src.enabled ? "Disable" : "Enable"}
                    </button>
                    <button type="button" onClick={() => startEdit(src)}>
                      Edit
                    </button>
                    {src.blocked_until && (
                      <button
                        type="button"
                        disabled={busyKey === `cooldown-${src.id}`}
                        onClick={() => void handleClearCooldown(src)}
                      >
                        Clear cooldown
                      </button>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>

        <form className="pending-evidence-form" onSubmit={handleAddSource}>
          <h3>Add Website Source</h3>
          <div className="pending-evidence-grid">
            <label>
              Name
              <input
                required
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g., Hepsiburada"
              />
            </label>
            <label>
              Base URL (public http/https)
              <input
                required
                type="url"
                value={newBaseUrl}
                onChange={(e) => setNewBaseUrl(e.target.value)}
                placeholder="https://example.com"
              />
            </label>
            <label>
              Adapter
              <select value={newAdapter} onChange={(e) => setNewAdapter(e.target.value)}>
                {adapters.map((a) => (
                  <option key={a.key} value={a.key}>
                    {a.name} ({a.key})
                  </option>
                ))}
              </select>
            </label>
            <label>
              Categories (comma-separated)
              <input value={newCategories} onChange={(e) => setNewCategories(e.target.value)} />
            </label>
            <label>
              Notes
              <input
                value={newNotes}
                onChange={(e) => setNewNotes(e.target.value)}
                placeholder="Access method / crawl notes"
              />
            </label>
            <label className="compare-diff-toggle">
              <input type="checkbox" checked={newEnabled} onChange={(e) => setNewEnabled(e.target.checked)} />
              Enabled
            </label>
          </div>
          <div className="actions">
            <button type="submit" className="primary" disabled={busyKey === "add-source"}>
              {busyKey === "add-source" ? "Adding…" : "Add source"}
            </button>
          </div>
        </form>
      </section>

      <section className="panel admin-section" aria-labelledby="scraping-executions-heading">
        <div className="section-head">
          <div>
            <h2 id="scraping-executions-heading">Scraping Executions & Discovery Jobs</h2>
            <p className="muted">
              Track automated discovery runs, extracted product counts, conflicts, and per-source failures.
            </p>
          </div>
        </div>

        <div className="admin-filters">
          <div className="admin-filter-field">
            <label htmlFor="scrape-filter-research">Research ID</label>
            <input
              id="scrape-filter-research"
              value={filterResearchId}
              onChange={(e) => setFilterResearchId(e.target.value)}
              placeholder="Optional research UUID"
            />
          </div>
          <div className="admin-filter-field">
            <label htmlFor="scrape-filter-source">Source</label>
            <select
              id="scrape-filter-source"
              value={filterSourceId}
              onChange={(e) => setFilterSourceId(e.target.value)}
            >
              <option value="">All sources</option>
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.key})
                </option>
              ))}
            </select>
          </div>
          <div className="admin-filter-field">
            <label htmlFor="scrape-filter-job">Job ID (for trace)</label>
            <input
              id="scrape-filter-job"
              value={filterJobId}
              onChange={(e) => setFilterJobId(e.target.value)}
              placeholder="Optional job UUID"
            />
          </div>
        </div>

        <h3>Recent Jobs ({jobs.length})</h3>
        {jobs.length === 0 ? (
          <p className="empty">No discovery jobs recorded for the selected filters.</p>
        ) : (
          <ul className="admin-list">
            {jobs.map((job) => (
              <li key={job.id} className="admin-item">
                <div className="section-head">
                  <div>
                    <strong>{job.category}</strong> · <span className="muted">Job {job.id}</span> ·{" "}
                    <span className="muted">Research {job.research_id}</span>
                  </div>
                  <span className={executionStateClass(job.status)}>{job.status}</span>
                </div>
                <p className="muted">
                  {job.progress_message} · Queries: {job.queries.join(", ") || "—"} · Created: {job.candidates_created}{" "}
                  · Updated: {job.candidates_updated} · Conflicts: {job.conflicts_flagged}
                </p>
                <p className="muted">
                  Started: {formatDate(job.started_at)} · Finished: {formatDate(job.finished_at)}
                </p>
                {job.error && <p className="error">{job.error}</p>}
                <div className="actions">
                  <button type="button" onClick={() => setFilterJobId(job.id)}>
                    Filter traces to this job
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}

        <h3>Recent Source Runs ({runs.length})</h3>
        {runs.length === 0 ? (
          <p className="empty">No source runs recorded yet.</p>
        ) : (
          <ul className="admin-list">
            {runs.map((run) => (
              <li key={run.id} className="admin-item">
                <div className="section-head">
                  <div>
                    <strong>{run.source_key}</strong> ({run.purpose}) · <span className="muted">{run.method}</span>
                  </div>
                  <span className={executionStateClass(run.status)}>{run.status}</span>
                </div>
                <p className="muted">
                  Requests: {run.requests_made} · Discovered: {run.products_discovered} · Extracted:{" "}
                  {run.products_extracted} · Extraction failures: {run.extraction_failures}
                </p>
                {run.error && <p className="error">{run.error}</p>}
                <div className="actions">
                  <button
                    type="button"
                    disabled={busyKey === `run-${run.id}`}
                    onClick={() => void handleInspectRun(run.id)}
                  >
                    Inspect run
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}

        {selectedRun && (
          <div className="pending-inspector">
            <div className="section-head">
              <strong>
                Run detail: {selectedRun.source_key} ({selectedRun.id})
              </strong>
              <button type="button" onClick={() => setSelectedRun(null)}>
                Close
              </button>
            </div>
            <pre className="admin-json-preview">{JSON.stringify(selectedRun, null, 2)}</pre>
          </div>
        )}
      </section>

      <section className="panel admin-section" aria-labelledby="agent-events-heading">
        <div className="section-head">
          <div>
            <h2 id="agent-events-heading">Agent Execution Trace Events ({events.length})</h2>
            <p className="muted">
              Structured step-level execution traces covering query generation, scraping tools, validation, and rule
              evaluation (internal prompts and private user messages excluded).
            </p>
          </div>
        </div>
        {events.length === 0 ? (
          <p className="empty">No agent events match the current filter.</p>
        ) : (
          <ul className="admin-list">
            {events.map((ev) => (
              <li key={ev.id} className="admin-item">
                <div className="section-head">
                  <div>
                    <strong>
                      #{ev.seq} {ev.step}
                    </strong>{" "}
                    · <span className="muted">{ev.agent_name}</span>
                    {ev.duration_ms !== null && <span className="muted"> · {ev.duration_ms} ms</span>}
                  </div>
                  <span className={executionStateClass(ev.status)}>{ev.status}</span>
                </div>
                <p className="muted">
                  Research {ev.research_id} · Job {ev.job_id} · Started {formatDate(ev.started_at)}
                </p>
                {ev.error && <p className="error">{ev.error}</p>}
                <details>
                  <summary>Trace payload (inputs, outputs, tools, validation)</summary>
                  <pre className="admin-json-preview">
                    {JSON.stringify(
                      {
                        input_data: ev.input_data,
                        output_data: ev.output_data,
                        tools_called: ev.tools_called,
                        sources_retrieved: ev.sources_retrieved,
                        validation: ev.validation,
                      },
                      null,
                      2,
                    )}
                  </pre>
                </details>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
