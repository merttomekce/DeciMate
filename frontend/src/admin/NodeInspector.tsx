import type { AdminWorkflowNode } from "../api/adminClient";

interface Props {
  node: AdminWorkflowNode | null;
}

export function NodeInspector({ node }: Props) {
  if (!node) {
    return (
      <section className="card">
        <h3>Agent Execution Inspector</h3>
        <p className="muted small">Select any agent node in the workflow map to inspect its inputs, outputs, sources, validation results, and errors.</p>
      </section>
    );
  }

  return (
    <section className="card stack gap-sm">
      <div className="row space-between wrap">
        <h3>
          {node.agent_name} (<code>{node.step}</code>)
        </h3>
        <span className={`badge wf-badge-${node.status}`}>{node.status.toUpperCase()}</span>
      </div>

      <div className="muted small">
        Execution ID: <code>{node.execution_id ?? "not started"}</code> · Sequence: {node.seq}
        {node.duration_ms !== null ? ` · Duration: ${node.duration_ms} ms` : ""}
        {node.started_at ? ` · Started: ${new Date(node.started_at).toLocaleString()}` : ""}
        {node.finished_at ? ` · Finished: ${new Date(node.finished_at).toLocaleString()}` : ""}
      </div>

      {node.error && (
        <div className="msg-err">
          <strong>Error:</strong> {node.error}
        </div>
      )}

      <div className="inspector-grid">
        <div>
          <strong>Input Data</strong>
          <pre className="json-block">{JSON.stringify(node.input_data, null, 2)}</pre>
        </div>
        <div>
          <strong>Output Data</strong>
          <pre className="json-block">{JSON.stringify(node.output_data, null, 2)}</pre>
        </div>
        <div>
          <strong>Intermediate Results</strong>
          <pre className="json-block">{JSON.stringify(node.intermediate_results, null, 2)}</pre>
        </div>
        <div>
          <strong>Validation &amp; Warnings</strong>
          <pre className="json-block">{JSON.stringify(node.validation, null, 2)}</pre>
        </div>
      </div>

      <div>
        <strong>Sources &amp; Retrieved Evidence ({node.sources.length})</strong>
        <pre className="json-block">{JSON.stringify(node.sources, null, 2)}</pre>
      </div>
    </section>
  );
}
