/**
 * The strategy change panel's host inside a real chat app (ADR 0144 rules 6 to 8): the adapter
 * from `PanelHost` to the chat app's connection, and the reading of what the panel is opened with.
 */
import { callChatTool, type ChatToolCaller } from "../chatTool";
import { reportText } from "./chatWords";
import { onlyPanelTools, type PanelHost } from "./panelHost";
import type { PanelRequest } from "./panelModel";
import type { EditOperation } from "./trialAnswer";

/** The part of the chat app's connection the panel uses. */
export type ChatApp = ChatToolCaller & {
  updateModelContext(params: {
    content: { type: "text"; text: string }[];
    structuredContent: Record<string, unknown>;
  }): Promise<unknown>;
};

/** Only the panel's two tools can be called through the host this returns. */
export function chatPanelHost(app: ChatApp): PanelHost {
  return onlyPanelTools({
    callTool(name, args) {
      // No organization named: SigmaRail uses the person's only one, and refuses an empty name.
      const { tenantContext, ...rest } = args;
      return callChatTool(app, name, tenantContext ? { tenantContext, ...rest } : rest);
    },
    tellAssistant(report) {
      // A chat app that takes no such message has nothing to answer; the panel carries on.
      app
        .updateModelContext({ content: [{ type: "text", text: reportText(report) }], structuredContent: report })
        .catch(() => undefined);
    },
  });
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const text = (value: unknown) => (typeof value === "string" && value ? value : null);

/**
 * The proposal the assistant opened the panel with: the trial tool's own arguments. Null when
 * they hold no operations, or neither a saved strategy with its hash nor a document.
 */
export function requestFromToolInput(input: unknown): PanelRequest | null {
  if (!isRecord(input) || !Array.isArray(input.operations) || input.operations.length === 0) return null;
  if (!input.operations.every((operation) => isRecord(operation) && typeof operation.op === "string")) return null;
  const operations = input.operations as EditOperation[];
  const tenantContext = text(input.tenantContext) ?? "";
  const irId = text(input.irId);
  const expectedHash = text(input.expectedHash);
  if (irId !== null) return expectedHash === null ? null : { tenantContext, irId, expectedHash, operations };
  if (!isRecord(input.document)) return null;
  return { tenantContext, irId: null, expectedHash: null, document: input.document, operations };
}
