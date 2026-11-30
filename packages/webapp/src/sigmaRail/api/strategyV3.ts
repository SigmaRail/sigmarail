/** API client for version 3 strategy authoring (/api/strategy/v3/*; ADR 0025). */

import type { V3Authoring, V3Diagnostic, V3Document } from "../components/strategyV3/v3Document";
import { authenticatedFetch } from "./authenticatedFetch";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  headers.set("Accept", "application/json");
  if (init?.body) headers.set("Content-Type", "application/json");
  const res = await authenticatedFetch(path, { ...init, headers });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`Request failed ${res.status}: ${text}`);
  }
  return (await res.json()) as T;
}

export function fetchV3Authoring(): Promise<V3Authoring> {
  return request<V3Authoring>("/api/strategy/v3/authoring");
}

export function validateV3Document(document: V3Document): Promise<{ valid: boolean; diagnostics: V3Diagnostic[] }> {
  return request("/api/strategy/v3/validate", { method: "POST", body: JSON.stringify({ document }) });
}
