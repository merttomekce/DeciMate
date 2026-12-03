import { useLayoutEffect, useRef, useState } from "react";

import { WorkspaceIcon } from "./WorkspaceIcon";

import { categories, type Brief, type Category } from "./research";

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
              {modelConnected ? "Start research chat" : "Start demo chat"} <WorkspaceIcon name="arrowUp" />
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

export function BriefEditor({ brief, busy, categoryLocked, onSave }: {
  brief: Brief;
  busy: boolean;
  categoryLocked: boolean;
  onSave: (brief: Brief) => void;
}) {
  const [fields, onChange] = useState(() => fieldsFor(brief));
  return (
    <form onSubmit={(event) => { event.preventDefault(); onSave(toBrief(fields)); }}>
      <fieldset disabled={busy}>
        <label className="category-field">Product category
          <select value={fields.category} disabled={categoryLocked} onChange={(event) =>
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
          <button type="submit" className="primary">{categoryLocked ? "Save brief changes" : "Save and find products"}</button>
        </div>
      </fieldset>
    </form>
  );
}
