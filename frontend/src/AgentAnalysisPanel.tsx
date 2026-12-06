import { useState } from "react";

import { analyzeResearch, type AgentAnalysis, type AgentAnalysisResult } from "./agentModel";
import { evidenceLink, type Research } from "./research";

const nextSteps: Record<NonNullable<AgentAnalysis["advice"]>["next_step"], string> = {
  add_candidates: "Add candidates to evaluate.",
  compare_candidates: "Compare the eligible candidates and their trade-offs.",
  verify_evidence: "Verify the missing, stale, or conflicting evidence.",
  review_candidate: "Review the eligible candidate against your preferences.",
  review_constraints: "Review the hard constraints and the evidence that ruled out candidates.",
  review_decisions: "Review previous decisions before reconsidering the remaining candidates.",
};

const specialistLabels: Record<AgentAnalysis["specialists"][number]["name"], string> = {
  specifications: "Specifications",
  prices: "Prices",
  experiences: "User reviews",
};

export function AgentAnalysisPanel({ research, connected, onUpdate }: {
  research: Research;
  connected: boolean;
  onUpdate: (next: Research) => void;
}) {
  const [result, setResult] = useState<AgentAnalysisResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const current = result?.research.history.at(-1)?.id === research.history.at(-1)?.id ? result : null;
  const report = current?.report;
  const advice = report?.advice;
  const usesModel = research.mode === "model";
  const explain = usesModel && connected;

  async function run() {
    setError("");
    setBusy(true);
    setResult(null);
    try {
      const next = await analyzeResearch(research.id, explain);
      setResult(next);
      onUpdate(next.research);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "The analysis did not finish.");
    } finally {
      setBusy(false);
    }
  }

  function sources(ids: string[]) {
    if (!ids.length) return null;
    return <small className="agent-evidence-links">{ids.map((id, index) =>
      <a href={evidenceLink(research.id, id)} key={id} target="_blank" rel="noreferrer">Evidence {index + 1}</a>,
    )}</small>;
  }

  return (
    <section className="panel agent-panel">
      <div className="section-head">
        <h2>Agent analysis</h2>
        <button disabled={busy} onClick={() => void run()}>
          {busy ? "Analyzing…" : explain ? "Analyze with model" : "Analyze candidates"}
        </button>
      </div>
      {usesModel && !connected && <p className="notice">Connect a model for an explanation.</p>}
      {error && <p role="alert" className="error">{error}</p>}
      {current?.explanation_error && <p role="alert" className="error">{current.explanation_error}</p>}
      {report?.status === "awaiting_confirmation" && <p className="notice">Confirm the buying brief first.</p>}
      {advice && (
        <>
          <p>{nextSteps[advice.next_step]}</p>
          <p className="muted">{advice.eligible_candidate_ids.length} eligible · {advice.pending_candidate_ids.length} pending · {advice.incompatible_candidate_ids.length} incompatible</p>
          {!!advice.tradeoffs.length && <ul className="agent-tradeoffs">{advice.tradeoffs.map((item) =>
            <li key={item.field + ":" + item.candidate_ids.join(":")}>{item.description}{sources(item.evidence_ids)}</li>,
          )}</ul>}
          {!!report?.specialists.length && <ul aria-label="Specialist results">
            {report.specialists.map((item) => <li key={item.name}>
              {specialistLabels[item.name]} · {item.status}
            </li>)}
          </ul>}
          {!!advice.preference_findings.length && <ul aria-label="Review findings">
            {advice.preference_findings.map((item) => <li key={item.id}>
              <strong>{research.candidates.find((candidate) => candidate.id === item.candidate_id)?.name ?? item.candidate_id}</strong>
              {" · "}{item.preference}{" · "}{item.summary}{" "}
              <a href={item.source_url} target="_blank" rel="noreferrer">Source</a>
            </li>)}
          </ul>}
          {!!report?.compatibility.length && <details>
            <summary className="disclosure-action">Compatibility checks</summary>
            <ul className="agent-checks">{report.compatibility.map((item) => {
              const name = research.candidates.find((candidate) => candidate.id === item.candidate_id)?.name;
              return <li key={item.candidate_id}>
                <strong>{name ?? item.candidate_id}</strong> · {item.status}
                <ul>{item.checks.map((check) =>
                  <li key={check.constraint + (check.requirement ?? "")}>{check.reason}{sources(check.evidence_ids)}</li>,
                )}</ul>
              </li>;
            })}</ul>
          </details>}
          {current?.explanation && <div className="notice model-explanation">
            <strong>Model explanation</strong><p>{current.explanation}</p>
          </div>}
        </>
      )}
    </section>
  );
}
