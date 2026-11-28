import { Background, Controls, Position, ReactFlow, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";

import type { Research } from "./research";

export function DecisionMap({
  research, selected, onSelect,
}: {
  research: Research;
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const nodes: Node[] = [{
    id: "brief",
    data: { label: "Confirmed brief" },
    position: { x: 235, y: 0 },
    type: "input",
  }];
  const edges: Edge[] = [];
  if (research.brief.budget_try !== null) {
    nodes.push({
      id: "budget", position: { x: 100, y: 75 },
      data: { label: "Budget ≤ " + research.brief.budget_try.toLocaleString() + " TL" },
    });
    edges.push({ id: "brief-budget", source: "brief", target: "budget" });
  }
  if (research.brief.min_screen_inches !== null) {
    nodes.push({
      id: "screen", position: { x: 370, y: 75 },
      data: { label: "Screen ≥ " + research.brief.min_screen_inches + " in" },
    });
    edges.push({ id: "brief-screen", source: "brief", target: "screen" });
  }
  research.candidates.forEach((candidate, index) => {
    nodes.push({
      id: candidate.id,
      type: "output",
      targetPosition: Position.Top,
      position: { x: (index % 3) * 235, y: 170 + Math.floor(index / 3) * 95 },
      data: { label: <><strong>{candidate.name}</strong><small>{candidate.status}</small></> },
      className: "candidate-node " + candidate.status + (candidate.id === selected ? " chosen" : ""),
    });
    const parents = candidate.failed_constraints.length ? candidate.failed_constraints : ["brief"];
    for (const parent of parents) {
      edges.push({ id: parent + "-" + candidate.id, source: parent, target: candidate.id });
    }
  });

  return (
    <div className="map">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        fitView
        minZoom={0.35}
        maxZoom={1.6}
        nodesDraggable={false}
        nodesConnectable={false}
        deleteKeyCode={null}
        onNodeClick={(_, node) => {
          if (research.candidates.some((candidate) => candidate.id === node.id)) onSelect(node.id);
        }}
      >
        <Background color="#c8d0d6" />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
