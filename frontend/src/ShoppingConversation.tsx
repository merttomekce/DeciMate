import { useEffect, useRef, useState } from "react";

import { NeedsEditor } from "./NeedsEditor";
import { NeedsSummary } from "./NeedsSummary";
import { ProductOption, type ProductActions } from "./ProductOption";
import { WorkspaceIcon } from "./WorkspaceIcon";
import type { Brief, Research } from "./research";

const skipped = { budget: "No maximum", screen: "Any screen size", model: "Skipped", category: "Skipped", revision: "Skipped" };

export function ShoppingConversation({ research, status, error, shortlistUrl, onReply, onEdit, onContinue, onRun, ...actions }: ProductActions & {
  research: Research;
  status: string | null;
  error: string;
  shortlistUrl: string;
  onReply: (message: string | null) => Promise<boolean>;
  onEdit: (brief: Brief, version: number) => Promise<boolean>;
  onContinue: () => void;
  onRun: () => void;
}) {
  const [answer, setAnswer] = useState("");
  const [editing, setEditing] = useState(false);
  const transcript = useRef<HTMLDivElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const { busy } = actions;
  const pending = Boolean(research.follow_up && !research.needs_exhausted);
  const canSend = !research.needs_exhausted && (pending || research.confirmed);
  const ready = !pending && !research.needs_exhausted && research.brief.category !== "other";
  const canRetrySearch = research.confirmed && (!research.researched || research.refresh_pending);

  useEffect(() => {
    const scrollbox = transcript.current;
    if (scrollbox) scrollbox.scrollTop = scrollbox.scrollHeight;
  }, [research.needs_turns.length, research.follow_up, status]);

  async function send(message: string | null) {
    if (await onReply(message)) setAnswer("");
  }

  async function save(brief: Brief, version: number) {
    const saved = await onEdit(brief, version);
    if (saved) {
      setEditing(false);
      requestAnimationFrame(() => editButton.current?.focus());
    }
    return saved;
  }

  return (
    <div className="shopping-workspace">
      <section className="conversation-pane panel" aria-labelledby="conversation-heading">
        <header className="conversation-header">
          <h2 id="conversation-heading">Conversation</h2>
          <a className="conversation-jump" href="#research-needs">View needs and products</a>
        </header>
        <div className="conversation-scroll" ref={transcript} tabIndex={0} aria-label="Conversation messages">
          <ol className="chat-transcript">
            <li className="chat-message chat-user"><strong>You</strong><p>{research.request}</p></li>
            {research.needs_turns.map((turn, index) => (
              <li className="chat-turn" key={index}>
                {turn.question && <div className="chat-message chat-assistant"><strong>DeciMate</strong><p>{turn.question}</p></div>}
                <div className="chat-message chat-user"><strong>You</strong><p>{turn.answer ?? skipped[turn.field]}</p></div>
                {turn.response && <div className="chat-message chat-assistant"><strong>DeciMate</strong><p>{turn.response}</p></div>}
              </li>
            ))}
            {pending && <li className="chat-message chat-assistant" aria-live="polite">
              <strong>DeciMate</strong><p id="needs-question">{research.follow_up}</p>
            </li>}
            {status && <li className="chat-message chat-assistant" role="status"><strong>DeciMate</strong><p>{status}</p></li>}
          </ol>
          {!editing && !canRetrySearch && error && <p className="error conversation-error" role="alert">{error}</p>}
        </div>
        <form className="conversation-composer" onSubmit={(event) => {
          event.preventDefault();
          if (canSend && !busy && answer.trim()) void send(answer.trim());
        }}>
          <label htmlFor="needs-reply">{pending ? "Your reply" : "Message DeciMate"}</label>
          <textarea id="needs-reply" aria-describedby={pending ? "needs-question" : undefined}
            value={answer} rows={2} maxLength={2000} disabled={!canSend || busy}
            placeholder={pending ? undefined : "Tell me if your needs have changed…"}
            onChange={(event) => setAnswer(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                if (canSend && !busy && answer.trim()) void send(answer.trim());
              }
            }} />
          <div className="actions">
            <button type="submit" className="primary" disabled={!canSend || busy || !answer.trim()}>
              {pending ? "Send reply" : "Send message"} <WorkspaceIcon name="arrowUp" />
            </button>
            {pending && research.needs_field && !["category", "revision"].includes(research.needs_field) &&
              <button type="button" disabled={busy} onClick={() => void send(null)}>
                {research.needs_field === "model" ? "Skip question" : skipped[research.needs_field]}
              </button>}
          </div>
          {research.needs_exhausted && <p className="muted">Start a new conversation to keep chatting. You can still edit the saved needs.</p>}
        </form>
      </section>

      <div className="research-content">
        <section className="panel research-needs" id="research-needs" aria-labelledby="research-needs-title">
          <div className="section-head">
            <h2 id="research-needs-title">Your needs</h2>
            <button ref={editButton} type="button" disabled={busy || editing} onClick={() => setEditing(true)}>Edit needs</button>
          </div>
          {editing ? <>
            {error && <p role="alert" className="error">{error}</p>}
            <NeedsEditor brief={research.brief} version={research.brief_version} busy={busy}
              categoryLocked={research.researched || research.candidates.length > 0} onSave={save}
              onCancel={() => {
                setEditing(false);
                requestAnimationFrame(() => editButton.current?.focus());
              }} />
          </> : <NeedsSummary brief={research.brief} />}
          {!research.confirmed && pending && <p className="muted">I’ll use these details once we finish the follow-up.</p>}
        </section>
        <ProductResults research={research} shortlistUrl={shortlistUrl} {...actions} />
        {!editing && canRetrySearch && error && <p className="error" role="alert">{error}</p>}
        {!busy && (canRetrySearch || (!research.confirmed && ready)) && <div className="actions">
          <button className="primary" onClick={research.confirmed ? onRun : onContinue}>
            {error ? "Retry product search" : research.refresh_pending ? "Find updated options" : "Find products"}
          </button>
        </div>}
      </div>
    </div>
  );
}

function ProductResults({ research, shortlistUrl, ...actions }: ProductActions & { research: Research; shortlistUrl: string }) {
  const selected = research.candidates.find((item) => item.id === research.selection);
  const matches = research.candidates.filter((item) => item.status === "active" || item.status === "shortlisted")
    .sort((first, second) => second.preference_matches.length - first.preference_matches.length);
  const awaitingEvidence = research.candidates.filter((item) => item.status === "pending");
  const excluded = research.candidates.filter((item) => item.status === "eliminated" && !item.dismissed);
  const hidden = research.candidates.filter((item) => item.dismissed);
  const savedCount = research.candidates.filter((item) => item.on_shortlist).length;
  const groups = [
    { title: "Matches your request", items: matches, empty: "No products have met every requirement yet." },
    { title: "Needs verification", items: awaitingEvidence, empty: "No products are waiting for evidence." },
    { title: "Outside your request", items: excluded, empty: "No products were ruled out by your requirements." },
  ];
  const option = (item: Research["candidates"][number]) => (
    <ProductOption key={item.id} item={item} research={research} {...actions} />
  );

  return <section className="shopping-results" aria-labelledby="shopping-results-heading">
    <header className="research-results-header">
      <div><h2 id="shopping-results-heading">Recommended products</h2>
        {research.mode === "demo" && <p className="muted">Sample catalog</p>}
      </div>
      <a className="research-shortlist-link" href={shortlistUrl}>
        <WorkspaceIcon name="bookmark" /> Shortlist{savedCount > 0 ? " (" + savedCount + ")" : ""}
      </a>
    </header>
    {!research.confirmed && <p className="empty">Products appear here after your needs are clear.</p>}
    {research.confirmed && !research.researched && <p className="empty">Your requirements are ready for the search.</p>}
    {research.refresh_pending && <p className="muted">Saved products have been checked against your updated needs.</p>}
    {research.researched && !research.candidates.length && <p className="empty">No products were found for these requirements.</p>}
    {selected && <p className="notice">Your choice <strong>{selected.name}</strong></p>}
    {research.candidates.length > 0 && groups.map(({ title, items, empty }, index) => (
      index === 0 ? <section key={title} className="results-group" aria-label={title}>
        <h3>{title} <span className="muted">({items.length})</span></h3>
        {items.length ? <div className="shopping-products">{items.map(option)}</div> : <p className="muted">{empty}</p>}
      </section> : <details key={title} className="shopping-excluded" open={index === 1 || undefined}>
        <summary>{title} ({items.length})</summary>
        {items.length ? <div className="shopping-products">{items.map(option)}</div> : <p className="muted">{empty}</p>}
      </details>
    ))}
    {hidden.length > 0 && <details className="shopping-excluded">
      <summary>Hidden by you ({hidden.length})</summary>
      <div className="shopping-products">{hidden.map(option)}</div>
    </details>}
  </section>;
}
