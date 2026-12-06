import { accountHref } from "./AccountPage";
import { ModelConnectionPanel } from "./ModelConnectionPanel";
import type { AccountStatus } from "./localAccount";

export function SettingsPage({ status }: { status: AccountStatus }) {
  const fromAdmin = status.account?.admin && new URLSearchParams(window.location.search).get("from") === "admin";
  const back = fromAdmin ? "/admin?view=research" : accountHref(status.account || !status.available ? "/" : "/guest");
  return (
    <main className="workspace settings-page">
      <a href={back}>{fromAdmin ? "Back to research lab" : "Back to research"}</a>
      <header className="page-heading">
        <h1>Model settings</h1>
        {status.account && <p>Signed in as <strong>{status.account.username}</strong></p>}
      </header>
      <ModelConnectionPanel canSaveProfiles={!!status.account} />
      {!status.account && status.available && <p className="muted">
        <a href="/login?next=settings">Sign in</a> to save model presets to your account.
      </p>}
    </main>
  );
}
