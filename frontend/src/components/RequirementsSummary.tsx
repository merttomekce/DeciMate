import { useState } from "react";
import { api, ApiError } from "../api/client";
import type { Brief, Operator, Requirement, RequirementKind } from "../api/types";

interface Props {
  sessionId: string;
  brief: Brief;
  onUpdated: (confirmedNow?: boolean) => void;
}

export function RequirementsSummary({ sessionId, brief, onUpdated }: Props) {
  const [category, setCategory] = useState(brief.category ?? "");
  const [usageText, setUsageText] = useState(brief.usage.join(", "));
  const [newAttr, setNewAttr] = useState("screen_size_in");
  const [newLabel, setNewLabel] = useState("Screen size (in)");
  const [newKind, setNewKind] = useState<RequirementKind>("hard");
  const [newOp, setNewOp] = useState<Operator>("gte");
  const [newVal, setNewVal] = useState("55");
  const [newUnit, setNewUnit] = useState("in");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function saveMeta(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.patchBrief(sessionId, {
        category: category.trim() || undefined,
        usage: usageText
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      });
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update brief details");
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      await api.confirmBrief(sessionId);
      onUpdated(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to confirm requirements");
    } finally {
      setBusy(false);
    }
  }

  async function editValue(r: Requirement) {
    const raw = window.prompt(`Update value for ${r.label}:`, String(r.value ?? ""));
    if (raw === null) return;
    setBusy(true);
    setError(null);
    try {
      const val = raw !== "" && !Number.isNaN(Number(raw)) ? Number(raw) : raw;
      await api.patchRequirement(sessionId, r.id, { value: val });
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update requirement");
    } finally {
      setBusy(false);
    }
  }

  async function toggleKind(r: Requirement) {
    setBusy(true);
    setError(null);
    try {
      await api.patchRequirement(sessionId, r.id, { kind: r.kind === "hard" ? "preference" : "hard" });
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to switch requirement type");
    } finally {
      setBusy(false);
    }
  }

  async function removeReq(r: Requirement) {
    setBusy(true);
    setError(null);
    try {
      await api.deleteRequirement(sessionId, r.id);
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to remove requirement");
    } finally {
      setBusy(false);
    }
  }

  async function addReq(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      let parsed: unknown = newVal;
      if (newOp === "is_true") parsed = true;
      else if (newVal !== "" && !Number.isNaN(Number(newVal))) parsed = Number(newVal);
      await api.addRequirement(sessionId, {
        attribute: newAttr.trim(),
        label: newLabel.trim() || newAttr.trim(),
        kind: newKind,
        operator: newOp,
        value: parsed,
        unit: newUnit.trim() || undefined,
      });
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add requirement");
    } finally {
      setBusy(false);
    }
  }

  const renderRows = (items: Requirement[], emptyMsg: string) =>
    items.length === 0 ? (
      <p className="muted small">{emptyMsg}</p>
    ) : (
      <table className="table compact-table">
        <tbody>
          {items.map((r) => (
            <tr key={r.id}>
              <td>
                <strong>{r.description}</strong>
                {r.rationale ? <div className="muted small">{r.rationale}</div> : null}
              </td>
              <td className="row gap-xs justify-end">
                <button type="button" className="btn-xs btn-secondary" onClick={() => editValue(r)} disabled={busy}>
                  Edit
                </button>
                <button type="button" className="btn-xs btn-secondary" onClick={() => toggleKind(r)} disabled={busy}>
                  {r.kind === "hard" ? "To Pref" : "To Hard"}
                </button>
                <button type="button" className="btn-xs btn-danger" onClick={() => removeReq(r)} disabled={busy}>
                  ×
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    );

  return (
    <section className="card workspace-requirements" aria-label="Current requirements summary">
      <div className="row space-between wrap gap-sm">
        <div>
          <h2>Current Requirements Summary</h2>
          <div className="muted small">
            Category: <strong>{brief.category ?? "unspecified"}</strong>
            {brief.usage.length > 0 ? ` · Usage: ${brief.usage.join(", ")}` : ""}
            {` · Revision ${brief.revision}`}
          </div>
        </div>
        <div className="row gap-sm">
          <span className={`badge ${brief.confirmed ? "badge-ok" : "badge-warn"}`}>
            {brief.confirmed ? "Confirmed" : "Draft"}
          </span>
          {!brief.confirmed && (
            <button type="button" onClick={confirm} disabled={busy}>
              Confirm Requirements
            </button>
          )}
        </div>
      </div>

      <div className="req-columns">
        <div>
          <h3>Hard Constraints (Must Satisfy)</h3>
          {renderRows(brief.hard_constraints, "No mandatory constraints yet.")}
        </div>
        <div>
          <h3>Preferences (Desirable Trade-offs)</h3>
          {renderRows(brief.preferences, "No soft preferences yet.")}
        </div>
      </div>

      <div className="row gap-md wrap">
        <details>
          <summary className="small">Edit Category &amp; Usage</summary>
          <form onSubmit={saveMeta} className="row gap-sm mt-xs wrap">
            <input value={category} onChange={(e) => setCategory(e.target.value)} placeholder="Category (e.g. tv)" />
            <input value={usageText} onChange={(e) => setUsageText(e.target.value)} placeholder="Usage (e.g. gaming, movies)" />
            <button type="submit" className="btn-xs btn-secondary" disabled={busy}>
              Save
            </button>
          </form>
        </details>

        <details>
          <summary className="small">+ Add Requirement</summary>
          <form onSubmit={addReq} className="row gap-xs mt-xs wrap">
            <input value={newAttr} onChange={(e) => setNewAttr(e.target.value)} placeholder="attribute" required />
            <input value={newLabel} onChange={(e) => setNewLabel(e.target.value)} placeholder="label" />
            <select value={newKind} onChange={(e) => setNewKind(e.target.value as RequirementKind)}>
              <option value="hard">Hard</option>
              <option value="preference">Preference</option>
            </select>
            <select value={newOp} onChange={(e) => setNewOp(e.target.value as Operator)}>
              <option value="lte">&lt;=</option>
              <option value="gte">&gt;=</option>
              <option value="eq">=</option>
              <option value="neq">!=</option>
              <option value="includes">includes</option>
              <option value="is_true">is true</option>
            </select>
            <input value={newVal} onChange={(e) => setNewVal(e.target.value)} placeholder="value" />
            <input value={newUnit} onChange={(e) => setNewUnit(e.target.value)} placeholder="unit" />
            <button type="submit" className="btn-xs" disabled={busy}>
              Add
            </button>
          </form>
        </details>
      </div>

      {error && <p className="msg-err">{error}</p>}
    </section>
  );
}
