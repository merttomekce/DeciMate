import { useMemo, useState } from "react";
import { Background, Controls, ReactFlow, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api, ApiError } from "../api/client";
import type { DecisionMapData, MapNode } from "../api/types";

interface Props {
  sessionId: string;
  mapData: DecisionMapData;
  onUpdated: () => void;
}

const COL_X: Record<MapNode["type"], number> = {
  brief: 20,
  requirement: 280,
  candidate: 580,
  decision: 900,
  evidence: 1220,
};

export function DecisionMap({ sessionId, mapData, onUpdated }: Props) {
  const [selected, setSelected] = useState<MapNode | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const { nodes, edges } = useMemo(() => {
    const colIndex: Record<string, number> = {};
    const rfNodes: Node[] = mapData.nodes.map((n) => {
      const idx = colIndex[n.type] ?? 0;
      colIndex[n.type] = idx + 1;
      const reason = typeof n.data.state_reason === "string" ? n.data.state_reason : typeof n.data.reason === "string" ? n.data.reason : "";
      return {
        id: n.id,
        position: { x: COL_X[n.type] ?? 0, y: idx * 96 + 20 },
        data: {
          label: `${n.label}\n[${n.type}: ${n.state}]${reason ? `\n${reason.slice(0, 64)}` : ""}`,
        },
        className: `rf-node rf-type-${n.type} rf-state-${n.state}`,
      };
    });
    const rfEdges: Edge[] = mapData.edges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      label: e.relation.replace("_", " "),
      animated: e.relation === "reverses",
    }));
    return { nodes: rfNodes, edges: rfEdges };
  }, [mapData]);

  async function reverseEvent(eventId: string) {
    setBusy(true);
    setError(null);
    try {
      await api.reverseDecision(sessionId, eventId, "Reversed from decision map");
      setSelected(null);
      onUpdated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to reverse decision");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card stack gap-sm">
      <div className="row space-between">
        <h2>Decision Map (Backend-Synced, Brief rev {mapData.brief_revision})</h2>
        <span className="muted small">
          {mapData.nodes.length} nodes · {mapData.edges.length} edges — click any node for provenance or undo
        </span>
      </div>

      <div className="map-container">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          fitView
          onNodeClick={(_, node) => {
            const found = mapData.nodes.find((m) => m.id === node.id) ?? null;
            setSelected(found);
          }}
        >
          <Background />
          <Controls />
        </ReactFlow>
      </div>

      {selected && (
        <div className="hint-box stack gap-xs">
          <div className="row space-between">
            <strong>
              {selected.label} ({selected.type}: {selected.state})
            </strong>
            <button type="button" className="btn-xs btn-secondary" onClick={() => setSelected(null)}>
              Close
            </button>
          </div>
          <pre className="small">{JSON.stringify(selected.data, null, 2)}</pre>
          {selected.type === "candidate" && typeof selected.data.reversible_event_id === "string" && (
            <div>
              <button
                type="button"
                className="btn-xs"
                disabled={busy}
                onClick={() => reverseEvent(selected.data.reversible_event_id as string)}
              >
                Undo Latest Decision
              </button>
            </div>
          )}
          {selected.type === "decision" &&
            !selected.data.reversed &&
            selected.data.kind !== "candidate_added" &&
            selected.data.kind !== "recheck" && (
              <div>
                <button
                  type="button"
                  className="btn-xs"
                  disabled={busy}
                  onClick={() => reverseEvent(selected.data.id as string)}
                >
                  Reverse This Decision
                </button>
              </div>
            )}
        </div>
      )}

      {error && <p className="msg-err">{error}</p>}
    </section>
  );
}
