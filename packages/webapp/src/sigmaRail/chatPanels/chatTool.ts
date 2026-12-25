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

/** What the result holds. Text that is not JSON, such as a server's error page, is kept as it came. */
function held(result: ChatToolResult): unknown {
  if (result.structuredContent !== undefined && result.structuredContent !== null) return result.structuredContent;
  const text = textOf(result.content);
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

/** The tool's own value in a result, or the errors that came in its place. */
function read(result: ChatToolResult): ToolAnswer {
  const outer = held(result);
  const body = isRecord(outer) && isRecord(outer.result) ? outer.result : outer;
  if (!isRecord(body)) return { kind: "answer", value: body };
  if (Array.isArray(body.errors) && body.errors.length > 0) {
    const messages = body.errors.flatMap((error) => (isRecord(error) && typeof error.message === "string" ? [error.message] : []));
    return { kind: "error", message: messages.join("\n") };
  }
  if (!isRecord(body.data)) return { kind: "answer", value: body };
  const fields = Object.values(body.data);
  return { kind: "answer", value: fields.length === 1 ? fields[0] : body.data };
}

/** SigmaRail's own refusal: a value with `ok: false` and a code. Told by its shape, never its words. */
const isOwnRefusal = (value: unknown) =>
  isRecord(value) && value.ok === false && typeof value.code === "string" && value.code !== "";

/**
 * Rejects when no answer came, as the chat app's own call does. A result marked as an error is an
 * error whatever its text says, unless it carries SigmaRail's own refusal: the text may come from
 * the chat app or from a server on the way, after the tool ran.
 */
export async function callChatTool(
  app: ChatToolCaller,
  name: string,
  args: Record<string, unknown>,
): Promise<ToolAnswer> {
  const result = await app.callServerTool({ name, arguments: args });
  if (!result.isError) return read(result);
  const carried = read(result);
  if (carried.kind === "answer" && isOwnRefusal(carried.value)) return carried;
  const said = textOf(result.content);
  const structured = result.structuredContent;
  return { kind: "error", message: said || (isRecord(structured) ? JSON.stringify(structured, null, 2) : "") };
}
