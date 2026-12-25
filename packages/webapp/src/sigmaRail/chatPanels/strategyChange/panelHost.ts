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
   * The request was refused before the tool ran, with the server's own sentence: a permission
   * turned off, a disconnected app. No code tells these apart, so the panel shows the sentence.
   */
  | { kind: "refused"; message: string };

/** What the assistant is told after each change of the panel (ADR 0144, rule 7). */
export type PanelReport = {
  /** `holds_changes`: the strategy holds exactly these changes, though no save was seen to store them. */
  status: "not_saved" | "saved" | "discarded" | "holds_changes";
  /** The operations ticked now, as they would be sent. */
  tickedOperations: unknown[];
  proposedOperations: number;
  /** The hash the save returned, when it gave one. */
  savedHash: string | null;
  /**
   * A save got no answer, and nothing has shown whether it went through: the strategy may or may
   * not hold what that save sent, whatever `status` says. With `holds_changes`, the strategy holds
   * these changes and it is not known whether that save put them there.
   */
  saveNotConfirmed: boolean;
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
