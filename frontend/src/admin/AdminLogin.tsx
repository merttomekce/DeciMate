import { useState } from "react";
import { adminApi } from "../api/adminClient";
import { ApiError } from "../api/client";

interface Props {
  onLoggedIn: (username: string) => void;
}

export function AdminLogin({ onLoggedIn }: Props) {
  const [mode, setMode] = useState<"password" | "token">("password");
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await adminApi.login(
        mode === "token" ? { token: token.trim() } : { username: username.trim(), password },
      );
      setPassword("");
      setToken("");
      onLoggedIn(res.username);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="admin-login-shell">
      <section className="card stack gap-md">
        <h1>DeciMate Admin Monitoring</h1>
        <p className="muted small">
          Restricted developer &amp; operator console for inspecting agent execution graphs, tool inputs/outputs, and
          validation errors.
        </p>

        <div className="row gap-md small">
          <label>
            <input type="radio" checked={mode === "password"} onChange={() => setMode("password")} /> Username &amp; Password
          </label>
          <label>
            <input type="radio" checked={mode === "token"} onChange={() => setMode("token")} /> Admin Token
          </label>
        </div>

        <form onSubmit={submit} className="stack gap-sm">
          {mode === "password" ? (
            <>
              <label>
                Username
                <input value={username} onChange={(e) => setUsername(e.target.value)} required />
              </label>
              <label>
                Password
                <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
              </label>
            </>
          ) : (
            <label>
              Admin Token
              <input
                type="password"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="DECIMATE_ADMIN_TOKEN"
                required
              />
            </label>
          )}
          <button type="submit" disabled={busy}>
            {busy ? "Signing in…" : "Sign In to Admin Panel"}
          </button>
        </form>

        {error && <p className="msg-err">{error}</p>}
      </section>
    </main>
  );
}
