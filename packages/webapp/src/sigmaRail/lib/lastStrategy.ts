/**
 * The strategy last opened in Studio, per organization (#715 C1): Strategies opens it again
 * instead of a blank draft. Kept in this browser only.
 */
import { getActiveTenantId } from "./tenantRequest";

const key = () => `sigmarail.strategies.last:${getActiveTenantId() ?? "none"}`;

export function readLastStrategy(): string | null {
  try {
    return window.localStorage.getItem(key()) || null;
  } catch {
    return null;
  }
}

export function writeLastStrategy(irId: string | null): void {
  try {
    if (irId) window.localStorage.setItem(key(), irId);
    else window.localStorage.removeItem(key());
  } catch {
    // A full or blocked store only forgets the last strategy.
  }
}
