import { useEffect, useId, useRef, useState } from "react";

import { WorkspaceIcon } from "./WorkspaceIcon";

import { authenticate, setupAdmin, signOut, type AccountStatus } from "./localAccount";

export function accountHref(path: "/" | "/login" | "/register" | "/guest" | "/settings") {
  const url = new URL(window.location.href);
  url.pathname = path;
  return url.pathname + url.search + url.hash;
}

export function AccountPage({ creating, onAuthenticated }: {
  creating: boolean;
  onAuthenticated: (status: AccountStatus) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const title = creating ? "Create account" : "Sign in";

  return (
    <main className="auth-page">
      <div className="auth-layout">
        <header className="product-header">
          <div className="wordmark"><span className="brand-mark"><WorkspaceIcon name="brand" /></span>DeciMate</div>
          <a className="market-entry" href="/secondhand"><WorkspaceIcon name="tag" />Second Hand</a>
        </header>
        <section className="panel auth-panel" aria-labelledby="auth-title">
          <h1 id="auth-title">{title}</h1>
          <p className="muted">Access your saved research and model settings.</p>
          <form aria-labelledby="auth-title" aria-busy={busy} onSubmit={async (event) => {
            event.preventDefault();
            const form = event.currentTarget;
            const data = new FormData(form);
            const username = String(data.get("username") ?? "").trim();
            const password = String(data.get("password") ?? "");
            if (creating && password !== data.get("confirmation")) {
              setError("Passwords do not match.");
              return;
            }
            setError("");
            setBusy(true);
            try {
              const status = await authenticate(creating ? "register" : "login", username, password);
              form.reset();
              onAuthenticated(status);
            } catch (problem) {
              setError(problem instanceof Error ? problem.message : "The account request failed.");
            } finally {
              setBusy(false);
            }
          }}>
            <fieldset disabled={busy}>
              <label>Username
                <input name="username" autoComplete="username" autoCapitalize="none" spellCheck={false}
                  minLength={3} maxLength={32} pattern={"[A-Za-z0-9_.\\-]+"}
                  title="Use 3 to 32 letters, digits, periods, underscores or hyphens." required />
              </label>
              <label>Password
                <input name="password" type="password" minLength={8} maxLength={128}
                  autoComplete={creating ? "new-password" : "current-password"}
                  aria-describedby={creating ? "local-password-hint" : undefined} required />
                {creating && <small id="local-password-hint" className="muted">At least 8 characters.</small>}
              </label>
              {creating && <label>Confirm password
                <input name="confirmation" type="password" autoComplete="new-password" maxLength={128} required />
              </label>}
              {error && <p className="error" role="alert">{error}</p>}
              <button className="primary" type="submit">
                {busy ? (creating ? "Creating account…" : "Signing in…") : title}
              </button>
            </fieldset>
          </form>
          <p className="auth-switch">
            {creating ? "Already have an account? " : "New to DeciMate? "}
            <a href={accountHref(creating ? "/login" : "/register")}>{creating ? "Sign in" : "Create an account"}</a>
          </p>
        </section>
        <div className="auth-guest">
          <a className="action-link" href={accountHref("/guest")}>Continue as guest</a>
          <small>Guest research is shared on this device.</small>
        </div>
      </div>
    </main>
  );
}

export function WorkspaceAccount({ status, disabled, onSignOut }: {
  status: AccountStatus;
  disabled: boolean;
  onSignOut: (status: AccountStatus) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const [open, setOpen] = useState(false);
  const menuId = useId();
  const anchor = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    function dismiss(event: Event) {
      if (!anchor.current?.contains(event.target as Node)) setOpen(false);
    }
    function escape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        trigger.current?.focus();
      }
    }
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  if (!status.available) return null;
  if (!status.account) return (
    <div className="rail-account">
      <a className="rail-profile" href={accountHref("/login")} title="Sign in">
        <WorkspaceIcon name="profile" /> <span>Sign in</span>
      </a>
    </div>
  );

  async function logout() {
    setError("");
    setBusy(true);
    try {
      onSignOut(await signOut());
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Could not sign out.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div ref={anchor} className="rail-account">
      <button ref={trigger} type="button" className="rail-profile" aria-label="Account" title={status.account.username}
        aria-expanded={open} aria-controls={menuId} onClick={() => setOpen(value => !value)}>
        <span className="profile-initial" aria-hidden="true">{Array.from(status.account.username)[0].toUpperCase()}</span>
      </button>
      <div id={menuId} className="account-menu" inert={!open}>
        <strong>{status.account.username}</strong>
        {status.account.admin && <a className="action-link" href="/admin">Admin workspace</a>}
        <button type="button" disabled={busy || disabled} onClick={() => void logout()}>
          {busy ? "Signing out…" : "Sign out"}
        </button>
        {error && <p className="error" role="alert">{error}</p>}
      </div>
    </div>
  );
}

export function AdminSetupPage({ onActivated }: { onActivated: (status: AccountStatus) => void }) {
  const [setup] = useState(() => {
    const match = /^#([a-z0-9_.-]{3,32}):([A-Za-z0-9_-]{43})$/.exec(window.location.hash);
    return match ? { username: match[1], code: match[2] } : null;
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <main className="auth-page">
      <div className="auth-layout">
        <div className="wordmark"><span className="brand-mark" aria-hidden="true" />DeciMate</div>
        <section className="panel auth-panel" aria-labelledby="setup-title">
          <h1 id="setup-title">Set up administrator</h1>
          {setup ? <>
            <p className="muted">Choose a password for <strong>{setup.username}</strong>. Keep it for future sign-ins on this device.</p>
            <form onSubmit={async (event) => {
              event.preventDefault();
              const data = new FormData(event.currentTarget);
              const password = String(data.get("password") ?? "");
              if (password !== data.get("confirmation")) {
                setError("Passwords do not match.");
                return;
              }
              setBusy(true);
              setError("");
              try {
                onActivated(await setupAdmin(setup.username, setup.code, password));
              } catch (problem) {
                setError(problem instanceof Error ? problem.message : "Could not set up the administrator.");
              } finally {
                setBusy(false);
              }
            }}>
              <fieldset disabled={busy}>
                <input type="hidden" name="username" value={setup.username} autoComplete="username" />
                <label>Password<input name="password" type="password" autoComplete="new-password" minLength={8} maxLength={128} required /></label>
                <label>Confirm password<input name="confirmation" type="password" autoComplete="new-password" maxLength={128} required /></label>
                {error && <p className="error" role="alert">{error}</p>}
                <button className="primary" type="submit">{busy ? "Setting up account…" : "Open admin workspace"}</button>
              </fieldset>
            </form>
          </> : <p>Open the one-time setup link generated on this computer.</p>}
          <a className="action-link" href="/login?next=admin">Sign in to an existing account</a>
        </section>
      </div>
    </main>
  );
}
