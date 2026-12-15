import { Background, Controls, Position, ReactFlow, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useEffect, useState } from "react";

import type { Brief, Candidate } from "./research";

const compactMap = "(max-width: 740px)";

export function DecisionMap({
  research, selected, onSelect,
}: {
  research: {
    confirmed: boolean;
    brief: Pick<Brief, "min_budget_try" | "budget_try" | "min_screen_inches">;
    candidates: (Pick<Candidate, "id" | "name" | "status" | "failed_constraints"> & {
      checks?: { checks: { constraint: Candidate["failed_constraints"][number]; outcome: string }[] } | null;
    })[];
  };
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const [compact, setCompact] = useState(() => window.matchMedia(compactMap).matches);
  useEffect(() => {
    const media = window.matchMedia(compactMap);
    const update = () => setCompact(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  const columns = compact ? 2 : 3;
  const columnGap = compact ? 184 : 235;
  const nodes: Node[] = [{
    id: "brief",
    data: { label: research.confirmed ? "Confirmed brief" : "Draft brief" },
    position: { x: (columns - 1) * columnGap / 2, y: 0 },
    type: "input",
  }];
  const edges: Edge[] = [];
  const floor = research.brief.min_budget_try?.toLocaleString();
  const ceiling = research.brief.budget_try?.toLocaleString();
  const constraints = [];
  if (floor || ceiling) {
    const label = floor && ceiling ? floor + "–" + ceiling + " TL" : floor ? "Price ≥ " + floor + " TL" : "Price ≤ " + ceiling + " TL";
    constraints.push({ id: "budget", label });
  }
  if (research.brief.min_screen_inches !== null) {
    constraints.push({ id: "screen", label: "Screen ≥ " + research.brief.min_screen_inches + " in" });
  }
  if (research.candidates.some((candidate) => candidate.checks?.checks.some((check) => check.constraint === "requirements"))) {
    constraints.push({ id: "requirements", label: "Required specifications" });
  }
  const constraintRows = Math.ceil(constraints.length / columns);
  constraints.forEach(({ id, label }, index) => {
    nodes.push({ id, position: { x: (index % columns) * columnGap, y: 75 + Math.floor(index / columns) * 62 }, data: { label } });
    edges.push({ id: "brief-" + id, source: "brief", target: id });
  });
  research.candidates.forEach((candidate, index) => {
    nodes.push({
      id: candidate.id,
      type: "output",
      targetPosition: Position.Top,
      position: {
        x: (index % columns) * columnGap,
        y: 158 + Math.max(0, constraintRows - 1) * 62 + Math.floor(index / columns) * (compact ? 75 : 92),
      },
      data: { label: <><strong>{candidate.name}</strong><small>{candidate.status}</small></> },
      className: "candidate-node " + candidate.status + (candidate.id === selected ? " chosen" : ""),
    });
    const waiting = candidate.checks?.checks.filter((check) => check.outcome === "pending").map((check) => check.constraint) ?? [];
    const links = candidate.failed_constraints.length ? candidate.failed_constraints : waiting;
    const parents = links.length ? [...new Set(links)] : ["brief"];
    for (const parent of parents) {
      edges.push({
        id: parent + "-" + candidate.id,
        source: parent,
        target: candidate.id,
        className: candidate.id === selected ? "selected-route" : undefined,
      });
    }
  });

  return (
    <div className="map">
      <ReactFlow
        key={columns}
        nodes={nodes}
        edges={edges}
        fitView
        zoomOnScroll={false}
        preventScrolling={false}
        fitViewOptions={{ padding: { top: "64px", bottom: "16px", left: "16px", right: "16px" } }}
        minZoom={0.35}
        maxZoom={1.6}
        nodesDraggable={false}
        nodesConnectable={false}
        deleteKeyCode={null}
        onNodeClick={(_, node) => {
          if (node.type === "output") onSelect(node.id);
        }}
      >
        <Background gap={18} size={1.3} />
        <Controls showInteractive={false} position="top-right" orientation="horizontal" />
      </ReactFlow>
    </div>
  );
}
