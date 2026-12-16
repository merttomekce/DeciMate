import { ModelConnectionPanel } from "./ModelConnectionPanel";
import { WorkspaceIcon } from "./WorkspaceIcon";
import type { AccountStatus } from "./localAccount";
import type { useModelConnection } from "./useModelConnection";

export function SettingsPage({ status, researchUrl, market, modelConnection }: {
  status: AccountStatus;
  researchUrl: string;
  market: boolean;
  modelConnection: ReturnType<typeof useModelConnection>;
}) {
  const fromAdmin = status.account?.admin && new URLSearchParams(window.location.search).get("from") === "admin";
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
      <ModelConnectionPanel canSaveProfiles={!!status.account} connection={modelConnection} />
      {!status.account && status.available && <p className="muted">
        <a href="/login?next=settings">Sign in</a> to save model presets to your account.
      </p>}
    </section>
  );
}
