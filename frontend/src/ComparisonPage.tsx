import { WorkspaceSelect } from "./WorkspaceSelect";
import { useEffect, useState } from "react";

import { analyzeResearch, type AgentAnalysis, type AgentAnalysisResult } from "./agentModel";
import { categoryLabel, fetchComparison, type ComparisonData, type Research, type ResearchSummary } from "./research";

export function ComparisonPage({
  research,
  sessions,
  chatUrl,
  shortlistUrl,
  busy,
  onOpen,
}: {
  research: Research | null;
  sessions: ResearchSummary[];
  chatUrl: string;
  shortlistUrl: string;
  busy: boolean;
  onOpen: (id: string) => void;
}) {
  const [report, setReport] = useState<AgentAnalysis | null>(null);
  const [reviewSummaries, setReviewSummaries] = useState<AgentAnalysisResult["review_summaries"]>({});
  const [reviewError, setReviewError] = useState("");
  const [data, setData] = useState<ComparisonData | null>(null);
  const [onlyDifferences, setOnlyDifferences] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const researchId = research?.id ?? null;
  const candidateFingerprint = research
    ? research.candidates.map((c) => `${c.id}:${c.status}:${c.on_shortlist}:${c.evidence.length}:${c.attributes.length}`).join("|")
    : "";

  const modelResearch = research?.mode === "model";
  const briefVersion = research?.brief_version;

  useEffect(() => {
    if (!researchId) {
      setData(null);
      return;
    }
    const controller = new AbortController();
    setReport(null);
    setReviewSummaries({});
    setData(null);
    setLoading(true);
    setError("");
    setReviewError("");
    async function load(id: string) {
      const { signal } = controller;
      let comparison: ComparisonData;
      try {
        comparison = await fetchComparison(id, signal);
      } catch (problem) {
        if (!signal.aborted) setError(problem instanceof Error ? problem.message : "Could not load comparison.");
        return;
      } finally {
        if (!signal.aborted) setLoading(false);
      }
      if (signal.aborted) return;
      setData(comparison);
      if (!modelResearch || !comparison.candidates.some(c => c.review_documents > 0)) return;
      try {
        const result = await analyzeResearch(id, false, signal);
        if (!signal.aborted) {
          setReport(result.report);
          setReviewSummaries(result.review_summaries ?? {});
        }
      } catch (problem) {
        if (!signal.aborted) setReviewError(problem instanceof Error ? problem.message : "Review analysis failed.");
      }
    }
    void load(researchId);
    return () => controller.abort();
  }, [researchId, candidateFingerprint, modelResearch, briefVersion]);

  const experienceRun = report?.specialists.find(run => run.name === "experiences");
  const rows = (data?.rows ?? []).filter((r) => !onlyDifferences || r.has_difference);

  return (
    <section className="shortlist-page" aria-labelledby="compare-title">
      <header className="shortlist-heading">
        <div>
          <h1 id="compare-title">Feature Comparison</h1>
          <p className="muted">
            Side-by-side category comparison of shortlisted and viable products backed by verified evidence.
          </p>
        </div>
        <div className="actions">
          <a className="action-link" href={shortlistUrl}>Open Shortlist</a>
          <a className="action-link" href={chatUrl}>{research ? "Back to chat" : "Open research chat"}</a>
        </div>
      </header>

      {sessions.length > 0 && (
        <label className="shortlist-session">
          Research conversation
          <WorkspaceSelect value={research?.id ?? ""} onValueChange={(value) => onOpen(value)} disabled={busy}>
            {!research && <option value="" disabled>Choose a conversation</option>}
            {sessions.map((item) => (
              <option key={item.id} value={item.id}>
                {categoryLabel(item.category)} · {item.shortlisted} saved · {item.request.slice(0, 72)}
              </option>
            ))}
          </WorkspaceSelect>
        </label>
      )}

      {!research && <p className="empty">Select a research session to compare products.</p>}
      {loading && <p role="status">Loading comparison…</p>}
      {error && <p className="error" role="alert">{error}</p>}

      {data && data.candidates.length === 0 && (
        <div className="panel">
          <h2>No products to compare</h2>
          <p className="muted">Shortlist or confirm viable products in your research chat to compare specifications side by side.</p>
          <a className="action-link" href={chatUrl}>Go to conversation</a>
        </div>
      )}

      {data && data.candidates.length > 0 && (
        <section className="panel">
          <div className="section-head">
            <h2>{categoryLabel(data.category)} Comparison ({data.candidates.length})</h2>
            <label className="check compare-diff-toggle">
              <input type="checkbox" checked={onlyDifferences} onChange={(e) => setOnlyDifferences(e.target.checked)} />
              Highlight differences only
            </label>
          </div>
          {reviewError && <p role="alert" className="error">{reviewError}</p>}
          <div className="table-scroll" tabIndex={0} aria-label="Feature comparison table">
            <table>
              <thead>
                <tr>
                  <th scope="col">Specification</th>
                  {data.candidates.map((c) => (
                    <th scope="col" key={c.id}>
                      <div className="compare-col-head">
                        {c.image_url && <img src={c.image_url} alt={c.name} className="compare-thumb" />}
                        <div>
                          {c.product_url ? (
                            <a href={c.product_url} target="_blank" rel="noreferrer">{c.name}</a>
                          ) : (
                            <span>{c.name}</span>
                          )}
                          {(c.brand || c.model_code) && (
                            <small className="muted" style={{ display: "block" }}>
                              {[c.brand, c.model_code].filter(Boolean).join(" · ")}
                            </small>
                          )}
                        </div>
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th scope="row">User experience</th>
                  {data.candidates.map(c => {
                    const findings = report?.advice?.preference_findings.filter(f => f.candidate_id === c.id) ?? [];
                    const analyzed = experienceRun?.candidate_ids.includes(c.id);
                    const summary = reviewSummaries?.[c.id];
                    return <td key={c.id}>
                      {summary && <div className="comparison-finding">
                        <strong>Review themes · {summary.review_count} reviews</strong>
                        {summary.themes.map(theme => <div key={theme.label}>
                          <strong>{theme.label} · {theme.sentiment}</strong>
                          {([theme.positive, theme.negative] as const).map((side, index) => side.summary &&
                            <p key={index}>{side.summary} {side.citations[0] &&
                              <a href={side.citations[0].source_url} target="_blank" rel="noreferrer">Open review</a>}</p>) }
                        </div>)}
                      </div>}
                      {findings.map(f => <div key={f.id} className="comparison-finding">
                        <strong>{f.preference}</strong><p>{f.summary}</p>
                        <small><a href={f.source_url} target="_blank" rel="noreferrer">Open review</a> · {new Date(f.checked_at).toLocaleDateString()}</small>
                      </div>)}
                      {findings.length > 0 && experienceRun?.missing_review_evidence?.filter(m => m.candidate_id === c.id).map(m =>
                        <p key={m.preference} className="muted">{m.preference} · No supporting review</p>)}
                      {!findings.length && !summary && <span className="muted">{!c.review_documents ? "No sourced reviews for this product."
                        : research?.mode === "demo" ? "Sample reviews. Preference analysis uses model research."
                        : reviewError ? "Review analysis unavailable."
                        : !report ? "Analyzing reviews…"
                        : !analyzed ? "No preference analysis for this product."
                        : experienceRun?.status === "unavailable" ? "Analysis unavailable. Check your model connection and reopen comparison."
                        : "No review supports the requested preferences."}</span>}
                    </td>;
                  })}
                </tr>
                {rows.map((row) => (
                  <tr key={row.key} className={row.has_difference ? "compare-row-diff" : undefined}>
                    <th scope="row">
                      {row.label}
                      {row.has_difference && <small className="compare-diff-tag">differs</small>}
                    </th>
                    {data.candidates.map((c) => {
                      const cell = row.cells[c.id];
                      if (!cell) return <td key={c.id} className="muted">Unavailable</td>;
                      return (
                        <td key={c.id} className={cell.status === "unavailable" ? "muted" : undefined}>
                          <div>
                            {cell.display}
                            {cell.status === "inferred" && <small className="muted"> (inferred)</small>}
                            {cell.status === "conflicting" && <small className="error"> (conflicting)</small>}
                          </div>
                          {cell.source_url && (
                            <small>
                              <a href={cell.source_url} target="_blank" rel="noreferrer">
                                {cell.source_label || "Source"}
                              </a>
                            </small>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </section>
  );
}
