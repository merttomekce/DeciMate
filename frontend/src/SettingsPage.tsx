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
      {demo && <p className="muted">Keys stay in this tab for 30 minutes or until reload. Cloud requests pass through DeciMate to your provider.
        Local models must allow browser access from {location.origin}. Search details are processed online.</p>}
      {market && visionPanel}
      <ModelConnectionPanel canSaveProfiles={!!status.account} connection={modelConnection} />
      {!market && visionPanel}
      {!status.account && status.available && <p className="muted">
        <a href="/login?next=settings">Sign in</a> to save model presets to your account.
      </p>}
    </section>
  );
}
