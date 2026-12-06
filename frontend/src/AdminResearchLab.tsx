import { WorkspaceSelect } from "./WorkspaceSelect";
import { useState } from "react";

import { draftWithModel, replyWithModel, runWithModel, type ModelSource } from "./agentModel";
import { draftResearch, replyToNeeds, runResearch, saveBrief, type Research } from "./research";
import { useModelConnection } from "./useModelConnection";

export function AdminResearchLab({ test, onChange }: {
  test: Research | null;
  onChange: (test: Research) => void;
}) {
  const { model, modelError, retryModelStatus } = useModelConnection();
  const [engine, setEngine] = useState<Research["mode"]>("demo");
  const [message, setMessage] = useState("");
  const [reply, setReply] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");

  async function execute(label: string, action: () => Promise<void>) {
    setStatus(label);
    setError("");
    try {
      await action();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "The test did not finish.");
    } finally {
      setStatus("");
    }
  }

  async function findProducts(next: Research, sources?: ModelSource[]) {
    setStatus("Running product discovery…");
    const results = next.mode === "model" ? await runWithModel(next.id, sources) :
      await runResearch(next.id, setStatus);
    onChange(results);
  }

  async function continueTest(next: Research) {
    onChange(next);
    if (next.follow_up || next.brief.category === "other") return;
    setStatus("Confirming the interpreted brief…");
    const confirmed = await saveBrief(next.id, next.brief);
    onChange(confirmed);
    await findProducts(confirmed);
  }

  function sendReply(answer: string | null) {
    const current = test;
    if (!current) return;
    void execute("Interpreting the test reply…", async () => {
      const send = current.mode === "model" && answer !== null ? replyWithModel : replyToNeeds;
      const next = await send(current.id, { turn_count: current.needs_turns.length, answer });
      setReply("");
      await continueTest(next);
    });
  }

  return (
    <section className="panel admin-section admin-lab" aria-labelledby="admin-lab">
      <h2 id="admin-lab">Test a buying request</h2>
      <p className="muted">Run Needs Analysis and inspect the extracted fields, decision map and product evidence below.</p>
      <p><a className="action-link" href="/settings?from=admin">Model settings</a></p>
      {modelError && <div className="error model-status-error">
        <p role="alert">{modelError}</p>
        <button type="button" onClick={retryModelStatus}>Check again</button>
      </div>}
      <form className="admin-lab-input" onSubmit={(event) => {
        event.preventDefault();
        if (!message.trim()) return;
        void execute("Interpreting the test request…", async () => {
          const next = engine === "model" ? await draftWithModel(message, true) : await draftResearch(message, true);
          setReply("");
          await continueTest(next);
        });
      }}>
        <label className="admin-lab-engine">Engine
          <WorkspaceSelect value={engine} disabled={Boolean(status)} onValueChange={(value) => setEngine(value as Research["mode"])}>
            <option value="demo">Demo rules and sample catalog</option>
            <option value="model" disabled={!model?.connected}>Connected model</option>
          </WorkspaceSelect>
        </label>
        <label>Test request
          <textarea rows={2} maxLength={2000} required disabled={Boolean(status)} value={message}
            onChange={(event) => setMessage(event.target.value)}
            placeholder="Minimum 20k TL budget for a TV, at least 50 inches." />
        </label>
        <div className="actions"><button className="primary" disabled={Boolean(status) || !message.trim() || (engine === "model" && !model?.connected)}>
          Run test
        </button></div>
      </form>

      {test?.follow_up && !test.needs_exhausted && <form className="admin-lab-input admin-lab-reply" onSubmit={(event) => {
        event.preventDefault();
        if (reply.trim()) sendReply(reply.trim());
      }}>
        <p><strong>Agent follow-up</strong></p>
        <p id="lab-question">{test.follow_up}</p>
        <label>Test reply
          <textarea rows={2} maxLength={2000} aria-describedby="lab-question" value={reply}
            disabled={Boolean(status)} onChange={(event) => setReply(event.target.value)} />
        </label>
        <div className="actions">
          <button disabled={Boolean(status) || !reply.trim()} className="primary">Send test reply</button>
          {test.needs_field !== "category" && <button type="button" disabled={Boolean(status)} onClick={() => sendReply(null)}>
            {test.needs_field === "budget" ? "No maximum" : test.needs_field === "screen" ? "Any screen size" : "Skip"}
          </button>}
        </div>
      </form>}

      {status && <p role="status">{status}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {test?.needs_exhausted && <p className="empty">Start a fresh test to try a different request.</p>}
      {test && !test.confirmed && !test.follow_up && test.brief.category !== "other" && !status &&
        <button type="button" onClick={() => void execute("Continuing test…", () => continueTest(test))}>Continue test</button>}
      {test?.confirmed && !test.researched && <>
        <button type="button" disabled={Boolean(status)}
          onClick={() => void execute("Retrying product discovery…", () => findProducts(test))}>Retry product discovery</button>
        {test.mode === "model" && <details className="admin-lab-reply">
          <summary>Test model extraction from a supplied source</summary>
          <form className="admin-lab-input" onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            const source = { url: String(data.get("url")), text: String(data.get("excerpt")), checked: false };
            void execute("Extracting source evidence…", () => findProducts(test, [source]));
          }}>
            <label>Source URL<input name="url" type="url" required placeholder="https://…" /></label>
            <label>Product description excerpt<textarea name="excerpt" rows={3} maxLength={6000} required /></label>
            <div><button disabled={Boolean(status)}>Extract product</button></div>
          </form>
        </details>}
      </>}
    </section>
  );
}
