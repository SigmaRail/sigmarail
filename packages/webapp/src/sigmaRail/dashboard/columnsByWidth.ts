/**
 * Which columns a Dashboard table shows at the width it is drawn at (issue 1654). The page sits
 * beside Learn, so the room a table has is its own width, not the window's: a column is left out
 * below the width named for it, and the table never scrolls sideways.
 */

import { useLayoutEffect, useState } from "react";

/** A column left out while the table is narrower than `below` pixels. */
export type Drop = { id: string; below: number };

/** The columns that fit. A width not measured yet (null) keeps them all. */
export function columnsThatFit<T extends { id: string }>(columns: T[], width: number | null, drops: Drop[]): T[] {
  if (width === null) return columns;
  const gone = new Set(drops.filter((drop) => width < drop.below).map((drop) => drop.id));
  return columns.filter((column) => !gone.has(column.id));
}

/** The classes a cell takes while the table is at least `from` pixels wide. */
export type Room = { from: number; className: string };

/** The classes for the widest room the table reaches; `narrow` below them all, and for a width not measured yet. */
export function roomAt(width: number | null, rooms: Room[], narrow: string): string {
  if (width === null) return narrow;
  const reached = rooms.filter((room) => width >= room.from).sort((a, b) => b.from - a.from)[0];
  return reached ? reached.className : narrow;
}

/** The width an element is drawn at, in pixels; null until it is measured. `ref` goes on the element. */
export function useWidth<T extends HTMLElement = HTMLDivElement>() {
  const [element, setElement] = useState<T | null>(null);
  const [width, setWidth] = useState<number | null>(null);
  useLayoutEffect(() => {
    if (!element) return;
    const take = (next: number) => {
      if (next > 0) setWidth(next);
    };
    take(element.getBoundingClientRect().width);
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => take(entry?.contentRect.width ?? 0));
    observer.observe(element);
    return () => observer.disconnect();
  }, [element]);
  return { ref: setElement, width };
}
