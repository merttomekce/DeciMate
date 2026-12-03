import { useEffect, useRef, useState } from "react";

import { ProductOption, type ProductActions } from "./ProductOption";
import { BriefEditor } from "./ResearchForms";
import { WorkspaceIcon } from "./WorkspaceIcon";
import { categoryLabel, type Brief, type Research } from "./research";

export function ShoppingConversation({ research, status, error, shortlistUrl, onReply, onConfirm, onRun, ...actions }: ProductActions & {
  research: Research;
  status: string | null;
  error: string;
  shortlistUrl: string;
  onReply: (message: string | null) => Promise<boolean>;
  onConfirm: (brief: Brief) => void;
  onRun: () => void;
}) {
  const [answer, setAnswer] = useState("");
  const currentQuestion = useRef<HTMLParagraphElement>(null);
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const previous = useRef({ done: research.researched, turns: research.needs_turns.length });
  const { busy } = actions;
  const brief = research.brief;
  const selected = research.candidates.find((item) => item.id === research.selection);
  const products = research.candidates.filter((item) => item.status !== "eliminated");
  const excluded = research.candidates.filter((item) => item.status === "eliminated" && !item.dismissed);
  const dismissed = research.candidates.filter((item) => item.dismissed);
  const savedCount = research.candidates.filter((item) => item.on_shortlist).length;
  const showResults = research.researched || research.candidates.length > 0;
  const pending = research.follow_up && !research.confirmed;
  const requiresCategory = brief.category === "other" && !pending && !research.confirmed;

  useEffect(() => {
    if (research.researched && !previous.current.done) resultHeading.current?.focus();
    else if (research.needs_turns.length > previous.current.turns) currentQuestion.current?.focus();
    previous.current = { done: research.researched, turns: research.needs_turns.length };
  }, [research.researched, research.needs_turns.length]);

  async function reply(message: string | null) {
    if (await onReply(message)) setAnswer("");
  }

  return (
    <section className="shopping-chat" aria-label="Research conversation">
      <ol className="chat-transcript" aria-label="Conversation">
        <li className="chat-message chat-user"><strong>You</strong><p>{research.request}</p></li>
        {research.needs_turns.map((turn, index) => (
          <li className="chat-turn" key={index}>
            <div className="chat-message chat-assistant"><strong>DeciMate</strong><p>{turn.question}</p></div>
            <div className="chat-message chat-user"><strong>You</strong><p>{turn.answer ?? "Skipped"}</p></div>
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
        <textarea id="needs-reply" aria-describedby="needs-question" value={answer}
          rows={2} maxLength={2000} disabled={busy} onChange={(event) => setAnswer(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              if (!busy && answer.trim()) void reply(answer.trim());
            }
          }} />
        <div className="actions">
          <button type="submit" className="primary" disabled={busy || !answer.trim()}>Send reply <WorkspaceIcon name="arrowUp" /></button>
          {research.needs_field !== "category" && <button type="button" disabled={busy} onClick={() => void reply(null)}>
            {research.needs_field === "budget" ? "No budget limit" : research.needs_field === "screen" ? "Any screen size" : "Skip question"}
          </button>}
        </div>
      </form>}

      {requiresCategory && <div className="chat-message chat-assistant">
        <strong>DeciMate</strong><p>Choose a product type in your search details so I can look for options.</p>
      </div>}
      {status && <div className="chat-message chat-assistant" role="status"><strong>DeciMate</strong><p>{status}</p></div>}
      {error && <p className="error" role="alert">{error}</p>}
      {!showResults && !pending && !busy && !requiresCategory && <div className="actions">
        <button className="primary" onClick={() => research.confirmed ? onRun() : onConfirm(brief)}>
          {error ? "Try finding products again" : "Find products"}
        </button>
      </div>}

      {showResults && <section className="shopping-results" aria-labelledby="shopping-results-heading">
        <div className="chat-message chat-assistant chat-result-intro">
          <strong>DeciMate</strong>
          <h2 id="shopping-results-heading" ref={resultHeading} tabIndex={-1}>Products to consider</h2>
          <p>{products.length ? "Save the ones you’re considering to compare them side by side." :
            "I couldn’t find an available match. You can adjust the search details below."}</p>
          {research.mode === "demo" && <small className="muted">Demo results · sample products</small>}
        </div>
        {(savedCount > 0 || dismissed.length > 0) && <div className="shortlist-callout">
          <span aria-live="polite">{savedCount} {savedCount === 1 ? "product" : "products"} saved</span>
          <a href={shortlistUrl}>Open shortlist</a>
        </div>}
        {selected && <p className="notice">Your choice <strong>{selected.name}</strong></p>}
        <div className="shopping-products">{products.map((item) => <ProductOption key={item.id} item={item}
          research={research} {...actions} />)}</div>
        {dismissed.length > 0 && <details className="panel shopping-excluded">
          <summary>Dismissed products ({dismissed.length})</summary>
          <div className="shopping-products">{dismissed.map((item) => <ProductOption key={item.id} item={item}
            research={research} {...actions} />)}</div>
        </details>}
        {excluded.length > 0 && <details className="panel shopping-excluded">
          <summary>Outside your brief ({excluded.length})</summary>
          <div className="shopping-products">{excluded.map((item) => <ProductOption key={item.id} item={item}
            research={research} {...actions} />)}</div>
        </details>}
      </section>}

      <details className="panel search-details" key={research.id + "-" + requiresCategory} open={requiresCategory || undefined}>
        <summary>Search details</summary>
        <dl className="shopping-needs">
          <div><dt>Product</dt><dd>{brief.category === "other" ? "Not specified" : categoryLabel(brief.category)}</dd></div>
          <div><dt>Budget limit</dt><dd>{brief.budget_try === null ? "No limit set" : brief.budget_try.toLocaleString() + " TL"}</dd></div>
          {brief.min_screen_inches !== null && <div><dt>Minimum screen size</dt><dd>{brief.min_screen_inches} in</dd></div>}
          {!!brief.preferences.length && <div><dt>Preferences</dt><dd>{brief.preferences.join(", ")}</dd></div>}
        </dl>
        <details className="shopping-edit" open={requiresCategory || undefined}>
          <summary>Edit search details</summary>
          <BriefEditor key={JSON.stringify(brief)} brief={brief} busy={busy}
            categoryLocked={showResults} onSave={onConfirm} />
        </details>
      </details>
    </section>
  );
}
