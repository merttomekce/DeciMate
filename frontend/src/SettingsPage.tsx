import { demo } from "./demo";
import { ModelConnectionPanel } from "./ModelConnectionPanel";
import { WorkspaceIcon } from "./WorkspaceIcon";
import type { AccountStatus } from "./localAccount";
import type { useModelConnection } from "./useModelConnection";

export function SettingsPage({ status, researchUrl, market, modelConnection, visionConnection }: {
  status: AccountStatus;
  researchUrl: string;
  market: boolean;
  visionConnection: ReturnType<typeof useModelConnection>;
  modelConnection: ReturnType<typeof useModelConnection>;
}) {
  const fromAdmin = status.account?.admin && new URLSearchParams(window.location.search).get("from") === "admin";
  const visionPanel = <ModelConnectionPanel canSaveProfiles={false} connection={visionConnection} primary={modelConnection} />;
  return (
    <section className="settings-page shortlist-page" aria-labelledby="settings-title">
      <header className="shortlist-heading">
        <div>
          <h1 id="settings-title">Model settings</h1>
          {status.account && <p className="muted">Signed in as <strong>{status.account.username}</strong></p>}
        </div>
        <a className="action-link settings-back" href={fromAdmin ? "/admin?view=research" : researchUrl}>
          <WorkspaceIcon name="arrowLeft" />{fromAdmin ? "Back to research lab" : market ? "Back to Second Hand" : "Back to research"}
        </a>
      </header>
      {demo ? <section className="panel"><h2>Demo mode</h2>
        <p>Try a TV or laptop search using the sample catalog. This demo sends search details to DeciMate for processing. History and listings stay in this browser.</p>
        <a href="https://github.com/merttomekce/DeciMate#run-locally">Run locally to connect AI models and use photo analysis</a>
      </section> : <>
      {market && visionPanel}
      <ModelConnectionPanel canSaveProfiles={!!status.account} connection={modelConnection} />
      {!market && visionPanel}
      </>}
      {!status.account && status.available && <p className="muted">
        <a href="/login?next=settings">Sign in</a> to save model presets to your account.
      </p>}
    </section>
  );
}
