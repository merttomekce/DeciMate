import { useEffect, useRef, useState } from "react";

import { DecisionMap } from "./DecisionMap";
import { categoryLabel, type Brief, type Candidate, type Research } from "./research";

type ManagedAccount = { id: string; username: string; admin: boolean; enabled: boolean; active_sessions: number };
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
};

const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const stateLabel = { active: "Matching", shortlisted: "Shortlisted", eliminated: "Excluded", pending: "Pending" };
const outcomeLabel = { pass: "Passed", fail: "Failed", pending: "Pending" };
const fieldLabel = { category: "Product category", budget: "Budget", screen: "Screen size", model: "Model follow-up" };

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch("/api/admin/" + path, { cache: "no-store", ...options });
  const body = await response.json().catch(() => null);
  if (!response.ok || !body) {
    throw new Error(typeof body?.detail === "string" ? body.detail : "Could not load the administration data.");
  }
  return body as T;
}

function problemText(problem: unknown) {
  return problem instanceof Error ? problem.message : "The request failed.";
}

export default function AdminWorkspace({ username }: { username: string }) {
  const [accountPage, setAccountPage] = useState<AccountPage | null>(null);
  const [runPage, setRunPage] = useState<RunsPage | null>(null);
  const [loadError, setLoadError] = useState("");
  const [accountError, setAccountError] = useState("");
  const [runError, setRunError] = useState("");
  const [loadingAccounts, setLoadingAccounts] = useState(false);
  const [loadingRuns, setLoadingRuns] = useState(false);
  const [updating, setUpdating] = useState<string | null>(null);
  const [accountNotice, setAccountNotice] = useState("");
  const [run, setRun] = useState<RunSummary | null>(null);
  const [refresh, setRefresh] = useState(0);
  const inspectButton = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      request<AccountPage>("accounts", { signal: controller.signal }),
      request<RunsPage>("research", { signal: controller.signal }),
    ]).then(([accounts, runs]) => {
      if (controller.signal.aborted) return;
      setAccountPage(accounts);
      setRunPage(runs);
    }).catch((problem) => {
      if (!controller.signal.aborted) setLoadError(problemText(problem));
    });
    return () => controller.abort();
  }, [refresh]);

  async function changeAccess(account: ManagedAccount) {
    if (account.enabled && !window.confirm("Disable " + account.username + " and end their active sessions?")) return;
    setUpdating(account.id);
    setAccountError("");
    setAccountNotice("");
    try {
      const updated = await request<{ enabled: boolean }>("accounts/" + encodeURIComponent(account.id), {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: !account.enabled }),
      });
      setAccountPage((page) => page && ({
        ...page,
        accounts: page.accounts.map((item) => item.id === account.id ? {
          ...item, enabled: updated.enabled, active_sessions: updated.enabled ? item.active_sessions : 0,
        } : item),
      }));
      setAccountNotice(account.username + (updated.enabled ? " can sign in again." : " was disabled."));
    } catch (problem) {
      setAccountError(problemText(problem));
    } finally {
      setUpdating(null);
    }
  }

  async function moreAccounts(offset: number) {
    setLoadingAccounts(true);
    setAccountError("");
    try {
      const next = await request<AccountPage>("accounts?offset=" + offset);
      setAccountPage((page) => page && ({
        ...next, accounts: [...page.accounts, ...next.accounts.filter((item) => !page.accounts.some((shown) => shown.id === item.id))],
      }));
    } catch (problem) {
      setAccountError(problemText(problem));
    } finally {
      setLoadingAccounts(false);
    }
  }

  async function moreRuns(offset: number) {
    setLoadingRuns(true);
    setRunError("");
    try {
      const next = await request<RunsPage>("research?offset=" + offset);
      setRunPage((page) => page && ({
        ...next, runs: [...page.runs, ...next.runs.filter((item) => !page.runs.some((shown) => shown.id === item.id))],
      }));
    } catch (problem) {
      setRunError(problemText(problem));
    } finally {
      setLoadingRuns(false);
    }
  }

  return (
    <main className="admin-workspace">
      <header className="admin-header">
        <div><a href="/">← Back to DeciMate</a><h1>Admin workspace</h1></div>
        <span className="muted">{username}</span>
      </header>
      {loadError && <div className="panel">
        <p className="error" role="alert">{loadError}</p>
        <button type="button" onClick={() => { setLoadError(""); setRefresh((value) => value + 1); }}>Try again</button>
      </div>}
      {!accountPage && !loadError && <p role="status">Loading administration data…</p>}
      {accountPage && runPage && <div className="admin-overview">
        <section className="panel admin-section" aria-labelledby="admin-accounts">
          <h2 id="admin-accounts">Accounts</h2>
          <p className="muted">Manage sign-in access and view active sessions.</p>
          <ul className="admin-list">{accountPage.accounts.map((account) => (
            <li key={account.id}>
              <div><strong>{account.username}</strong>
                <p className="muted">{account.admin ? "Administrator" : account.enabled ? "Active" : "Disabled"}
                  {" · "}{account.active_sessions} {account.active_sessions === 1 ? "session" : "sessions"}</p>
              </div>
              {!account.admin && <button type="button" disabled={updating !== null}
                aria-label={(account.enabled ? "Disable " : "Enable ") + account.username} onClick={() => void changeAccess(account)}>
                {updating === account.id ? "Saving…" : account.enabled ? "Disable" : "Enable"}
              </button>}
            </li>
          ))}</ul>
          {accountError && <p className="error" role="alert">{accountError}</p>}
          <p className="admin-feedback" role="status">{accountNotice}</p>
          {accountPage.next_offset !== null && <button type="button" disabled={loadingAccounts}
            onClick={() => void moreAccounts(accountPage.next_offset!)}>{loadingAccounts ? "Loading…" : "More accounts"}</button>}
        </section>
        <section className="panel admin-section" aria-labelledby="admin-runs">
          <h2 id="admin-runs">Research runs</h2>
          <p className="muted">Inspect follow-up counts, product checks and the decision map.</p>
          {!runPage.runs.length && <p className="empty">No research runs yet.</p>}
          <ul className="admin-list">{runPage.runs.map((item) => (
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
          ))}</ul>
          {runError && <p className="error" role="alert">{runError}</p>}
          {runPage.next_offset !== null && <button type="button" disabled={loadingRuns}
            onClick={() => void moreRuns(runPage.next_offset!)}>{loadingRuns ? "Loading…" : "More runs"}</button>}
        </section>
      </div>}
      {run && <AuditPanel key={run.id} run={run} onClose={() => {
        setRun(null);
        inspectButton.current?.focus();
      }} />}
    </main>
  );
}

function AuditPanel({ run, onClose }: { run: RunSummary; onClose: () => void }) {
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
        <button type="button" onClick={onClose}>Close audit</button>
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
      </>}
    </section>
  );
}
