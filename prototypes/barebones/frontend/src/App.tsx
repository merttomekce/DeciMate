import { useCallback, useEffect, useState } from "react";

import { CandidateDetails } from "./CandidateDetails";
import { DecisionMap } from "./DecisionMap";
import {
  categories, draftResearch, listResearch, openResearch, runResearch, saveBrief, saveDecision,
  saveSelection, type Brief, type Category, type Research, type ResearchSummary,
} from "./research";
import "./styles.css";

type BriefFields = { category: Category; budget: string; screen: string; preferences: string };

function fieldsFor(brief: Brief): BriefFields {
  return {
    category: brief.category,
    budget: brief.budget_try?.toString() ?? "",
    screen: brief.min_screen_inches?.toString() ?? "",
    preferences: brief.preferences.join("\n"),
  };
}

function toBrief(fields: BriefFields): Brief {
  return {
    category: fields.category,
    budget_try: fields.budget === "" ? null : Number(fields.budget),
    min_screen_inches: fields.screen === "" ? null : Number(fields.screen),
    preferences: fields.preferences.split("\n").map((item) => item.trim()).filter(Boolean),
  };
}

export function App() {
  const [request, setRequest] = useState("");
  const [sessions, setSessions] = useState<ResearchSummary[]>([]);
  const [research, setResearch] = useState<Research | null>(null);
  const [fields, setFields] = useState<BriefFields | null>(null);
  const [candidateId, setCandidateId] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>("Loading saved research…");
  const [error, setError] = useState("");
  const [progress, setProgress] = useState<string[]>([]);

  const present = useCallback((next: Research, opening = false) => {
    setResearch(next);
    setFields(fieldsFor(next.brief));
    setCandidateId((previous) =>
      (!opening && next.candidates.some((item) => item.id === previous) ? previous : null)
      ?? next.selection ?? next.candidates[0]?.id ?? null,
    );
    if (opening) setProgress([]);
    setSessions((previous) => [
      { id: next.id, request: next.request, category: next.brief.category },
      ...previous.filter((item) => item.id !== next.id),
    ]);
    const url = new URL(window.location.href);
    url.searchParams.set("research", next.id);
    window.history.replaceState(null, "", url);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    async function restore() {
      try {
        setSessions(await listResearch(controller.signal));
        const id = new URLSearchParams(window.location.search).get("research");
        if (id) present(await openResearch(id, controller.signal), true);
      } catch (problem) {
        if (!controller.signal.aborted) {
          setError(problem instanceof Error ? problem.message : "Could not restore research.");
        }
      } finally {
        if (!controller.signal.aborted) setBusy(null);
      }
    }
    void restore();
    return () => controller.abort();
  }, [present]);

  async function perform(label: string, action: () => Promise<Research>, opening = false) {
    setBusy(label);
    setError("");
    try {
      present(await action(), opening);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "The request failed.");
    } finally {
      setBusy(null);
    }
  }

  const candidate = research?.candidates.find((item) => item.id === candidateId);
  const final = research?.candidates.find((item) => item.id === research.selection);
  const edited = fields && research && JSON.stringify(toBrief(fields)) !== JSON.stringify(research.brief);

  return (
    <main className="workspace">
      <header className="header">
        <h1>DeciMate Barebones</h1>
        <label>
          Saved research
          <select disabled={!!busy || !sessions.length} value={research?.id ?? ""} onChange={(event) => {
            const id = event.target.value;
            if (id) void perform("Opening saved research…", () => openResearch(id), true);
          }}>
            <option value="" disabled>Open a session</option>
            {sessions.map((item) => <option key={item.id} value={item.id}>{item.request.slice(0, 80)}</option>)}
          </select>
        </label>
      </header>
      <p className="demo-note">Demo data · Synthetic products and prices. Television and laptop catalogs available.</p>
      <form className="request" onSubmit={(event) => {
        event.preventDefault();
        if (request.trim()) void perform("Drafting brief…", () => draftResearch(request), true);
      }}>
        <label>
          What are you looking to buy?
          <textarea value={request} onChange={(event) => setRequest(event.target.value)} maxLength={2000}
            placeholder="I want a TV, at least 50 inches, up to 30,000 TL for movies." rows={2} required />
        </label>
        <button className="primary" disabled={!!busy || !request.trim()}>Draft brief</button>
      </form>
      <div role="status">{busy}</div>
      {error && <p role="alert" className="error">{error}</p>}
      {research && fields && (
        <>
          <section className="section">
            <h2>Buying brief</h2>
            <p className="muted">{research.request}</p>
            {research.follow_up && <p>{research.follow_up}</p>}
            <form onSubmit={(event) => {
              event.preventDefault();
              void perform("Saving brief…", () => saveBrief(research.id, toBrief(fields)));
            }}>
              <fieldset disabled={!!busy}>
                <div className="fields">
                  <label>Category
                    <select value={fields.category} disabled={research.researched} onChange={(event) =>
                      setFields({ ...fields, category: event.target.value as Category })}>
                      {categories.map(([key, label]) => <option value={key} key={key}>{label}</option>)}
                    </select>
                  </label>
                  <label>Maximum budget (TL)
                    <input type="number" min={1} max={100000000} value={fields.budget} onChange={(event) =>
                      setFields({ ...fields, budget: event.target.value })} />
                  </label>
                  <label>Minimum screen size (in)
                    <input type="number" min={0.1} max={200} step="any" value={fields.screen} onChange={(event) =>
                      setFields({ ...fields, screen: event.target.value })} />
                  </label>
                </div>
                <label>Preferences (one per line)
                  <textarea value={fields.preferences} rows={2} onChange={(event) =>
                    setFields({ ...fields, preferences: event.target.value })} />
                </label>
                <div className="actions">
                  <button className="primary" disabled={research.confirmed && !edited}>
                    {research.confirmed ? "Save brief changes" : "Confirm brief"}
                  </button>
                  {research.confirmed && !edited && <span className="muted">Confirmed</span>}
                  {research.confirmed && !research.researched && (
                    <button type="button" disabled={!!edited} onClick={() => {
                      setProgress([]);
                      void perform("Running demo research…", () =>
                        runResearch(research.id, (message) => setProgress((previous) => [...previous, message])));
                    }}>Run demo research</button>
                  )}
                </div>
              </fieldset>
            </form>
            {!!progress.length && <ul aria-label="Research progress">{progress.map((message) => <li key={message}>{message}</li>)}</ul>}
          </section>
          {research.researched && !research.candidates.length && (
            <p>No demo catalog for this category. Start a television or laptop session to explore the map.</p>
          )}
          {!!research.candidates.length && (
            <section className="section">
              <h2>Decision map</h2>
              <div className="results">
                <div>
                  <DecisionMap key={research.id} research={research} selected={candidateId} onSelect={setCandidateId} />
                  <ul className="candidate-list" aria-label="Candidates">
                    {research.candidates.map((item) => <li key={item.id}>
                      <button aria-pressed={candidateId === item.id} onClick={() => setCandidateId(item.id)}>
                        {item.name} <span className={"state " + item.status}>{item.status}</span>
                      </button>
                    </li>)}
                  </ul>
                </div>
                {candidate && <CandidateDetails
                  key={candidate.id}
                  candidate={candidate}
                  researchId={research.id}
                  busy={!!busy}
                  selected={research.selection === candidate.id}
                  onDecide={(action, reason) => void perform("Saving decision…", () =>
                    saveDecision(research.id, candidate.id, action, reason))}
                  onSelect={() => void perform("Saving final choice…", () =>
                    saveSelection(research.id, research.selection === candidate.id ? null : candidate.id))}
                />}
              </div>
            </section>
          )}
          {final && (
            <section className="section">
              <h2>Final choice</h2>
              <button onClick={() => setCandidateId(final.id)}>{final.name}</button>
              <p>{final.reason} {final.note}</p>
              <ul>{research.candidates.filter((item) => item.status === "pending" || item.status === "eliminated")
                .map((item) => <li key={item.id}><strong>{item.name}</strong> · {item.reason}</li>)}</ul>
            </section>
          )}
          {!!research.history.length && (
            <section className="section">
              <h2>Decision history</h2>
              <ol className="history">
                {[...research.history].reverse().map((event) => <li key={event.id}>
                  <time dateTime={event.at}>{new Date(event.at).toLocaleString()}</time>
                  {" · "}{research.candidates.find((item) => item.id === event.candidate_id)?.name ?? "Research"}
                  {" · "}{event.reason}
                </li>)}
              </ol>
            </section>
          )}
        </>
      )}
    </main>
  );
}
