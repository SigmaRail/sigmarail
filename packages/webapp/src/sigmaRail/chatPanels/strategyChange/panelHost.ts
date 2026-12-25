/**
 * What the strategy change panel needs from the chat app that shows it (ADR 0144, rules 7 and 8).
 * The view and its tests know only this interface; the adapter for a real chat app lives with the
 * build that serves the panel, so no messaging library is imported here.
 */

export const TRIAL_TOOL = "TrySigmaRailStrategyEdit";
export const EDIT_TOOL = "EditSigmaRailStrategy";
export type PanelTool = typeof TRIAL_TOOL | typeof EDIT_TOOL;

export type ToolAnswer =
  /** The tool ran; `value` is its answer, which may itself be a refusal (`ok: false`). */
  | { kind: "answer"; value: unknown }
  /**
   * An error came back in place of the tool's answer: a permission turned off, a disconnected
   * app, a request that timed out on the way. No code tells these apart, and none says whether
   * the tool ran, so on a save it is not a refusal: only `ok: false` with a code is.
   */
  | { kind: "error"; message: string };

/** What the assistant is told after each change of the panel (ADR 0144, rule 7). */
export type PanelReport = {
  /**
   * `not_saved` and `discarded` are told only when the panel knows no save is unanswered.
   *
   * `save_not_confirmed`: a save was sent and no answer said whether it was stored, so the strategy
   * may or may not hold these changes. The assistant reads the strategy before it says what was
   * saved, and before it sends any edit. After Discard the status stays, with no operations ticked.
   *
   * `holds_changes`: the strategy holds exactly these changes. No answer said that a save from this
   * panel stored them, so the assistant doesn't say who saved them.
   */
  status: "not_saved" | "saved" | "discarded" | "holds_changes" | "save_not_confirmed";
  /** The operations ticked now, as they would be sent. */
  tickedOperations: unknown[];
  proposedOperations: number;
  /**
   * The strategy's hash, when the panel knows the strategy holds these operations: the hash a save
   * returned, or the current hash SigmaRail gave when the strategy was found to hold them. Null
   * otherwise.
   */
  strategyHash: string | null;
};

export type PanelHost = {
  /** Calls one of the panel's two tools. Rejects when no answer came. */
  callTool(name: PanelTool, args: Record<string, unknown>): Promise<ToolAnswer>;
  tellAssistant(report: PanelReport): void;
};

/**
 * Wraps a host so that nothing but the panel's two tools can be called through it, whatever the
 * caller passes (ADR 0144, rule 8).
 */
export function onlyPanelTools(host: PanelHost): PanelHost {
  return {
    callTool(name, args) {
      if (name !== TRIAL_TOOL && name !== EDIT_TOOL) {
        return Promise.reject(new Error(`The panel may not call ${String(name)}.`));
      }
      return host.callTool(name, args);
    },
    tellAssistant: (report) => host.tellAssistant(report),
  };
}
