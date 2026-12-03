import { useEffect, useRef, useState } from "react";

import { AdminActivity, type ActivityScope } from "./AdminActivity";
import { adminDateFormat as dateFormat, adminError as problemText, adminRequest as request } from "./adminApi";
import { DecisionMap } from "./DecisionMap";
import { categoryLabel, type Brief, type Candidate, type Research } from "./research";

type ManagedAccount = {
  id: string; username: string; admin: boolean; enabled: boolean; active_sessions: number; last_sign_in: string | null;
};
type RunSummary = {
  id: string; updated_at: string; category: Brief["category"]; mode: Research["mode"];
  confirmed: boolean; researched: boolean; replies: number; products: number;
};
type AccountPage = { accounts: ManagedAccount[]; next_offset: number | null };
type RunsPage = { runs: RunSummary[]; next_offset: number | null };
type Check = { constraint: "budget" | "screen"; outcome: "pass" | "fail" | "pending"; reason: string; evidence_ids: string[] };
type ProductAudit = Pick<Candidate, "id" | "name" | "status" | "failed_constraints"> & {
  evidence_count: number; verified_count: number;
  checks: { status: "eligible" | "incompatible" | "pending"; checks: Check[] } | null;
};
type FollowUpField = "category" | "budget" | "screen" | "model";
type RunAudit = {
  confirmed: boolean;
  brief: Pick<Brief, "budget_try" | "min_screen_inches">;
  follow_ups: { field: FollowUpField; answered: boolean }[];
  candidates: ProductAudit[];
  steps: { at: string; kind: string; status: Candidate["status"] | null; evidence_count: number }[];
};
type Overview = {
  accounts: number; enabled_accounts: number; administrators: number; active_sessions: number;
  research_runs: number; completed_runs: number; events_24h: number; errors_24h: number; rejected_24h: number;
  search_configured: boolean;
};

const stateLabel = { active: "Matching", shortlisted: "Shortlisted", eliminated: "Excluded", pending: "Pending" };
const outcomeLabel = { pass: "Passed", fail: "Failed", pending: "Pending" };
const fieldLabel = { category: "Product category", budget: "Budget", screen: "Screen size", model: "Model follow-up" };
const views = { overview: "Overview", accounts: "Accounts", research: "Research", activity: "Activity log" };
type View = keyof typeof views;

export default function AdminWorkspace({ username }: { username: string }) {
  const [view, setView] = useState<View>("overview");
  const [scope, setScope] = useState<ActivityScope | null>(null);

  function openActivity(next: ActivityScope) {
    setScope(next);
    setView("activity");
    window.scrollTo(0, 0);
  }

  return (
    <main className="admin-workspace">
      <header className="admin-header">
        <div><a href="/">Back to DeciMate</a><h1>Admin workspace</h1></div>
        <span className="muted">{username}</span>
      </header>
      <nav className="admin-nav" aria-label="Administration">
        {(Object.keys(views) as View[]).map((item) => (
          <button key={item} type="button" aria-pressed={view === item} onClick={() => {
            if (item === "activity") setScope(null);
            setView(item);
          }}>{views[item]}</button>
        ))}
      </nav>
      {view === "overview" && <AdminOverview onActivity={() => { setScope(null); setView("activity"); }} />}
      {view === "accounts" && <ManagedAccounts onActivity={openActivity} />}
      {view === "research" && <ResearchRuns onActivity={openActivity} />}
      {view === "activity" && <AdminActivity scope={scope} onClearScope={() => setScope(null)} />}
    </main>
  );
}

function AdminOverview({ onActivity }: { onActivity: () => void }) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void request<Overview>("overview", { signal: controller.signal })
      .then((result) => { if (!controller.signal.aborted) setOverview(result); })
      .catch((problem) => { if (!controller.signal.aborted) setError(problemText(problem)); });
    return () => controller.abort();
  }, [refresh]);
  return (
    <section className="panel admin-section" aria-labelledby="admin-overview">
      <div className="section-head"><h2 id="admin-overview">Overview</h2>
        <button type="button" onClick={() => { setError(""); setRefresh((value) => value + 1); }}>Refresh</button></div>
      {error && <p className="error" role="alert">{error}</p>}
      {!overview && !error && <p role="status">Loading overview…</p>}
      {overview && <div className="admin-overview-groups">
        <section><h3>Accounts</h3><dl>
          <div><dt>Local accounts</dt><dd>{overview.accounts}</dd></div>
          <div><dt>Can sign in</dt><dd>{overview.enabled_accounts}</dd></div>
          <div><dt>Administrators</dt><dd>{overview.administrators}</dd></div>
          <div><dt>Active sessions</dt><dd>{overview.active_sessions}</dd></div>
        </dl></section>
        <section><h3>Research</h3><dl>
          <div><dt>Saved runs</dt><dd>{overview.research_runs}</dd></div>
          <div><dt>Runs with results saved</dt><dd>{overview.completed_runs}</dd></div>
          <div><dt>Live product search</dt><dd>{overview.search_configured ? "Configured" : "Not configured"}</dd></div>
        </dl></section>
        <section><h3>Activity in the last 24 hours</h3><dl>
          <div><dt>Events recorded</dt><dd>{overview.events_24h}</dd></div>
          <div><dt>Failed operations</dt><dd>{overview.errors_24h}</dd></div>
          <div><dt>Rejected requests</dt><dd>{overview.rejected_24h}</dd></div>
        </dl><button type="button" onClick={onActivity}>Open activity log</button></section>
      </div>}
    </section>
  );
}

function ManagedAccounts({ onActivity }: { onActivity: (scope: ActivityScope) => void }) {
  const [page, setPage] = useState<AccountPage | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [updating, setUpdating] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [filters, setFilters] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setPage(null);
    setError("");
    void request<AccountPage>("accounts?" + filters, { signal: controller.signal })
      .then((result) => { if (!controller.signal.aborted) setPage(result); })
      .catch((problem) => { if (!controller.signal.aborted) setError(problemText(problem)); });
    return () => controller.abort();
  }, [filters, refresh]);

  async function changeAccount(account: ManagedAccount, action: "access" | "sessions") {
    if (action === "sessions" || account.enabled) {
      const prompt = action === "sessions" ? "End all active sessions for " + account.username + "?" :
        "Disable " + account.username + " and end their active sessions?";
      if (!window.confirm(prompt)) return;
    }
    setUpdating(account.id);
    setError("");
    setNotice("");
    try {
      const path = "accounts/" + encodeURIComponent(account.id);
      if (action === "sessions") {
        await request<{ revoked: number }>(path + "/revoke-sessions", { method: "POST" });
      } else {
        await request<{ enabled: boolean }>(path, {
          method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: !account.enabled }),
        });
      }
      setNotice(action === "sessions" ? "Active sessions were ended for " + account.username + "." :
        account.username + (account.enabled ? " was disabled." : " can sign in again."));
      setRefresh((value) => value + 1);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setUpdating(null);
    }
  }

  async function more(offset: number) {
    setLoading(true);
    setError("");
    try {
      const next = await request<AccountPage>("accounts?offset=" + offset + (filters ? "&" + filters : ""));
      setPage((previous) => previous && ({
        ...next, accounts: [...previous.accounts, ...next.accounts.filter((item) => !previous.accounts.some((shown) => shown.id === item.id))],
      }));
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="panel admin-section" aria-labelledby="admin-accounts">
      <h2 id="admin-accounts">Accounts</h2>
      <p className="muted">Manage sign-in access, end sessions, and review account activity.</p>
      <form className="admin-filters" onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        setNotice("");
        setFilters(new URLSearchParams({ query: String(data.get("query")), state: String(data.get("state")) }).toString());
        setRefresh((value) => value + 1);
      }}>
        <label>Username<input name="query" type="search" maxLength={32} /></label>
        <label>Status<select name="state"><option value="all">All accounts</option><option value="enabled">Active</option>
          <option value="disabled">Disabled</option><option value="admin">Administrators</option></select></label>
        <button type="submit" disabled={loading || updating !== null}>Search accounts</button>
      </form>
      {error && <p className="error" role="alert">{error}</p>}
      <p className="admin-feedback" role="status">{notice}</p>
      {!page && !error && <p role="status">Loading accounts…</p>}
      {page && !page.accounts.length && <p className="empty">No accounts match these filters.</p>}
      {page && <ul className="admin-list">{page.accounts.map((account) => (
        <li key={account.id} className="admin-account-row">
          <div><strong>{account.username}</strong>
            <p className="muted">{account.admin ? "Administrator" : account.enabled ? "Active" : "Disabled"}
              {" · "}{account.active_sessions} {account.active_sessions === 1 ? "session" : "sessions"}</p>
            {account.last_sign_in && <p className="muted">Last sign-in {dateFormat.format(new Date(account.last_sign_in))}</p>}
          </div>
          <div className="actions">
            <button type="button" aria-label={"Activity for " + account.username}
              onClick={() => onActivity({ id: account.id, label: "Account · " + account.username, filter: "subject" })}>Activity</button>
            {!account.admin && <>
              {account.active_sessions > 0 && <button type="button" disabled={updating !== null}
                aria-label={"End sessions for " + account.username} onClick={() => void changeAccount(account, "sessions")}>End sessions</button>}
              <button type="button" disabled={updating !== null}
                aria-label={(account.enabled ? "Disable " : "Enable ") + account.username} onClick={() => void changeAccount(account, "access")}>
                {updating === account.id ? "Saving…" : account.enabled ? "Disable" : "Enable"}
              </button>
            </>}
          </div>
        </li>
      ))}</ul>}
      {page?.next_offset != null && <button type="button" disabled={loading}
        onClick={() => page.next_offset !== null && void more(page.next_offset)}>{loading ? "Loading…" : "More accounts"}</button>}
    </section>
  );
}

function ResearchRuns({ onActivity }: { onActivity: (scope: ActivityScope) => void }) {
  const [page, setPage] = useState<RunsPage | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [run, setRun] = useState<RunSummary | null>(null);
  const [refresh, setRefresh] = useState(0);
  const inspectButton = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void request<RunsPage>("research", { signal: controller.signal })
      .then((result) => { if (!controller.signal.aborted) setPage(result); })
      .catch((problem) => { if (!controller.signal.aborted) setError(problemText(problem)); });
    return () => controller.abort();
  }, [refresh]);

  async function more(offset: number) {
    setLoading(true);
    setError("");
    try {
      const next = await request<RunsPage>("research?offset=" + offset);
      setPage((previous) => previous && ({
        ...next, runs: [...previous.runs, ...next.runs.filter((item) => !previous.runs.some((shown) => shown.id === item.id))],
      }));
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <section className="panel admin-section" aria-labelledby="admin-runs">
        <div className="section-head"><div><h2 id="admin-runs">Research runs</h2>
          <p className="muted">Inspect follow-ups, product evidence, decisions and request activity.</p></div>
          <button type="button" disabled={loading} onClick={() => { setError(""); setRefresh((value) => value + 1); }}>Refresh runs</button>
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        {!page && !error && <p role="status">Loading research runs…</p>}
        {page && !page.runs.length && <p className="empty">No research runs yet.</p>}
        {page && <ul className="admin-list">{page.runs.map((item) => (
          <li key={item.id}>
            <div><strong>{categoryLabel(item.category)}</strong>
              <p className="muted">{dateFormat.format(new Date(item.updated_at))} · {item.mode === "demo" ? "Demo" : "Connected model"}</p>
              <p className="muted">{item.researched ? "Results saved" : item.confirmed ? "Brief confirmed" : "Draft"}
                {" · "}{item.replies} {item.replies === 1 ? "reply" : "replies"}{" · "}{item.products} {item.products === 1 ? "product" : "products"}</p>
            </div>
            <button type="button" className={run?.id === item.id ? "primary" : undefined}
              aria-expanded={run?.id === item.id} onClick={(event) => {
                if (run?.id === item.id) setRun(null);
                else {
                  inspectButton.current = event.currentTarget;
                  setRun(item);
                }
              }}>Inspect</button>
          </li>
        ))}</ul>}
        {page?.next_offset != null && <button type="button" disabled={loading}
          onClick={() => page.next_offset !== null && void more(page.next_offset)}>{loading ? "Loading…" : "More runs"}</button>}
      </section>
      {run && <AuditPanel key={run.id} run={run}
        onActivity={() => onActivity({ id: run.id, label: categoryLabel(run.category) + " research", filter: "target" })}
        onClose={() => {
          setRun(null);
          inspectButton.current?.focus();
        }} />}
    </>
  );
}

function AuditPanel({ run, onClose, onActivity }: { run: RunSummary; onClose: () => void; onActivity: () => void }) {
  const [audit, setAudit] = useState<RunAudit | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const product = audit?.candidates.find((item) => item.id === selected);
  useEffect(() => { heading.current?.focus(); }, []);
  useEffect(() => {
    const controller = new AbortController();
    void request<RunAudit>("research/" + encodeURIComponent(run.id), { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        setAudit(data);
        setSelected(data.candidates[0]?.id ?? null);
      }).catch((problem) => {
        if (!controller.signal.aborted) setError(problemText(problem));
      });
    return () => controller.abort();
  }, [run.id, retry]);

  return (
    <section className="panel admin-section admin-audit" aria-labelledby="audit-heading">
      <div className="section-head">
        <div>
          <h2 id="audit-heading" ref={heading} tabIndex={-1}>Decision map and checks</h2>
          <p className="muted">{categoryLabel(run.category)} · {dateFormat.format(new Date(run.updated_at))}</p>
        </div>
        <div className="actions"><button type="button" onClick={onActivity}>Run activity</button>
          <button type="button" onClick={onClose}>Close audit</button></div>
      </div>
      {error && <div>
        <p className="error" role="alert">{error}</p>
        <button type="button" onClick={() => { setError(""); setRetry((value) => value + 1); }}>Try again</button>
      </div>}
      {!audit && !error && <p role="status">Loading decision checks…</p>}
      {audit && <>
        <dl className="shopping-needs">
          <div><dt>Budget limit</dt><dd>{audit.brief.budget_try === null ? "None" : audit.brief.budget_try.toLocaleString() + " TL"}</dd></div>
          <div><dt>Minimum screen</dt><dd>{audit.brief.min_screen_inches === null ? "None" : audit.brief.min_screen_inches + " in"}</dd></div>
          <div><dt>Brief status</dt><dd>{audit.confirmed ? "Confirmed" : "Draft"}</dd></div>
        </dl>
        <h3>Needs follow-ups</h3>
        {audit.follow_ups.length ? <ol className="admin-follow-ups">{audit.follow_ups.map((turn, index) => (
          <li key={index}>{fieldLabel[turn.field]} <span className="muted">· {turn.answered ? "Answered" : "Skipped"}</span></li>
        ))}</ol> : <p className="muted">No follow-up replies were recorded.</p>}
        {!product && <p className="empty">No product checks are available for this run yet.</p>}
        {product && <>
          <DecisionMap research={audit} selected={selected} onSelect={setSelected} />
          <label className="admin-picker">Product to inspect
            <select value={product.id} onChange={(event) => setSelected(event.target.value)}>
              {audit.candidates.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </label>
          <p className="muted">Saved status: {stateLabel[product.status]} · {product.verified_count} of {product.evidence_count} evidence records marked verified</p>
          <h3>Current constraint checks</h3>
          {product.checks?.checks.length ? <ul className="admin-list admin-checks">{product.checks.checks.map((check) => (
            <li key={check.constraint}>
              <div><strong>{check.constraint === "budget" ? "Budget" : "Screen size"}</strong>
                <p className="muted">{check.reason}</p>
                <small className="muted">{check.evidence_ids.length} referenced evidence {check.evidence_ids.length === 1 ? "record" : "records"}</small>
              </div>
              <span className={"state " + { pass: "active", fail: "eliminated", pending: "pending" }[check.outcome]}>{outcomeLabel[check.outcome]}</span>
            </li>
          ))}</ul> : <p className="empty">{audit.confirmed ? "This brief has no numeric constraints." : "Checks will be available after the brief is confirmed."}</p>}
        </>}
        {audit.steps.length > 0 && <details className="admin-run-timeline">
          <summary>Decision history ({audit.steps.length})</summary>
          <ol className="admin-list">{audit.steps.map((step, index) => (
            <li key={index}><div><strong>{step.kind.replaceAll("_", " ")}</strong>
              <p className="muted">{dateFormat.format(new Date(step.at))}{step.evidence_count > 0 && " · " + step.evidence_count + " evidence references"}</p>
            </div>{step.status && <span className={"state " + step.status}>{stateLabel[step.status]}</span>}</li>
          ))}</ol>
        </details>}
      </>}
    </section>
  );
}
