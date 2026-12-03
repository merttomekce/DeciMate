import { useEffect, useState } from "react";
import { reviewPassages, reviewThemes, type ReviewPassage, type ReviewTheme } from "./research";

function Citations({ passages }: { passages: ReviewPassage[] }) {
  return <ul className="review-citations">{passages.map(p => <li key={p.id}>
    <blockquote>{p.text}</blockquote>
    <small>{p.model_code} · Checked <time dateTime={p.checked_at}>{new Date(p.checked_at).toLocaleString()}</time></small>
    <div>{p.mode === "fixture" ? <small>Synthetic demo review</small> :
      <a href={p.source_url} target="_blank" rel="noreferrer">Open {new URL(p.source_url).hostname} source</a>}</div>
  </li>)}</ul>;
}

export function ComparisonReviews({ researchId, model }: { researchId: string; model: string }) {
  const [passages, setPassages] = useState<ReviewPassage[]>([]);
  const [themes, setThemes] = useState<ReviewTheme[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function load() {
      setLoading(true);
      setError("");
      try {
        const all = (await reviewPassages(researchId, model, signal)).filter(p => p.kind === "review");
        const latest = new Map<string, ReviewPassage>();
        for (const p of all) {
          const prev = latest.get(p.source_url);
          const time = Date.parse(p.checked_at);
          const previousTime = prev ? Date.parse(prev.checked_at) : -Infinity;
          if (!prev || time > previousTime || (time === previousTime && p.document_id > prev.document_id)) {
            latest.set(p.source_url, p);
          }
        }
        const current = all.filter(p => latest.get(p.source_url)?.document_id === p.document_id);
        if (signal.aborted) return;
        setPassages(current);
        if (current.length) {
          const method = current.every(p => p.mode === "fixture") ? "fixture" : "model";
          const result = await reviewThemes(researchId, model, method, signal);
          if (!signal.aborted) setThemes(result.themes);
        }
      } catch (e) {
        if (!signal.aborted) {
          const message = e instanceof Error ? e.message : "Could not load review findings.";
          setError(message === "Configure a review model to enable model synthesis."
            ? "Review summaries need a configured review model. The saved reviews are available below." : message);
        }
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => controller.abort();
  }, [researchId, model, attempt]);

  return <div className="comparison-reviews">
    {loading && <small role="status">Loading review findings…</small>}
    {themes.map(theme => <section key={theme.label}>
      <strong>{theme.label}</strong>
      {(["positive", "negative"] as const).map(side => {
        const finding = theme[side];
        if (!finding.review_count) return null;
        return <div key={side}><small>{side === "positive" ? "Positive" : "Negative"}</small>
          <p>{finding.summary}</p>
          <details><summary>{finding.review_count} supporting {finding.review_count === 1 ? "review" : "reviews"}</summary>
            <Citations passages={finding.citations} /></details></div>;
      })}
    </section>)}
    {error && <div role="status"><p>{error}</p><button onClick={() => setAttempt(n => n + 1)}>Retry</button></div>}
    {!loading && !error && !passages.length && <small>No reviews saved for this model.</small>}
    {!!passages.length && <details><summary>All saved reviews ({new Set(passages.map(p => p.source_url)).size})</summary>
      <Citations passages={passages} /></details>}
  </div>;
}
