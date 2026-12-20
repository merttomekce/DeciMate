import { useEffect, useState } from "react";
import type { Activity } from "./research";
import { WorkspaceIcon } from "./WorkspaceIcon";
import "./agentActivity.css";

const labels: Record<string, string> = {
  ResearchPlanner: "Search plan",
  AttributeClassifier: "Extra product details",
  DecisionEngine: "Product matching",
  specifications: "Specification review",
  experiences: "Customer reviews",
  prices: "Price review",
};

const stepStatus: Record<string, string> = {
  no_products: "No products",
  completed: "Done", failed: "Failed", blocked: "Blocked", unavailable: "Unavailable", skipped: "Skipped",
};

function elapsed(milliseconds: number) {
  const seconds = Math.max(0, Math.round(milliseconds / 1000));
  if (seconds < 1) return "<1s";
  if (seconds < 60) return seconds + "s";
  return Math.floor(seconds / 60) + "m " + seconds % 60 + "s";
}

export function AgentActivity({ activity }: { activity: Activity }) {
  const { steps, current, started, finished, failed, count } = activity;
  const running = finished === undefined;
  const [expanded, setExpanded] = useState(running);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!running) {
      setExpanded(false);
      return;
    }
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [running]);

  const issues = steps.filter(step => ["failed", "unavailable"].includes(step.status)).length;
  const title = running ? "Searching" : failed ? "Search interrupted" :
    count === undefined ? "Last search" : `${count} product${count === 1 ? "" : "s"} reviewed`;
  return (
    <section className="agent-activity" aria-label="Agent activity">
      <button type="button" aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>
        <WorkspaceIcon name="chevron" />
        <span>{title}</span>
        {!!issues && <span className="activity-warning">{issues} issue{issues === 1 ? "" : "s"}</span>}
        {started > 0 && <time>{elapsed((finished ?? now) - started)}</time>}
      </button>
      <span className="visually-hidden" role="status">{running ? current : title}</span>
      {expanded && <ol>
        {steps.map(({name, status}, index) => (
          <li key={index + name} data-state={status}>
            <span>{labels[name] ?? name.replace(/^Adapter:/, "")}</span>
            <small>{stepStatus[status] ?? status}</small>
            {name === "AttributeClassifier" && status === "failed" && (
              <span className="activity-note">
                The model couldn’t interpret some fields. Specs already identified are still available.
              </span>
            )}
          </li>
        ))}
        {running && <li data-state="running"><span>{current}</span></li>}
        {failed && <li data-state="failed"><span>Search could not finish.</span></li>}
      </ol>}
    </section>
  );
}
