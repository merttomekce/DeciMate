import { demo } from "./demo";
import { useLayoutEffect, useRef, useState } from "react";

import { WorkspaceIcon } from "./WorkspaceIcon";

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

export function NewResearchForm({ busy, modelConnected, onDraft, pending }: {
  pending?: string | null;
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
          <p>{demo && !modelConnected ? "Try a TV or laptop search with sample data. Your search is processed online." : "Share your budget and priorities to compare store offers with second-hand listings."}</p>
        </header>
        <form className="request" onSubmit={(event) => {
          event.preventDefault();
          if (request.trim()) onDraft(request);
        }}>
          <label className="composer-label" htmlFor="new-request">What are you looking to buy?</label>
          <textarea id="new-request" ref={requestField} value={request} onChange={(event) => setRequest(event.target.value)}
            maxLength={2000} placeholder="I need a laptop for university for under €800."
            rows={3} required disabled={busy} />
          <div className="composer-footer">
            <button className="primary" disabled={busy || !request.trim()} aria-busy={!!pending}>
              {pending || "Find products"} <WorkspaceIcon name="arrowUp" />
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
      <section className="brief-sample" data-submitted-example={request === preview.request ? preview.icon : undefined} id="example-brief" aria-labelledby="example-brief-title">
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
