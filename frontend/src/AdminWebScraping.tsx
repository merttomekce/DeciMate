import { WorkspaceSelect } from "./WorkspaceSelect";
import { FormEvent, useCallback, useEffect, useState } from "react";

import { adminDateFormat, adminError, adminRequest } from "./adminApi";
import { categories as categoryOptions } from "./research";

type SourceConfigRecord = {
  id: string;
  key: string;
  name: string;
  base_url: string;
  adapter: string;
  enabled: boolean;
  categories: string[];
  access_method: string;
  scraping_strategy?: string;
  config: Record<string, unknown>;
  notes: string;
  is_default: boolean;
  availability: string;
  availability_detail: string | null;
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
  default_strategy?: string;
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

type TestSampleProduct = {
  name: string;
  brand?: string | null;
  price?: number | null;
  url?: string;
  specs_count?: number;
};

type TestReportShape = {
  ok?: boolean;
  status?: string;
  robots_allowed?: boolean;
  url?: string;
  http_status?: number | null;
  listings_found?: number;
  error?: string | null;
  sample_products?: TestSampleProduct[];
};

type SourceTestState =
  | "idle"
  | "testing"
  | "successful"
  | "failed"
  | "temporarily_unavailable"
  | "access_restricted";

type SourceTestView = {
  state: SourceTestState;
  stateLabel: string;
  badgeClass: string;
  summary: string;
  httpStatus: number | null;
  listingsFound: number | null;
  testedUrl: string | null;
  errorText: string | null;
  samples: TestSampleProduct[];
};

function safeExternalUrl(raw?: string | null): string | null {
  if (!raw || typeof raw !== "string") return null;
  try {
    const parsed = new URL(raw);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.toString() : null;
  } catch {
    return null;
  }
}

function accessMethodLabel(method: string): string {
  return (
    {
      official_api: "Official API",
      html_public: "Public HTML",
      structured_html: "Structured HTML",
    }[method] ?? method
  );
}

function strategyLabel(strategy?: string): string {
  return (
    {
      general: "General Web Scraping",
      site_specific: "Site-Specific (Dynamic Filters)",
      official_api: "Official API",
    }[strategy ?? "general"] ?? (strategy || "General Web Scraping")
  );
}

function availabilityLabel(availability: string): string {
  return (
    {
      untested: "Untested",
      operational: "Operational",
      restricted: "Access restricted",
      temporarily_unavailable: "Temporarily unavailable",
      robots_blocked: "Robots blocked",
      credentials_required: "Credentials required",
      error: "Failed",
    }[availability] ?? availability
  );
}

function availabilityStateClass(availability: string): string {
  if (availability === "operational") return "state active";
  if (availability === "untested" || availability === "temporarily_unavailable") return "state pending";
  return "state eliminated";
}

function executionStateClass(status: string): string {
  if (status === "completed" || status === "operational" || status === "ok") return "state active";
  if (status === "running" || status === "queued" || status === "skipped" || status === "temporarily_unavailable") {
    return "state pending";
  }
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

function deriveTestView(src: SourceConfigRecord, isTesting: boolean, requestError?: string | null): SourceTestView {
  if (isTesting) {
    return {
      state: "testing",
      stateLabel: "Testing",
      badgeClass: "state pending",
      summary: "Running live availability and compliance check…",
      httpStatus: null,
      listingsFound: null,
      testedUrl: null,
      errorText: null,
      samples: [],
    };
  }

  const report = (src.last_test_report && typeof src.last_test_report === "object"
    ? src.last_test_report
    : null) as TestReportShape | null;

  if (requestError) {
    return {
      state: "failed",
      stateLabel: "Failed",
      badgeClass: "state eliminated",
      summary: "Test request failed before receiving a source report.",
      httpStatus: null,
      listingsFound: null,
      testedUrl: null,
      errorText: requestError,
      samples: [],
    };
  }

  const status = report?.status || src.availability;
  const httpStatus = typeof report?.http_status === "number" ? report.http_status : null;
  const listingsFound = typeof report?.listings_found === "number" ? report.listings_found : null;
  const testedUrl = typeof report?.url === "string" ? report.url : null;
  const errorText = report?.error || src.availability_detail || src.last_error || null;
  const samples = Array.isArray(report?.sample_products) ? report.sample_products.slice(0, 5) : [];

  if (!src.last_test_at && status === "untested" && !report) {
    return {
      state: "idle",
      stateLabel: "Idle",
      badgeClass: "state pending",
      summary: "Not tested yet. Run Test Availability to verify access and extraction.",
      httpStatus: null,
      listingsFound: null,
      testedUrl: null,
      errorText: null,
      samples: [],
    };
  }

  if (status === "operational" || (report?.ok && status === "ok")) {
    const countText = listingsFound !== null ? `${listingsFound} product listing(s)` : "product listings";
    return {
      state: "successful",
      stateLabel: "Successful",
      badgeClass: "state active",
      summary: `Source reachable and extracted ${countText}.`,
      httpStatus,
      listingsFound,
      testedUrl,
      errorText,
      samples,
    };
  }

  if (status === "temporarily_unavailable") {
    return {
      state: "temporarily_unavailable",
      stateLabel: "Temporarily unavailable",
      badgeClass: "state pending",
      summary: "Upstream rate limit or temporary service unavailability detected.",
      httpStatus,
      listingsFound,
      testedUrl,
      errorText,
      samples,
    };
  }

  if (status === "credentials_required" || status === "credentials_missing") {
    return {
      state: "access_restricted",
      stateLabel: "Access restricted",
      badgeClass: "state eliminated",
      summary: "Official API credentials are not configured on the backend server.",
      httpStatus,
      listingsFound,
      testedUrl,
      errorText,
      samples,
    };
  }

  if (status === "robots_blocked") {
    return {
      state: "access_restricted",
      stateLabel: "Access restricted",
      badgeClass: "state eliminated",
      summary: "Automated access stopped because target path is disallowed by robots.txt.",
      httpStatus,
      listingsFound,
      testedUrl,
      errorText,
      samples,
    };
  }

  if (status === "restricted" || status === "blocked") {
    return {
      state: "access_restricted",
      stateLabel: "Access restricted",
      badgeClass: "state eliminated",
      summary: "Target website returned an access restriction or verification challenge (stopped without bypass).",
      httpStatus,
      listingsFound,
      testedUrl,
      errorText,
      samples,
    };
  }

  return {
    state: "failed",
    stateLabel: "Failed",
    badgeClass: "state eliminated",
    summary: "Availability check failed or returned 0 extractable product listings.",
    httpStatus,
    listingsFound,
    testedUrl,
    errorText,
    samples,
  };
}

export function AdminWebScraping() {
  const [sources, setSources] = useState<SourceConfigRecord[]>([]);
  const [adapters, setAdapters] = useState<AdapterMetadata[]>([]);
  const [jobs, setJobs] = useState<ScrapeJobRow[]>([]);
  const [runs, setRuns] = useState<ScrapeRunRow[]>([]);
  const [events, setEvents] = useState<AgentEventRow[]>([]);
  const [selectedRun, setSelectedRun] = useState<ScrapeRunRow | null>(null);

  const [loading, setLoading] = useState(true);
  const [sourceBusy, setSourceBusy] = useState<Record<string, "testing" | "toggling" | "saving" | "cooldown" | undefined>>({});
  const [sourceErrors, setSourceErrors] = useState<Record<string, string | undefined>>({});
  const [formBusy, setFormBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [newName, setNewName] = useState("");
  const [newBaseUrl, setNewBaseUrl] = useState("");
  const [newAdapter, setNewAdapter] = useState("generic");
  const [newStrategy, setNewStrategy] = useState("general");
  const [newCategories, setNewCategories] = useState("*");
  const [newNotes, setNewNotes] = useState("");
  const [newEnabled, setNewEnabled] = useState(true);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editBaseUrl, setEditBaseUrl] = useState("");
  const [editAdapter, setEditAdapter] = useState("generic");
  const [editStrategy, setEditStrategy] = useState("general");
  const [editCategories, setEditCategories] = useState("");
  const [editNotes, setEditNotes] = useState("");

  const [testCategory, setTestCategory] = useState("television");
  const [filterResearchId, setFilterResearchId] = useState("");
  const [filterSourceId, setFilterSourceId] = useState("");
  const [filterJobId, setFilterJobId] = useState("");

  const loadExecutionsAndEvents = useCallback(async () => {
    const execParams = new URLSearchParams();
    if (filterResearchId.trim()) execParams.set("research_id", filterResearchId.trim());
    if (filterSourceId.trim()) execParams.set("source_id", filterSourceId.trim());
    const eventParams = new URLSearchParams();
    if (filterResearchId.trim()) eventParams.set("research_id", filterResearchId.trim());
    if (filterJobId.trim()) eventParams.set("job_id", filterJobId.trim());

    const execQuery = execParams.toString() ? `?${execParams.toString()}` : "";
    const eventQuery = eventParams.toString() ? `?${eventParams.toString()}` : "";

    const [execRes, eventsRes] = await Promise.all([
      adminRequest<{ jobs: ScrapeJobRow[]; runs: ScrapeRunRow[] }>(`scraping/executions${execQuery}`),
      adminRequest<{ events: AgentEventRow[] }>(`scraping/agent-events${eventQuery}`),
    ]);
    setJobs(execRes.jobs);
    setRuns(execRes.runs);
    setEvents(eventsRes.events);
  }, [filterResearchId, filterSourceId, filterJobId]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [sourcesRes] = await Promise.all([
        adminRequest<{ sources: SourceConfigRecord[]; adapters: AdapterMetadata[] }>("scraping/sources"),
        loadExecutionsAndEvents(),
      ]);
      setSources(sourcesRes.sources);
      setAdapters(sourcesRes.adapters);
    } catch (err) {
      setError(adminError(err));
    } finally {
      setLoading(false);
    }
  }, [loadExecutionsAndEvents]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  function replaceSource(updated: SourceConfigRecord) {
    setSources((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
  }

  async function handleAddSource(event: FormEvent) {
    event.preventDefault();
    setFormBusy("add-source");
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
          scraping_strategy: newStrategy,
          categories: parseCategories(newCategories),
          notes: newNotes.trim(),
          enabled: newEnabled,
        }),
      });
      setNewName("");
      setNewBaseUrl("");
      setNewNotes("");
      setSources((prev) => [...prev, created]);
      setNotice(`Added source "${created.name}". Run Test Availability before relying on it.`);
    } catch (err) {
      setError(adminError(err));
    } finally {
      setFormBusy(null);
    }
  }

  function startEdit(src: SourceConfigRecord) {
    setEditingId(src.id);
    setEditName(src.name);
    setEditBaseUrl(src.base_url);
    setEditAdapter(src.adapter);
    setEditStrategy(src.scraping_strategy ?? (src.access_method === "official_api" ? "official_api" : "general"));
    setEditCategories(src.categories.join(", "));
    setEditNotes(src.notes);
  }

  async function handleSaveEdit(sourceId: string) {
    if (sourceBusy[sourceId]) return;
    setSourceBusy((prev) => ({ ...prev, [sourceId]: "saving" }));
    setSourceErrors((prev) => ({ ...prev, [sourceId]: undefined }));
    setNotice(null);
    try {
      const updated = await adminRequest<SourceConfigRecord>(`scraping/sources/${encodeURIComponent(sourceId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: editName.trim(),
          base_url: editBaseUrl.trim(),
          adapter: editAdapter,
          scraping_strategy: editStrategy,
          categories: parseCategories(editCategories),
          notes: editNotes.trim(),
        }),
      });
      replaceSource(updated);
      setEditingId(null);
      setNotice(`Saved configuration for "${updated.name}".`);
    } catch (err) {
      setSourceErrors((prev) => ({ ...prev, [sourceId]: adminError(err) }));
    } finally {
      setSourceBusy((prev) => ({ ...prev, [sourceId]: undefined }));
    }
  }

  async function handleToggleEnabled(src: SourceConfigRecord) {
    if (sourceBusy[src.id]) return;
    setSourceBusy((prev) => ({ ...prev, [src.id]: "toggling" }));
    setSourceErrors((prev) => ({ ...prev, [src.id]: undefined }));
    try {
      const updated = await adminRequest<SourceConfigRecord>(`scraping/sources/${encodeURIComponent(src.id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: !src.enabled }),
      });
      replaceSource(updated);
    } catch (err) {
      setSourceErrors((prev) => ({ ...prev, [src.id]: adminError(err) }));
    } finally {
      setSourceBusy((prev) => ({ ...prev, [src.id]: undefined }));
    }
  }

  async function handleClearCooldown(src: SourceConfigRecord) {
    if (sourceBusy[src.id]) return;
    setSourceBusy((prev) => ({ ...prev, [src.id]: "cooldown" }));
    setSourceErrors((prev) => ({ ...prev, [src.id]: undefined }));
    try {
      const updated = await adminRequest<SourceConfigRecord>(`scraping/sources/${encodeURIComponent(src.id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ clear_cooldown: true }),
      });
      replaceSource(updated);
      setNotice(`Cleared cooldown for "${src.name}".`);
    } catch (err) {
      setSourceErrors((prev) => ({ ...prev, [src.id]: adminError(err) }));
    } finally {
      setSourceBusy((prev) => ({ ...prev, [src.id]: undefined }));
    }
  }

  async function handleTestSource(src: SourceConfigRecord) {
    if (sourceBusy[src.id] === "testing") return;
    setSourceBusy((prev) => ({ ...prev, [src.id]: "testing" }));
    setSourceErrors((prev) => ({ ...prev, [src.id]: undefined }));
    try {
      const result = await adminRequest<{ source: SourceConfigRecord | null; report: TestReportShape }>(
        `scraping/sources/${encodeURIComponent(src.id)}/test`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ category: testCategory || "television" }),
        },
      );
      if (result.source) {
        replaceSource(result.source);
      }
      void loadExecutionsAndEvents().catch(() => {});
    } catch (err) {
      setSourceErrors((prev) => ({ ...prev, [src.id]: adminError(err) }));
    } finally {
      setSourceBusy((prev) => ({ ...prev, [src.id]: undefined }));
    }
  }

  async function handleInspectRun(runId: string) {
    setFormBusy(`run-${runId}`);
    setError(null);
    try {
      const detail = await adminRequest<ScrapeRunRow>(`scraping/executions/${encodeURIComponent(runId)}`);
      setSelectedRun(detail);
    } catch (err) {
      setError(adminError(err));
    } finally {
      setFormBusy(null);
    }
  }

  return (
    <div className="admin-scraping">
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}

      <section className="panel admin-section" aria-labelledby="scraping-sources-heading">
        <div className="section-head">
          <div>
            <h2 id="scraping-sources-heading">Configured Website Sources</h2>
            <p className="muted">
              Manage allowed product discovery sources, test availability under robots.txt and rate policies, and inspect
              isolated per-source diagnostics.
            </p>
          </div>
          <div className="scraping-toolbar">
            <label>
              Test category
              <input
                type="text"
                value={testCategory}
                list="scraping-test-categories"
                onChange={(e) => setTestCategory(e.target.value)}
                aria-label="Test category"
                placeholder="e.g., mechanical keyboard"
              />
              <datalist id="scraping-test-categories">
                {categoryOptions.filter(([key]) => key !== "other").map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
                <option value="mechanical keyboard">Mechanical keyboard</option>
                <option value="coffee machine">Coffee machine</option>
              </datalist>
            </label>
            <button type="button" onClick={() => void loadAll()} disabled={loading}>
              {loading ? "Refreshing…" : "Refresh"}
            </button>
          </div>
        </div>

        <ul className="scraping-card-list">
          {sources.map((src) => {
            const busyAction = sourceBusy[src.id];
            const isTesting = busyAction === "testing";
            const isBusy = Boolean(busyAction);
            const testView = deriveTestView(src, isTesting, sourceErrors[src.id]);
            const sourceLink = safeExternalUrl(src.base_url);
            const testedLink = safeExternalUrl(testView.testedUrl);

            return (
              <li key={src.id} className="scraping-card" data-source-key={src.key}>
                <div className="scraping-card-head">
                  <div className="scraping-card-title">
                    <h3>{src.name}</h3>
                    <p className="scraping-subtitle">
                      Key: <code>{src.key}</code> · Adapter: <code>{src.adapter}</code> · Strategy:{" "}
                      <strong>{strategyLabel(src.scraping_strategy)}</strong> · {accessMethodLabel(src.access_method)}
                    </p>
                    {sourceLink ? (
                      <a className="scraping-url" href={sourceLink} target="_blank" rel="noreferrer">
                        {src.base_url}
                      </a>
                    ) : (
                      <span className="scraping-url muted">{src.base_url}</span>
                    )}
                  </div>
                  <div className="scraping-badges">
                    <span className={src.enabled ? "state active" : "state pending"}>
                      {src.enabled ? "Enabled" : "Disabled"}
                    </span>
                    <span className={availabilityStateClass(src.availability)}>
                      {availabilityLabel(src.availability)}
                    </span>
                  </div>
                </div>

                <dl className="scraping-meta">
                  <div>
                    <dt>Supported categories</dt>
                    <dd>{src.categories.join(", ") || "None"}</dd>
                  </div>
                  <div>
                    <dt>Last successful extract</dt>
                    <dd>{formatDate(src.last_success_at)}</dd>
                  </div>
                  <div>
                    <dt>Last availability test</dt>
                    <dd>{formatDate(src.last_test_at)}</dd>
                  </div>
                  <div>
                    <dt>Consecutive failures</dt>
                    <dd>{src.consecutive_failures}</dd>
                  </div>
                  {src.blocked_until && (
                    <div>
                      <dt>Cooldown until</dt>
                      <dd>{formatDate(src.blocked_until)}</dd>
                    </div>
                  )}
                </dl>

                {src.notes && <p className="scraping-subtitle">Notes: {src.notes}</p>}

                <div
                  className="scraping-test-box"
                  data-test-state={testView.state}
                  aria-live="polite"
                  aria-busy={isTesting}
                >
                  <div className="scraping-test-summary">
                    <p>{testView.summary}</p>
                    <span className={testView.badgeClass}>{testView.stateLabel}</span>
                  </div>

                  {(testView.errorText || testView.httpStatus !== null || testView.listingsFound !== null || testView.samples.length > 0 || testedLink) && (
                    <details className="scraping-diagnostics">
                      <summary>
                        Diagnostic details
                        {testView.httpStatus !== null ? ` · HTTP ${testView.httpStatus}` : ""}
                        {testView.listingsFound !== null ? ` · ${testView.listingsFound} listing(s)` : ""}
                      </summary>
                      <div className="scraping-diagnostics-body">
                        {testedLink && (
                          <p className="scraping-url">
                            Endpoint tested:{" "}
                            <a href={testedLink} target="_blank" rel="noreferrer">
                              {testedLink}
                            </a>
                          </p>
                        )}
                        {testView.errorText && (
                          <p className={testView.state === "successful" ? "muted" : "error"}>{testView.errorText}</p>
                        )}
                        {testView.samples.length > 0 && (
                          <div>
                            <strong>Sample extracted products ({testView.samples.length})</strong>
                            <ul className="scraping-sample-list">
                              {testView.samples.map((item, idx) => {
                                const itemUrl = safeExternalUrl(item.url);
                                return (
                                  <li key={idx}>
                                    <span>{item.name}</span>
                                    {typeof item.price === "number" && ` · ${item.price.toLocaleString()} TRY`}
                                    {typeof item.specs_count === "number" && ` · ${item.specs_count} spec(s)`}
                                    {itemUrl && (
                                      <>
                                        {" · "}
                                        <a href={itemUrl} target="_blank" rel="noreferrer">
                                          Inspect URL
                                        </a>
                                      </>
                                    )}
                                  </li>
                                );
                              })}
                            </ul>
                          </div>
                        )}
                      </div>
                    </details>
                  )}
                </div>

                {editingId === src.id ? (
                  <div className="pending-evidence-form">
                    <div className="pending-evidence-grid">
                      <label>
                        Source name
                        <input value={editName} onChange={(e) => setEditName(e.target.value)} />
                      </label>
                      <label>
                        Base URL
                        <input value={editBaseUrl} onChange={(e) => setEditBaseUrl(e.target.value)} />
                      </label>
                      <label>
                        Adapter
                        <WorkspaceSelect
                          value={editAdapter}
                          onValueChange={(value) => {
                            setEditAdapter(value);
                            const matched = adapters.find((a) => a.key === value);
                            if (matched?.default_strategy) setEditStrategy(matched.default_strategy);
                          }}
                        >
                          {adapters.map((a) => (
                            <option key={a.key} value={a.key}>
                              {a.name} ({a.key})
                            </option>
                          ))}
                        </WorkspaceSelect>
                      </label>
                      <label>
                        Scraping strategy
                        <WorkspaceSelect
                          value={editStrategy}
                          onValueChange={(value) => setEditStrategy(value)}
                          disabled={src.access_method === "official_api"}
                        >
                          <option value="general">General Web Scraping (clean product search)</option>
                          <option value="site_specific">Site-Specific (dynamic filter discovery)</option>
                          {src.access_method === "official_api" && <option value="official_api">Official API</option>}
                        </WorkspaceSelect>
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
                        disabled={isBusy}
                        onClick={() => void handleSaveEdit(src.id)}
                      >
                        {busyAction === "saving" ? "Saving…" : "Save"}
                      </button>
                      <button type="button" disabled={isBusy} onClick={() => setEditingId(null)}>
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="actions">
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleTestSource(src)}
                    >
                      {isTesting ? "Testing…" : "Test Availability"}
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleToggleEnabled(src)}
                    >
                      {busyAction === "toggling" ? "Updating…" : src.enabled ? "Disable" : "Enable"}
                    </button>
                    <button type="button" disabled={isBusy} onClick={() => startEdit(src)}>
                      Edit
                    </button>
                    {src.blocked_until && (
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void handleClearCooldown(src)}
                      >
                        {busyAction === "cooldown" ? "Clearing…" : "Clear cooldown"}
                      </button>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>

        <form className="pending-evidence-form scraping-subsection" onSubmit={handleAddSource}>
          <h3>Add Website Source</h3>
          <div className="pending-evidence-grid">
            <label>
              Source name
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
              <WorkspaceSelect
                value={newAdapter}
                onValueChange={(value) => {
                  setNewAdapter(value);
                  const matched = adapters.find((a) => a.key === value);
                  if (matched?.default_strategy) setNewStrategy(matched.default_strategy);
                }}
              >
                {adapters.map((a) => (
                  <option key={a.key} value={a.key}>
                    {a.name} ({a.key})
                  </option>
                ))}
              </WorkspaceSelect>
            </label>
            <label>
              Scraping strategy
              <WorkspaceSelect value={newStrategy} onValueChange={(value) => setNewStrategy(value)}>
                <option value="general">General Web Scraping (clean product search)</option>
                <option value="site_specific">Site-Specific (dynamic filter discovery)</option>
                <option value="official_api">Official API</option>
              </WorkspaceSelect>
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
          </div>
          <label className="check">
            <input type="checkbox" checked={newEnabled} onChange={(e) => setNewEnabled(e.target.checked)} />
            Enable source immediately
          </label>
          <div className="actions">
            <button type="submit" className="primary" disabled={formBusy === "add-source"}>
              {formBusy === "add-source" ? "Adding…" : "Add source"}
            </button>
          </div>
        </form>
      </section>

      <section className="panel admin-section" aria-labelledby="scraping-executions-heading">
        <div className="section-head">
          <div>
            <h2 id="scraping-executions-heading">Scraping Executions & Discovery Jobs</h2>
            <p className="muted">
              Track automated discovery jobs, extracted product counts, conflicts, and per-source execution runs.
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
            <WorkspaceSelect
              id="scrape-filter-source"
              value={filterSourceId}
              onValueChange={(value) => setFilterSourceId(value)}
            >
              <option value="">All sources</option>
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.key})
                </option>
              ))}
            </WorkspaceSelect>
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

        <div className="scraping-subsection">
          <h3>Recent Discovery Jobs ({jobs.length})</h3>
          {jobs.length === 0 ? (
            <p className="empty">No discovery jobs recorded for the selected filters.</p>
          ) : (
            <ul className="scraping-card-list">
              {jobs.map((job) => (
                <li key={job.id} className="scraping-card">
                  <div className="scraping-card-head">
                    <div className="scraping-card-title">
                      <strong>{job.category}</strong>
                      <p className="scraping-subtitle">
                        Job <code>{job.id}</code> · Research <code>{job.research_id}</code>
                      </p>
                    </div>
                    <span className={executionStateClass(job.status)}>{job.status}</span>
                  </div>
                  <p className="scraping-subtitle">{job.progress_message}</p>
                  <dl className="scraping-meta">
                    <div>
                      <dt>Queries</dt>
                      <dd>{job.queries.join(", ") || "—"}</dd>
                    </div>
                    <div>
                      <dt>Candidates created / updated</dt>
                      <dd>{job.candidates_created} / {job.candidates_updated}</dd>
                    </div>
                    <div>
                      <dt>Conflicts flagged</dt>
                      <dd>{job.conflicts_flagged}</dd>
                    </div>
                    <div>
                      <dt>Started / finished</dt>
                      <dd>{formatDate(job.started_at)} / {formatDate(job.finished_at)}</dd>
                    </div>
                  </dl>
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
        </div>

        <div className="scraping-subsection">
          <h3>Recent Source Runs ({runs.length})</h3>
          {runs.length === 0 ? (
            <p className="empty">No source runs recorded yet.</p>
          ) : (
            <ul className="scraping-card-list">
              {runs.map((run) => (
                <li key={run.id} className="scraping-card">
                  <div className="scraping-card-head">
                    <div className="scraping-card-title">
                      <strong>{run.source_key}</strong>
                      <p className="scraping-subtitle">
                        Purpose: {run.purpose} · Method: {run.method || "—"} · Started {formatDate(run.started_at)}
                      </p>
                    </div>
                    <span className={executionStateClass(run.status)}>{availabilityLabel(run.status)}</span>
                  </div>
                  <dl className="scraping-meta">
                    <div>
                      <dt>Requests</dt>
                      <dd>{run.requests_made}</dd>
                    </div>
                    <div>
                      <dt>Discovered / Extracted</dt>
                      <dd>{run.products_discovered} / {run.products_extracted}</dd>
                    </div>
                    <div>
                      <dt>Extraction failures</dt>
                      <dd>{run.extraction_failures}</dd>
                    </div>
                  </dl>
                  {run.error && (
                    <details className="scraping-diagnostics">
                      <summary>Run error details</summary>
                      <p className="error">{run.error}</p>
                    </details>
                  )}
                  <div className="actions">
                    <button
                      type="button"
                      disabled={formBusy === `run-${run.id}`}
                      onClick={() => void handleInspectRun(run.id)}
                    >
                      {formBusy === `run-${run.id}` ? "Loading…" : "Inspect run"}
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
        </div>
      </section>

      <section className="panel admin-section" aria-labelledby="agent-events-heading">
        <div className="section-head">
          <div>
            <h2 id="agent-events-heading">Agent Execution Trace Events ({events.length})</h2>
            <p className="muted">
              Structured step-level traces covering query generation, scraping tools, validation, and rule evaluation
              (internal prompts and private user messages excluded).
            </p>
          </div>
        </div>
        {events.length === 0 ? (
          <p className="empty">No agent events match the current filter.</p>
        ) : (
          <ul className="scraping-card-list">
            {events.map((ev) => (
              <li key={ev.id} className="scraping-card">
                <div className="scraping-card-head">
                  <div className="scraping-card-title">
                    <strong>
                      #{ev.seq} {ev.step}
                    </strong>
                    <p className="scraping-subtitle">
                      Agent: {ev.agent_name} · Research <code>{ev.research_id}</code> · Job <code>{ev.job_id}</code>
                    </p>
                  </div>
                  <span className={executionStateClass(ev.status)}>{ev.status}</span>
                </div>
                <dl className="scraping-meta">
                  <div>
                    <dt>Started</dt>
                    <dd>{formatDate(ev.started_at)}</dd>
                  </div>
                  <div>
                    <dt>Duration</dt>
                    <dd>{ev.duration_ms !== null ? `${ev.duration_ms} ms` : "—"}</dd>
                  </div>
                </dl>
                {ev.error && <p className="error">{ev.error}</p>}
                <details className="scraping-diagnostics">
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
