import { useLayoutEffect, useRef, useState } from "react";

import { WorkspaceIcon } from "./WorkspaceIcon";

import type { ModelSource } from "./agentModel";
import { categories, type Brief, type Category, type ManualCandidate, type Research } from "./research";

export type BriefFields = { category: Category; budget: string; screen: string; preferences: string };

export function fieldsFor(brief: Brief): BriefFields {
  return {
    category: brief.category,
    budget: brief.budget_try?.toString() ?? "",
    screen: brief.min_screen_inches?.toString() ?? "",
    preferences: brief.preferences.join("\n"),
  };
}

export function toBrief(fields: BriefFields): Brief {
  return {
    category: fields.category,
    budget_try: fields.budget === "" ? null : Number(fields.budget),
    min_screen_inches: fields.screen === "" ? null : Number(fields.screen),
    preferences: fields.preferences.split("\n").map((item) => item.trim()).filter(Boolean),
  };
}

const examples = [
  {
    icon: "television",
    name: "Television",
    request: "I want a TV, at least 50 inches, up to 30,000 TL for movies.",
    budget: "Up to 30,000 TL",
    requirement: ["Minimum size", "50 inches"],
    priority: "Movies",
  },
  {
    icon: "laptop",
    name: "Laptop",
    request: "I need a portable laptop with good battery life for up to 35,000 TL.",
    budget: "Up to 35,000 TL",
    requirement: ["Preference", "Good battery life"],
    priority: "Portability",
  },
] as const;

export function NewResearchForm({ busy, modelConnected, onDraft }: {
  busy: boolean; modelConnected: boolean; onDraft: (request: string) => void;
}) {
  const [request, setRequest] = useState("");
  const [activeExample, setActiveExample] = useState<(typeof examples)[number] | null>(null);
  const requestField = useRef<HTMLTextAreaElement>(null);
  const sampleLayout = useRef<HTMLDivElement>(null);
  const preview = activeExample ?? examples[0];

  useLayoutEffect(() => {
    if (!activeExample) return;
    for (const animation of sampleLayout.current?.getAnimations({ subtree: true }) ?? []) {
      animation.currentTime = 0;
      animation.play();
    }
  }, [activeExample]);

  return (
    <section className="new-research" aria-labelledby="welcome-title">
      <div className="welcome-entry">
        <header className="welcome">
          <h1 id="welcome-title">Find what fits.</h1>
          <p>Tell us what you’re looking for. Start with your budget and what matters most.</p>
        </header>
        <form className="request" onSubmit={(event) => {
          event.preventDefault();
          if (request.trim()) onDraft(request);
        }}>
          <label className="composer-label" htmlFor="new-request">What are you looking to buy?</label>
          <textarea id="new-request" ref={requestField} value={request} onChange={(event) => setRequest(event.target.value)}
            maxLength={2000} placeholder="I need a laptop for university with a budget of 30,000 TL."
            rows={3} required disabled={busy} />
          <div className="composer-footer">
            <button className="primary" disabled={busy || !request.trim()}>
              {modelConnected ? "Draft brief with model" : "Draft demo brief"} <WorkspaceIcon name="arrowUp" />
            </button>
          </div>
        </form>
        <section className="examples" aria-labelledby="examples-heading">
          <h2 id="examples-heading">Try an example</h2>
          <div className="example-list">
            {examples.map((example) => (
              <button key={example.icon} type="button" className="example" disabled={busy}
                aria-pressed={request === example.request} aria-controls="example-brief"
                onClick={() => {
                  setRequest(example.request);
                  setActiveExample(example);
                  requestField.current?.focus({ preventScroll: true });
                }}>
                <WorkspaceIcon name={example.icon} />{example.name}
              </button>
            ))}
          </div>
        </section>
      </div>
      <section className="brief-sample" id="example-brief" aria-labelledby="example-brief-title">
        <h2 id="example-brief-title">Example brief</h2>
        <div className="sample-layout" ref={sampleLayout} data-animate={!!activeExample}>
          <div className="sample-product">
            <span className="sample-icon"><WorkspaceIcon name={preview.icon} /></span>
            <strong>{preview.name}</strong>
          </div>
          <dl className="sample-branches">
            <div><dt>Budget</dt><dd>{preview.budget}</dd></div>
            <div><dt>{preview.requirement[0]}</dt><dd>{preview.requirement[1]}</dd></div>
            <div><dt>Priority</dt><dd>{preview.priority}</dd></div>
          </dl>
        </div>
      </section>
    </section>
  );
}

export function BuyingBriefForm({ research, fields, busy, allowDemo, onChange, onSave, onRun, onCandidates, progress }: {
  research: Research;
  fields: BriefFields;
  busy: boolean;
  allowDemo: boolean;
  onChange: (fields: BriefFields) => void;
  onSave: (brief: Brief) => void;
  onRun: () => void;
  onCandidates: () => void;
  progress: string[];
}) {
  const edited = JSON.stringify(toBrief(fields)) !== JSON.stringify(research.brief);
  return (
    <section className="panel brief-panel">
      <div className="section-head">
        <h2>Buying brief</h2>
        <span className="status-label">{research.confirmed && !edited ? "Confirmed" : "Draft"}</span>
      </div>
      {research.follow_up && <p className="notice">{research.follow_up}</p>}
      <form onSubmit={(event) => { event.preventDefault(); onSave(toBrief(fields)); }}>
        <fieldset disabled={busy}>
          <label className="category-field">Product category
            <select value={fields.category} disabled={research.researched || !!research.candidates.length} onChange={(event) =>
              onChange({ ...fields, category: event.target.value as Category })}>
              {categories.map(([key, label]) => <option value={key} key={key}>{label}</option>)}
            </select>
          </label>
          <h3>Must-haves</h3>
          <div className="fields">
            <label>Maximum budget (TL)
              <input type="number" min={1} max={100000000} value={fields.budget} onChange={(event) =>
                onChange({ ...fields, budget: event.target.value })} placeholder="Any budget" />
            </label>
            <label>Minimum screen size (in)
              <input type="number" min={0.1} max={200} step="any" value={fields.screen} onChange={(event) =>
                onChange({ ...fields, screen: event.target.value })} placeholder="Any size" />
            </label>
          </div>
          <label className="preferences">Preferences
            <textarea value={fields.preferences} rows={3} placeholder="One preference per line" onChange={(event) =>
              onChange({ ...fields, preferences: event.target.value })} />
          </label>
          <div className="actions">
            {(!research.confirmed || edited) && (
              <button className="primary">{research.confirmed ? "Save brief changes" : "Confirm brief"}</button>
            )}
            {allowDemo && research.confirmed && !research.researched && (
              <button className={edited ? undefined : "primary"} type="button" disabled={edited} onClick={onRun}>Run demo research</button>
            )}
            {research.confirmed && <button type="button" disabled={edited} onClick={onCandidates}>View products</button>}
          </div>
        </fieldset>
      </form>
      {!!progress.length && <ul className="progress" aria-label="Research progress">
        {progress.map((message) => <li key={message}>{message}</li>)}
      </ul>}
    </section>
  );
}

const emptySource = (): ModelSource => ({ url: "", text: "", checked: false });

export function ModelSourcesForm({ busy, connected, briefSaved, onRun }: {
  busy: boolean;
  connected: boolean;
  briefSaved: boolean;
  onRun: (sources: ModelSource[]) => Promise<boolean>;
}) {
  const [sources, setSources] = useState<ModelSource[]>([emptySource()]);

  function change(index: number, patch: Partial<ModelSource>) {
    setSources((previous) => previous.map((source, position) => position === index ? { ...source, ...patch } : source));
  }

  return (
    <section className="panel agent-panel">
      <h2>Research with model</h2>
      <p className="muted">Add product links and paste the relevant text. The model extracts candidates and quotes the evidence it used.</p>
      {!connected && <p className="notice">Connect a model to continue this research.</p>}
      {!briefSaved && <p className="notice">Save your brief changes before researching sources.</p>}
      <form onSubmit={async (event) => {
        event.preventDefault();
        if (await onRun(sources)) setSources([emptySource()]);
      }}>
        <fieldset disabled={busy || !connected || !briefSaved}>
          {sources.map((source, index) => <div className="model-source" key={index}>
            <div className="section-head">
              <h3>Source {index + 1}</h3>
              {sources.length > 1 && <button type="button" onClick={() =>
                setSources((previous) => previous.filter((_, position) => position !== index))}>Remove</button>}
            </div>
            <label>Product URL<input type="url" value={source.url} onChange={(e) => change(index, { url: e.target.value })} required /></label>
            <label>Relevant excerpt<textarea rows={4} maxLength={6000} value={source.text}
              onChange={(e) => change(index, { text: e.target.value })} required /></label>
            <label className="check"><input type="checkbox" checked={source.checked}
              onChange={(e) => change(index, { checked: e.target.checked })} /> I checked the excerpt against the source</label>
          </div>)}
          <div className="actions">
            <button type="button" disabled={sources.length === 6} onClick={() => setSources((previous) => [...previous, emptySource()])}>Add source</button>
            <button className="primary">Run model research</button>
          </div>
        </fieldset>
      </form>
    </section>
  );
}

export function ManualCandidateForm({ busy, onAdd }: {
  busy: boolean;
  onAdd: (candidate: ManualCandidate) => Promise<boolean>;
}) {
  return (
    <details className="panel add-candidate">
      <summary>Add a candidate from your source</summary>
      <p className="muted">Record facts from a page you checked. Leave missing values blank.</p>
      <form onSubmit={async (event) => {
        event.preventDefault();
        const form = event.currentTarget;
        const data = new FormData(form);
        const text = (name: string) => String(data.get(name) ?? "").trim();
        const number = (name: string) => text(name) ? Number(text(name)) : null;
        const saved = await onAdd({
          name: text("name"),
          model_code: text("model_code") || null,
          source_url: text("source_url"),
          price_try: number("price_try"),
          screen_inches: number("screen_inches"),
          note: text("note") || null,
          source_checked: data.has("source_checked"),
        });
        if (saved) form.reset();
      }}>
        <fieldset disabled={busy}>
          <div className="fields">
            <label>Product name<input name="name" maxLength={240} required /></label>
            <label>Model code<input name="model_code" maxLength={240} /></label>
          </div>
          <label>Source URL<input name="source_url" type="url" placeholder="https://…" required /></label>
          <div className="fields">
            <label>Price (TL)<input name="price_try" type="number" min={1} max={100000000} /></label>
            <label>Screen size (in)<input name="screen_inches" type="number" min={0.1} max={200} step="any" /></label>
          </div>
          <label>Comparison note<input name="note" maxLength={240} /></label>
          <label className="check"><input name="source_checked" type="checkbox" /> I checked these values against the source</label>
          <div className="actions"><button className="primary">Save candidate</button></div>
        </fieldset>
      </form>
    </details>
  );
}
