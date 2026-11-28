import { useState } from "react";
import { api, ApiError } from "../api/client";
import type { Brief, ChatMessage, QuestionHint } from "../api/types";

interface Props {
  sessionId: string;
  messages: ChatMessage[];
  questions: QuestionHint[];
  readyToConfirm: boolean;
  briefConfirmed: boolean;
  onReply: (brief: Brief, questions: QuestionHint[], ready: boolean) => void;
}

export function ChatPanel({
  sessionId,
  messages,
  questions,
  readyToConfirm,
  briefConfirmed,
  onReply,
}: Props) {
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.sendMessage(sessionId, text);
      setInput("");
      onReply(res.brief, res.questions, res.ready_to_confirm);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not send message.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card workspace-chat" aria-label="Conversation">
      <div className="row space-between">
        <h2>Conversation</h2>
        {!briefConfirmed && readyToConfirm && (
          <span className="badge badge-ok">Ready to confirm requirements</span>
        )}
      </div>

      <div className="chat-log">
        {messages.length === 0 ? (
          <p className="muted">
            Describe what you want to buy in natural language (for example: &ldquo;I need a TV for PS5 and movies. My
            maximum budget is 30,000 TL.&rdquo;).
          </p>
        ) : (
          messages.map((m) => (
            <div key={m.id} className={`chat-msg chat-${m.role}`}>
              <div className="chat-role">{m.role === "user" ? "You" : "DeciMate"}</div>
              <div className="chat-text">{m.content}</div>
            </div>
          ))
        )}
      </div>

      {!briefConfirmed && questions.length > 0 && (
        <div className="hint-box small">
          <strong>Clarifying questions:</strong>
          <ul>
            {questions.map((q) => (
              <li key={q.key}>{q.question}</li>
            ))}
          </ul>
        </div>
      )}

      <form onSubmit={handleSend} className="row gap-sm">
        <input
          className="grow"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={
            briefConfirmed
              ? "Update a requirement, ask about products, or provide feedback..."
              : "Describe what you need or answer the follow-up question..."
          }
          disabled={busy}
        />
        <button type="submit" disabled={busy || !input.trim()}>
          {busy ? "Sending…" : "Send"}
        </button>
      </form>
      {error && <p className="msg-err">{error}</p>}
    </section>
  );
}
