import { useState } from "react";

import { analyzeResearch, explainResearch, type AgentAnalysis } from "./agentModel";
import { evidenceLink, type Research } from "./research";

const nextSteps: Record<NonNullable<AgentAnalysis["advice"]>["next_step"], string> = {
  add_candidates: "Add candidates to evaluate.",
  compare_candidates: "Compare the eligible candidates and their trade-offs.",
  verify_evidence: "Verify the missing, stale, or conflicting evidence.",
  review_candidate: "Review the eligible candidate against your preferences.",
  review_constraints: "Review the hard constraints and the evidence that ruled out candidates.",
  review_decisions: "Review previous decisions before reconsidering the remaining candidates.",
};

export function AgentAnalysisPanel({ research, connected }: { research: Research; connected: boolean }) {
  const [report, setReport] = useState<AgentAnalysis | null>(null);
  const [explanation, setExplanation] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const advice = report?.advice;
  const usesModel = research.mode === "model";

  async function run() {
    setError("");
    setBusy(true);
    setExplanation("");
    try {
      setReport(await analyzeResearch(research.id));
      if (usesModel) {
        setExplanation((await explainResearch(research.id)).text);
      }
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
        <button disabled={busy || (usesModel && !connected)} onClick={() => void run()}>
          {busy ? "Analyzing…" : usesModel ? "Analyze with model" : "Analyze candidates"}
        </button>
      </div>
      {usesModel && !connected && <p className="notice">Connect a model to analyze this research.</p>}
      {error && <p role="alert" className="error">{error}</p>}
      {report?.status === "awaiting_confirmation" && <p className="notice">Confirm the buying brief first.</p>}
      {advice && (
        <>
          <p>{nextSteps[advice.next_step]}</p>
          <p className="muted">{advice.eligible_candidate_ids.length} eligible · {advice.pending_candidate_ids.length} pending · {advice.incompatible_candidate_ids.length} incompatible</p>
          {!!advice.tradeoffs.length && <ul className="agent-tradeoffs">{advice.tradeoffs.map((item) =>
            <li key={item.field + ":" + item.candidate_ids.join(":")}>{item.description}{sources(item.evidence_ids)}</li>,
          )}</ul>}
          {!!report?.compatibility.length && <details>
            <summary>Compatibility checks</summary>
            <ul className="agent-checks">{report.compatibility.map((item) => {
              const name = research.candidates.find((candidate) => candidate.id === item.candidate_id)?.name;
              return <li key={item.candidate_id}>
                <strong>{name ?? item.candidate_id}</strong> · {item.status}
                <ul>{item.checks.map((check) =>
                  <li key={check.constraint}>{check.reason}{sources(check.evidence_ids)}</li>,
                )}</ul>
              </li>;
            })}</ul>
          </details>}
          {explanation && <div className="notice model-explanation">
            <strong>Model explanation</strong><p>{explanation}</p>
          </div>}
        </>
      )}
    </section>
  );
}
