import { apiFetch } from "./demo";
export type AccountStatus = {
  available: boolean;
  account: { id: string; username: string; admin: boolean } | null;
};

async function request(path: string, options?: RequestInit): Promise<AccountStatus> {
  const response = await apiFetch("/api/account/" + path, { cache: "no-store", ...options });
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) {
    throw new Error(typeof result?.detail === "string" ? result.detail : "Could not reach the local account service.");
  }
  return result as AccountStatus;
}

export const getAccountStatus = (signal?: AbortSignal) => request("session", { signal });
export const authenticate = (action: "register" | "login", username: string, password: string) => request(action, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ username, password }),
});
export const signOut = () => request("logout", { method: "POST" });
export const setupAdmin = (username: string, code: string, password: string) => request("admin-setup", {
  method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ username, code, password }),
});
