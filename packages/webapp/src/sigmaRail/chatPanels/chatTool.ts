/**
 * One tool call from a chat panel, through the chat app that shows it, read into the panel's own
 * terms (ADR 0144). The MCP server wraps a panel tool's answer as
 * `{ result: { data: { <field>: value }, errors? }, toolName }`, and an ordinary tool's as
 * `{ data: { <field>: value }, errors? }`; both are unwrapped here so a panel sees only the value.
 */
import type { ToolAnswer } from "./strategyChange/panelHost";

export type ChatToolResult = { isError?: boolean; content?: unknown; structuredContent?: unknown };

/** The part of the chat app's connection a panel's tool call needs. */
export type ChatToolCaller = {
  callServerTool(params: { name: string; arguments: Record<string, unknown> }): Promise<ChatToolResult>;
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** Every text part of a tool result, in order. */
function textOf(content: unknown): string {
  if (!Array.isArray(content)) return "";
  return content
    .flatMap((part) => (isRecord(part) && part.type === "text" && typeof part.text === "string" ? [part.text] : []))
    .join("\n");
}

function structured(result: ChatToolResult): unknown {
  if (result.structuredContent !== undefined) return result.structuredContent;
  try {
    return JSON.parse(textOf(result.content));
  } catch {
    return undefined;
  }
}

/** Rejects when no answer came, as the chat app's own call does. */
export async function callChatTool(
  app: ChatToolCaller,
  name: string,
  args: Record<string, unknown>,
): Promise<ToolAnswer> {
  const result = await app.callServerTool({ name, arguments: args });
  if (result.isError) return { kind: "refused", message: textOf(result.content) };
  const outer = structured(result);
  const body = isRecord(outer) && isRecord(outer.result) ? outer.result : outer;
  if (!isRecord(body)) return { kind: "answer", value: body };
  const messages = Array.isArray(body.errors)
    ? body.errors.flatMap((error) => (isRecord(error) && typeof error.message === "string" ? [error.message] : []))
    : [];
  if (messages.length > 0) return { kind: "refused", message: messages.join("\n") };
  if (!isRecord(body.data)) return { kind: "answer", value: body };
  const fields = Object.values(body.data);
  return { kind: "answer", value: fields.length === 1 ? fields[0] : body.data };
}
