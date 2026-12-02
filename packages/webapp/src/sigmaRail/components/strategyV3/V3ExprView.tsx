import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import type { V3Expr } from "./v3Document";

/** Expression descriptions keyed by the editor's path (Spec `describe_expressions`). */
export type V3ExprDescriptions = Record<string, string>;

export type V3ExprView = {
  descriptions: V3ExprDescriptions;
  isOpen: (path: string) => boolean;
  setOpen: (path: string, open: boolean) => void;
};

const ExprViewContext = createContext<V3ExprView | null>(null);

/**
 * Read first, edit on demand (issue #152): expressions start collapsed to one line, and the
 * editor remembers which ones the author opened while the strategy stays open.
 */
export function V3ExprViewProvider({ descriptions, children }: { descriptions: V3ExprDescriptions; children: ReactNode }) {
  const [open, setOpenPaths] = useState<ReadonlySet<string>>(() => new Set());
  const setOpen = useCallback((path: string, next: boolean) => {
    setOpenPaths((current) => {
      if (current.has(path) === next) return current;
      const copy = new Set(current);
      if (next) copy.add(path);
      else copy.delete(path);
      return copy;
    });
  }, []);
  const value = useMemo<V3ExprView>(
    () => ({ descriptions, isOpen: (path) => open.has(path), setOpen }),
    [descriptions, open, setOpen],
  );
  return <ExprViewContext.Provider value={value}>{children}</ExprViewContext.Provider>;
}

/** The collapse state, or null outside a provider (the editor then always shows the form). */
export function useExprView(): V3ExprView | null {
  return useContext(ExprViewContext);
}

/** A short stand-in until the Spec's description arrives, or while the expression doesn't parse. */
export function fallbackDescription(value: V3Expr): string {
  if (value.type === "ref") return typeof value.field === "string" && value.field ? String(value.field) : "field…";
  if (value.type === "lit") return value.value === undefined || value.value === "" ? "value…" : String(value.value);
  return `${value.type} …`;
}
