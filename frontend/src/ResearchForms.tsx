import { useState } from "react";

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
  ["Television", "I want a TV, at least 50 inches, up to 30,000 TL for movies."],
  ["Laptop", "I need a portable laptop with good battery life for up to 35,000 TL."],
] as const;

export function NewResearchForm({ busy, onDraft }: { busy: boolean; onDraft: (request: string) => void }) {
  const [request, setRequest] = useState("");
  return (
    <div className="new-research">
      <form className="panel request" onSubmit={(event) => {
        event.preventDefault();
        if (request.trim()) onDraft(request);
      }}>
        <label htmlFor="new-request">What are you looking to buy?</label>
        <p className="muted">Include your budget and anything the product must have.</p>
        <textarea id="new-request" value={request} onChange={(event) => setRequest(event.target.value)} maxLength={2000}
          placeholder="I need a laptop for university with a budget of 30,000 TL." rows={5} required disabled={busy} />
        <div className="actions">
          <button className="primary" disabled={busy || !request.trim()}>Draft buying brief</button>
        </div>
      </form>
      <section className="examples" aria-label="Example requests">
        <h3>Try an example</h3>
        {examples.map(([label, example]) => (
          <button key={label} type="button" className="example" disabled={busy} onClick={() => setRequest(example)}>
            <strong>{label}</strong><span>{example}</span>
          </button>
        ))}
      </section>
    </div>
  );
}

export function BuyingBriefForm({ research, fields, busy, onChange, onSave, onRun, onCandidates, progress }: {
  research: Research;
  fields: BriefFields;
  busy: boolean;
  onChange: (fields: BriefFields) => void;
  onSave: (brief: Brief) => void;
  onRun: () => void;
  onCandidates: () => void;
  progress: string[];
}) {
  const edited = JSON.stringify(toBrief(fields)) !== JSON.stringify(research.brief);
  return (
    <section className="panel">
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
          <h3>Hard constraints</h3>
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
            <button className="primary" disabled={research.confirmed && !edited}>
              {research.confirmed ? "Save brief changes" : "Confirm brief"}
            </button>
            {research.confirmed && !research.researched && (
              <button type="button" disabled={edited} onClick={onRun}>Run demo research</button>
            )}
            {research.confirmed && <button type="button" disabled={edited} onClick={onCandidates}>Go to candidates</button>}
          </div>
        </fieldset>
      </form>
      {!!progress.length && <ul className="progress" aria-label="Research progress">
        {progress.map((message) => <li key={message}>{message}</li>)}
      </ul>}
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
