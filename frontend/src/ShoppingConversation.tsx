import { Fragment, useEffect, useRef, useState } from "react";

import { AgentActivity } from "./AgentActivity";
import { NeedsEditor } from "./NeedsEditor";
import { SearchSummary } from "./SearchSummary";
import { ProductOption, type ProductActions } from "./ProductOption";
import { WorkspaceIcon } from "./WorkspaceIcon";
import { WorkspaceSelect } from "./WorkspaceSelect";
import type { Activity, Brief, Research } from "./research";

const skipped = { budget: "No maximum", screen: "Any screen size", model: "Skipped", category: "Skipped", revision: "Skipped" };

export function ShoppingConversation({
  research,
  activity,
  status,
  error,
  modelConnected,
  shortlistUrl,
  compareUrl,
  onReply,
  onEdit,
  onContinue,
  onRun,
  onSource,
  ...actions
}: ProductActions & {
  research: Research;
  activity: Activity | null;
  status: string | null;
  error: string;
  modelConnected: boolean;
  shortlistUrl: string;
  compareUrl: string;
  onReply: (message: string | null) => Promise<boolean>;
  onEdit: (brief: Brief, version: number) => Promise<boolean>;
  onContinue: () => void;
  onRun: () => void;
  onSource: (source: string) => void;
}) {
  const [answer, setAnswer] = useState("");
  const [sent, setSent] = useState<{ message: string; turnCount: number } | null>(null);
  const stickToLatest = useRef(true);
  const openingTurnCount = useRef(research.needs_turns.length);
  const [editing, setEditing] = useState(false);
  const transcript = useRef<HTMLDivElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const { busy } = actions;
  const activityTurn = Math.min(activity?.turn ?? research.needs_turns.length, research.needs_turns.length);
  const timeline = activity && <li><AgentActivity key={activity.started} activity={activity} /></li>;
  const pending = Boolean(research.follow_up && !research.needs_exhausted);
  const canSend = !research.needs_exhausted && (modelConnected || pending || research.confirmed);
  const ready = !pending && !research.needs_exhausted && research.brief.category !== "other";
  const canRetrySearch = research.confirmed && (!research.researched || research.refresh_pending);

  const waiting = sent?.turnCount === research.needs_turns.length ? sent : null;

  useEffect(() => {
    const scrollbox = transcript.current;
    if (scrollbox && stickToLatest.current) scrollbox.scrollTop = scrollbox.scrollHeight;
  }, [research.needs_turns.length, research.follow_up, status, waiting, activity?.current, activity?.finished]);

  async function send(message: string | null) {
    if (message === null) {
      await onReply(null);
      return;
    }
    stickToLatest.current = true;
    setSent({ message, turnCount: research.needs_turns.length });
    setAnswer("");
    try {
      if (!await onReply(message)) setAnswer(message);
    } catch (error) {
      setAnswer(message);
      throw error;
    } finally {
      setSent(null);
    }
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
          <a className="action-link conversation-jump" href="#research-needs">View needs and products</a>
        </header>
        <div className="conversation-scroll" ref={transcript} tabIndex={0} aria-label="Conversation messages"
          onScroll={(event) => {
            const { scrollHeight, scrollTop, clientHeight } = event.currentTarget;
            stickToLatest.current = scrollHeight - scrollTop - clientHeight < 40;
          }}>
          <ol className="chat-transcript">
            <li className="chat-message chat-user"><strong>You</strong><p>{research.request}</p></li>
            {activityTurn === 0 && timeline}
            {research.needs_turns.map((turn, index) => (
              <Fragment key={index}>
                <li className="chat-turn">
                  {turn.question && <div className="chat-message chat-assistant"><strong>DeciMate</strong><p>{turn.question}</p></div>}
                  <div className="chat-message chat-user"><strong>You</strong><p>{turn.answer ?? skipped[turn.field]}</p></div>
                  {turn.response && (
                    <div className={index >= openingTurnCount.current ? "chat-message chat-assistant chat-arrival" : "chat-message chat-assistant"}>
                      <strong>DeciMate</strong><p>{turn.response}</p>
                    </div>
                  )}
                </li>
                {activityTurn === index + 1 && timeline}
              </Fragment>
            ))}
            {pending && (
              <li className="chat-message chat-assistant" aria-live="polite">
                <strong>DeciMate</strong><p id="needs-question">{research.follow_up}</p>
              </li>
            )}
            {waiting && (
              <>
                <li className="chat-message chat-user chat-arrival"><strong>You</strong><p>{waiting.message}</p></li>
                {modelConnected && (
                  <li className="chat-message chat-assistant chat-typing" role="status">
                    <strong>DeciMate is replying</strong>
                    <span className="chat-typing-dots" aria-hidden="true"><i /><i /><i /></span>
                  </li>
                )}
              </>
            )}
            {status && !(waiting && modelConnected) && <li className="chat-message chat-assistant" role="status"><strong>DeciMate</strong><p>{status}</p></li>}
          </ol>
          {!editing && !canRetrySearch && error && <p className="error conversation-error" role="alert">{error}</p>}
        </div>
        <form
          className="conversation-composer"
          onSubmit={(event) => {
            event.preventDefault();
            if (canSend && !busy && !sent && answer.trim()) void send(answer.trim());
          }}
        >
          <label htmlFor="needs-reply">{pending && !modelConnected ? "Your reply" : "Message DeciMate"}</label>
          <textarea
            id="needs-reply"
            aria-describedby={pending ? "needs-question" : undefined}
            value={answer}
            rows={2}
            maxLength={2000}
            disabled={!canSend}
            readOnly={busy || !!sent}
            placeholder={modelConnected ? "Ask which product fits best or tell me what to change…"
              : pending ? undefined : "Ask for second-hand options or update your needs…"}
            onChange={(event) => setAnswer(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                if (canSend && !busy && !sent && answer.trim()) void send(answer.trim());
              }
            }}
          />
          <div className="actions">
            <button type="submit" className="primary" disabled={!canSend || busy || !!sent || !answer.trim()}>
              {pending ? "Send reply" : "Send message"} <WorkspaceIcon name="arrowUp" />
            </button>
            {pending && research.needs_field && !["category", "revision"].includes(research.needs_field) && (
              <button type="button" disabled={busy} onClick={() => void send(null)}>
                {research.needs_field === "model" ? "Skip question" : skipped[research.needs_field]}
              </button>
            )}
          </div>
          {research.needs_exhausted && <p className="muted">Start a new conversation to keep chatting. You can still edit the saved needs.</p>}
        </form>
      </section>

      <div className="research-content">
        <section className="panel research-needs" id="research-needs" aria-labelledby="research-needs-title">
          <div className="section-head">
            <h2 id="research-needs-title">Your search</h2>
            <button ref={editButton} type="button" disabled={busy || editing} onClick={() => setEditing(true)}>Edit search</button>
          </div>
          {editing ? (
            <>
              {error && <p role="alert" className="error">{error}</p>}
              <NeedsEditor
                brief={research.brief}
                version={research.brief_version}
                busy={busy}
                categoryLocked={research.researched || research.candidates.length > 0}
                onSave={save}
                onCancel={() => {
                  setEditing(false);
                  requestAnimationFrame(() => editButton.current?.focus());
                }}
              />
            </>
          ) : (
            <>
              <SearchSummary brief={research.brief} />
              {research.budget_conversion && <p className="muted">{research.budget_conversion}</p>}
            </>
          )}
          {!research.confirmed && pending && <p className="muted">Confirm requirements once follow-ups finish to begin automated discovery.</p>}
        </section>

        <ProductResults research={research} shortlistUrl={shortlistUrl} compareUrl={compareUrl} onSource={onSource} {...actions} />

        {!editing && canRetrySearch && error && <p className="error" role="alert">{error}</p>}
        {!busy && (canRetrySearch || (!research.confirmed && ready)) && (
          <div className="actions">
            <button className="primary" onClick={research.confirmed ? onRun : onContinue}>
              {error ? "Retry product discovery" : research.refresh_pending ? "Find updated options" : "Confirm & Find products"}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

const INITIAL_VISIBLE_MATCHES = 10;
const INITIAL_VISIBLE_PENDING = 8;
const LOAD_MORE_STEP = 10;

function ProductResults({
  research,
  onSource,
  shortlistUrl,
  compareUrl,
  ...actions
}: ProductActions & { research: Research; shortlistUrl: string; compareUrl: string; onSource: (source: string) => void }) {
  const [visibleMatches, setVisibleMatches] = useState(INITIAL_VISIBLE_MATCHES);
  const [visiblePending, setVisiblePending] = useState(INITIAL_VISIBLE_PENDING);
  const selected = research.candidates.find((item) => item.id === research.selection);
  const source = research.result_source ?? "all";

  useEffect(() => {
    setVisibleMatches(INITIAL_VISIBLE_MATCHES);
    setVisiblePending(INITIAL_VISIBLE_PENDING);
  }, [research.id, source]);
  const used = research.candidates.filter(item => item.listing_id && !item.withdrawn).length;
  const filtered = research.candidates.filter(item =>
    source === "all" || (source === "used" ? item.listing_id && !item.withdrawn : !item.listing_id));
  const matches = filtered
    .filter((item) => item.status === "active" || item.status === "shortlisted")
    .sort((first, second) => second.preference_matches.length - first.preference_matches.length);
  const unknownBrand: Research["candidates"] = [];
  const awaitingEvidence: Research["candidates"] = [];
  for (const item of filtered) {
    if (item.status !== "pending") continue;
    const missingBrand = item.evaluations?.some(check =>
      check.kind === "hard" && check.requirement === "Brand" && check.outcome === "pending");
    if (missingBrand) unknownBrand.push(item);
    else awaitingEvidence.push(item);
  }
  const excluded = filtered.filter((item) => item.status === "eliminated" && !item.dismissed);
  const hidden = filtered.filter((item) => item.dismissed);
  const savedCount = research.candidates.filter((item) => item.on_shortlist).length;

  const option = (item: Research["candidates"][number]) => (
    <ProductOption key={item.id} item={item} research={research} {...actions} />
  );

  return (
    <section className="shopping-results" aria-labelledby="shopping-results-heading">
      <header className="research-results-header">
        <div>
          <h2 id="shopping-results-heading">Product results</h2>
          {research.discovery_status === "running" && <p className="muted">Searching configured sources…</p>}
        </div>
        <div className="actions">
          <a className="research-shortlist-link" href={shortlistUrl}>
            <WorkspaceIcon name="bookmark" /> Shortlist{savedCount > 0 ? " (" + savedCount + ")" : ""}
          </a>
          <a className="research-shortlist-link" href={compareUrl}>
            <WorkspaceIcon name="compare" /> Feature Comparison
          </a>
        </div>
      </header>

      {!research.confirmed && <p className="empty">Products appear here after your requirements are confirmed.</p>}
      {research.confirmed && !research.researched && research.discovery_status !== "running" && (
        <p className="empty">Your requirements are ready for automated product discovery.</p>
      )}
      {research.refresh_pending && <p className="muted">Saved products have been re-evaluated against your updated requirements.</p>}
      {research.researched && !research.candidates.length && source === "all" && (
        <p className="empty">No products were retrieved for these requirements from configured sources.</p>
      )}
      {selected && <p className="notice">Your choice <strong>{selected.name}</strong></p>}

      {research.confirmed && <div className="offer-filter">
        <WorkspaceSelect aria-label="Product source" value={source} onValueChange={onSource} disabled={actions.busy}>
          <option value="all">All sources</option>
          <option value="used">{used ? "Second Hand (" + used + ")" : "Second Hand"}</option>
          <option value="other">Store offers</option>
        </WorkspaceSelect>
      </div>}
      {!filtered.length && source !== "all" && !actions.busy && <p className="muted">
        {source === "used" ? "No second-hand listings match this category and budget." : "No store offers found."}
      </p>}
      {filtered.length > 0 && (
        <>
          <section className="results-group" aria-label="Matches">
            <h3>Matches <span className="muted">({matches.length})</span></h3>
            {matches.length ? (
              <>
                <div className="shopping-products">{matches.slice(0, visibleMatches).map(option)}</div>
                {matches.length > visibleMatches && (
                  <button
                    type="button"
                    className="results-load-more"
                    onClick={() => setVisibleMatches((n) => n + LOAD_MORE_STEP)}
                  >
                    Show more matches ({matches.length - visibleMatches} remaining)
                  </button>
                )}
              </>
            ) : (
              <p className="muted">No confirmed matches yet.</p>
            )}
          </section>

          {awaitingEvidence.length > 0 && <section className="results-group" aria-label="Needs checking">
            <h3>Needs checking <span className="muted">({awaitingEvidence.length})</span></h3>
            <div className="shopping-products">{awaitingEvidence.slice(0, visiblePending).map(option)}</div>
            {awaitingEvidence.length > visiblePending && (
              <button
                type="button"
                className="results-load-more"
                onClick={() => setVisiblePending((n) => n + LOAD_MORE_STEP)}
              >
                Show more to check ({awaitingEvidence.length - visiblePending} remaining)
              </button>
            )}
          </section>}

          {unknownBrand.length > 0 && (
            <details className="shopping-excluded">
              <summary>Brand not verified ({unknownBrand.length})</summary>
              <div className="shopping-products">{unknownBrand.map(option)}</div>
            </details>
          )}

          {excluded.length > 0 && (
            <details className="shopping-excluded">
              <summary>Excluded ({excluded.length})</summary>
              <div className="shopping-products">{excluded.map(option)}</div>
            </details>
          )}
        </>
      )}

      {hidden.length > 0 && (
        <details className="shopping-excluded">
          <summary>Excluded by you ({hidden.length})</summary>
          <div className="shopping-products">{hidden.map(option)}</div>
        </details>
      )}
    </section>
  );
}
