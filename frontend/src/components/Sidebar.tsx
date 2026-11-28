import type { LLMStatus, SessionSummary } from "../api/types";

interface Props {
  sessions: SessionSummary[];
  activeId: string | null;
  llmStatus: LLMStatus | null;
  onNewSession: () => void;
  onSelectSession: (id: string) => void;
  onOpenLlmSettings: () => void;
}

export function Sidebar({
  sessions,
  activeId,
  llmStatus,
  onNewSession,
  onSelectSession,
  onOpenLlmSettings,
}: Props) {
  return (
    <aside className="sidebar" aria-label="Research navigation">
      <div className="sidebar-header">
        <div className="brand">DeciMate</div>
        <button type="button" className="new-research-btn" onClick={onNewSession}>
          + New Product Research
        </button>
      </div>

      <div className="sidebar-section-label">Research History</div>
      <nav className="session-list" aria-label="Research history">
        {sessions.length === 0 ? (
          <p className="muted small">No saved research sessions yet.</p>
        ) : (
          sessions.map((s) => (
            <button
              key={s.id}
              type="button"
              className={`session-item ${s.id === activeId ? "session-item-active" : ""}`}
              onClick={() => onSelectSession(s.id)}
            >
              <span className="session-item-title">{s.title}</span>
              <span className="session-item-meta">
                {s.category ?? "draft"} · {s.candidate_count} candidates
                {s.brief_confirmed ? " · active" : ""}
              </span>
            </button>
          ))
        )}
      </nav>

      <div className="sidebar-footer">
        <button type="button" className="btn-secondary full-width" onClick={onOpenLlmSettings}>
          Model: {llmStatus?.connected ? llmStatus.model : "Rules fallback (Configure)"}
        </button>
      </div>
    </aside>
  );
}
