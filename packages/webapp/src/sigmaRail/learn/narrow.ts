import { useSyncExternalStore } from "react";

/** Below 900px Learn is a bar and a help modal; from 900px up it is the sidecar column (#849). */
export const NARROW_QUERY = "(max-width: 899px)";

function subscribe(onChange: () => void) {
  const query = typeof window !== "undefined" ? window.matchMedia?.(NARROW_QUERY) : undefined;
  query?.addEventListener?.("change", onChange);
  return () => query?.removeEventListener?.("change", onChange);
}

function snapshot(): boolean {
  return typeof window !== "undefined" ? (window.matchMedia?.(NARROW_QUERY).matches ?? false) : false;
}

/** Whether the viewport is narrow (below 900px); it follows resizes and rotations. */
export function useNarrow(): boolean {
  return useSyncExternalStore(subscribe, snapshot, () => false);
}
