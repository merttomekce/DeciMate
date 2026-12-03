export const adminDateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export async function adminRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch("/api/admin/" + path, { cache: "no-store", ...options });
  const body = await response.json().catch(() => null);
  if (!response.ok || !body) {
    throw new Error(typeof body?.detail === "string" ? body.detail : "Could not load the administration data.");
  }
  return body as T;
}

export function adminError(problem: unknown) {
  return problem instanceof Error ? problem.message : "The request failed.";
}
