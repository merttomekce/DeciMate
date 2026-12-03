import { useEffect, useRef, useState } from "react";

import { NeedsSummary } from "./NeedsSummary";
import { ProductOption, type ProductActions } from "./ProductOption";
import { WorkspaceIcon } from "./WorkspaceIcon";
import type { Research } from "./research";

const skipped = { budget: "No maximum", screen: "Any screen size", model: "Skipped", category: "Skipped" };

export function ShoppingConversation({ research, status, error, shortlistUrl, onReply, onContinue, onRun, ...actions }: ProductActions & {
  research: Research;
  status: string | null;
  error: string;
  shortlistUrl: string;
  onReply: (message: string | null) => Promise<boolean>;
  onContinue: () => void;
  onRun: () => void;
}) {
  const [answer, setAnswer] = useState("");
  const currentQuestion = useRef<HTMLParagraphElement>(null);
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const previous = useRef({ done: research.researched, turns: research.needs_turns.length });
  const { busy } = actions;
  const selected = research.candidates.find((item) => item.id === research.selection);
  const matches = research.candidates.filter((item) => item.status === "active" || item.status === "shortlisted");
  const awaitingEvidence = research.candidates.filter((item) => item.status === "pending");
  const excluded = research.candidates.filter((item) => item.status === "eliminated" && !item.dismissed);
  const hidden = research.candidates.filter((item) => item.dismissed);
  const savedCount = research.candidates.filter((item) => item.on_shortlist).length;
  const showResults = research.confirmed && (research.researched || research.candidates.length > 0);
  const pending = Boolean(research.follow_up && !research.confirmed && !research.needs_exhausted);
  const ready = !pending && !research.needs_exhausted && research.brief.category !== "other";

  useEffect(() => {
    if (research.researched && !previous.current.done) resultHeading.current?.focus();
    else if (research.needs_turns.length > previous.current.turns) currentQuestion.current?.focus();
    previous.current = { done: research.researched, turns: research.needs_turns.length };
  }, [research.researched, research.needs_turns.length]);

  async function reply(message: string | null) {
    if (await onReply(message)) setAnswer("");
  }
  const option = (item: Research["candidates"][number]) => (
    <ProductOption key={item.id} item={item} research={research} {...actions} />
  );
  const groups = [
    { title: "Matches your request", items: matches, empty: "No products have met every requirement yet." },
    { title: "Needs verification", items: awaitingEvidence, empty: "No products are waiting for evidence." },
    { title: "Outside your request", items: excluded, empty: "No products were ruled out by your requirements." },
  ];

  return (
    <section className="shopping-chat" aria-label="Research conversation">
      <ol className="chat-transcript" aria-label="Conversation">
        <li className="chat-message chat-user"><strong>You</strong><p>{research.request}</p></li>
        {research.needs_turns.map((turn, index) => (
          <li className="chat-turn" key={index}>
            <div className="chat-message chat-assistant"><strong>DeciMate</strong><p>{turn.question}</p></div>
            <div className="chat-message chat-user"><strong>You</strong><p>{turn.answer ?? skipped[turn.field]}</p></div>
          </li>
        ))}
        {pending && <li className="chat-message chat-assistant">
          <strong>DeciMate</strong><p id="needs-question" ref={currentQuestion} tabIndex={-1}>{research.follow_up}</p>
        </li>}
      </ol>

      {pending && <form className="panel reply-box" onSubmit={(event) => {
        event.preventDefault();
        if (!busy && answer.trim()) void reply(answer.trim());
      }}>
        <label htmlFor="needs-reply">Your reply</label>
        <textarea id="needs-reply" aria-describedby="needs-question" value={answer} rows={2} maxLength={2000}
          disabled={busy} onChange={(event) => setAnswer(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              if (!busy && answer.trim()) void reply(answer.trim());
            }
          }} />
        <div className="actions">
          <button type="submit" className="primary" disabled={busy || !answer.trim()}>Send reply <WorkspaceIcon name="arrowUp" /></button>
          {research.needs_field && research.needs_field !== "category" && <button type="button" disabled={busy} onClick={() => void reply(null)}>
            {research.needs_field === "model" ? "Skip question" : skipped[research.needs_field]}
          </button>}
        </div>
      </form>}

      {ready && <div className="chat-message chat-assistant needs-summary">
        <strong>DeciMate</strong><h2>Here’s what I understood</h2>
        <NeedsSummary brief={research.brief} />
      </div>}
      {!pending && !ready && <div className="chat-message chat-assistant">
        <strong>DeciMate</strong><p>Start a new chat with the type of product and the requirements you want me to use.</p>
      </div>}
      {status && <div className="chat-message chat-assistant" role="status"><strong>DeciMate</strong><p>{status}</p></div>}
      {error && <p className="error" role="alert">{error}</p>}
      {!showResults && ready && !busy && <div className="actions">
        <button className="primary" onClick={research.confirmed ? onRun : onContinue}>
          {error ? "Try finding products again" : "Find products"}
        </button>
      </div>}

      {showResults && <section className="shopping-results" aria-labelledby="shopping-results-heading">
        <div className="chat-message chat-assistant chat-result-intro">
          <strong>DeciMate</strong>
          <h2 id="shopping-results-heading" ref={resultHeading} tabIndex={-1}>Products to consider</h2>
          <p>{research.candidates.length ? "Save the options you want to compare." : "I couldn’t find products for this request."}</p>
          {research.mode === "demo" && <small className="muted">Demo results · sample products</small>}
        </div>
        {savedCount > 0 && <div className="shortlist-callout">
          <span aria-live="polite">{savedCount} {savedCount === 1 ? "product" : "products"} saved</span>
          <a href={shortlistUrl}>Open shortlist</a>
        </div>}
        {selected && <p className="notice">Your choice <strong>{selected.name}</strong></p>}
        {research.candidates.length > 0 && groups.map(({ title, items, empty }, index) => (
          index === 0 ? <section key={title} className="results-group" aria-label={title}>
            <h3>{title} <span className="muted">({items.length})</span></h3>
            {items.length ? <div className="shopping-products">{items.map(option)}</div> : <p className="muted">{empty}</p>}
          </section> : <details key={title} className="panel shopping-excluded" open={index === 1 || undefined}>
            <summary>{title} ({items.length})</summary>
            {items.length ? <div className="shopping-products">{items.map(option)}</div> : <p className="muted">{empty}</p>}
          </details>
        ))}
        {hidden.length > 0 && <details className="panel shopping-excluded">
          <summary>Hidden by you ({hidden.length})</summary>
          <div className="shopping-products">{hidden.map(option)}</div>
        </details>}
      </section>}
    </section>
  );
}
