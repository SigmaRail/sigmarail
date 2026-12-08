/**
 * The screen Studio has selected, and what the `/screens` address carries for it (#417).
 *
 * The address only changes when the user changes the screen. So the selection starts from the
 * address it arrived on, and while a screen is still loading (its template's definition, the
 * saved screens, or the screener's report of an altered tree) the address keeps what it carried.
 */

import type { ScreenSource, UniverseQueryV1 } from "../types";
import { readScreenerState, type ScreenerUrlState } from "./screenerUrl";
import { whereToAst, type AstNode } from "./screenAst";

export type ArrivalSelection = {
  /** `ir` when the address names a template: it is the screen from the first render. */
  source: ScreenSource;
  templateId: string | null;
  /** A saved screen named by the address, held until the saved screens load. */
  pendingScreenId: string | null;
  /** The address carries a tree: the screen was altered, and stays so until the user changes it. */
  edited: boolean;
};

/** The selection an address means on arrival (a reload or a shared link). */
export function arrivalSelection(search: string): ArrivalSelection {
  const state = readScreenerState(search);
  return {
    source: state.template ? "ir" : "preset",
    templateId: state.template,
    pendingScreenId: state.screen,
    edited: Boolean(state.where ?? state.filters),
  };
}

export type ScreenerSelection = {
  source: ScreenSource;
  preset: string | null;
  templateId: string | null;
  savedScreenId: string | number | null;
  pendingScreenId: string | null;
  edited: boolean;
  /** The spec the screener reported, or null while it has not reported one. */
  spec: UniverseQueryV1 | null;
};

/**
 * The screen part of the address for a selection. An altered screen the screener has not
 * reported yet keeps the tree the address already carries, rather than dropping it.
 */
export function selectionAddress(
  selection: ScreenerSelection,
  addressWhere: AstNode | null,
): Pick<ScreenerUrlState, "template" | "preset" | "screen" | "where"> {
  const { source, preset, templateId, savedScreenId, pendingScreenId, edited, spec } = selection;
  return {
    template: source === "ir" ? templateId : null,
    preset: source === "preset" && preset ? preset : null,
    screen: savedScreenId != null ? String(savedScreenId) : pendingScreenId,
    where: edited ? (spec ? whereToAst(spec.where) : addressWhere) : null,
  };
}
