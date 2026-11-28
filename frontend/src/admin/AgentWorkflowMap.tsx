import { useMemo } from "react";
import { Background, Controls, ReactFlow, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { AdminWorkflowData, AdminWorkflowNode } from "../api/adminClient";

interface Props {
  workflow: AdminWorkflowData;
  selectedNodeId: string | null;
  onSelectNode: (node: AdminWorkflowNode) => void;
}

export function AgentWorkflowMap({ workflow, selectedNodeId, onSelectNode }: Props) {
  const { nodes, edges } = useMemo(() => {
    const rfNodes: Node[] = workflow.nodes.map((n, index) => {
      const isCoord = n.step === "coordinator";
      const pos = isCoord
        ? { x: 20, y: 140 }
        : { x: 290 + ((index - 1) % 3) * 260, y: 40 + Math.floor((index - 1) / 3) * 165 };
      const timing = n.duration_ms !== null ? ` · ${n.duration_ms}ms` : "";
      const activeTag = workflow.active_node_id === n.id ? " [ACTIVE]" : "";
      const selectedTag = selectedNodeId === n.id ? " *" : "";
      return {
        id: n.id,
        position: pos,
        data: {
          label: `${n.agent_name}${activeTag}${selectedTag}\nstep: ${n.step}\nstatus: ${n.status}${timing}`,
        },
        className: `rf-node rf-wf-${n.status}${workflow.active_node_id === n.id ? " rf-wf-active" : ""}`,
      };
    });

    const rfEdges: Edge[] = workflow.edges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      label: e.label,
      animated: e.status === "running",
    }));
    return { nodes: rfNodes, edges: rfEdges };
  }, [workflow, selectedNodeId]);

  return (
    <div className="map-container">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        fitView
        onNodeClick={(_, node) => {
          const found = workflow.nodes.find((n) => n.id === node.id);
          if (found) onSelectNode(found);
        }}
      >
        <Background />
        <Controls />
      </ReactFlow>
    </div>
  );
}
