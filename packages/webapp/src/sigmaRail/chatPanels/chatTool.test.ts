import { callChatTool, type ChatToolResult } from "./chatTool";

const through = (result: ChatToolResult) => {
  const callServerTool = jest.fn(async () => result);
  return { app: { callServerTool }, callServerTool };
};

describe("callChatTool", () => {
  it("sends the name and arguments as given and unwraps a panel tool's answer", async () => {
    const { app, callServerTool } = through({
      structuredContent: { result: { data: { sigmarailEditStrategy: { ok: true, ir_content_hash: "abc" } } }, toolName: "EditSigmaRailStrategy" },
    });
    await expect(callChatTool(app, "EditSigmaRailStrategy", { irId: "s1" })).resolves.toEqual({
      kind: "answer",
      value: { ok: true, ir_content_hash: "abc" },
    });
    expect(callServerTool.mock.calls).toEqual([[{ name: "EditSigmaRailStrategy", arguments: { irId: "s1" } }]]);
  });

  it("unwraps an ordinary tool's answer", async () => {
    const { app } = through({ structuredContent: { data: { sigmarailReadiness: { ready: true } } } });
    await expect(callChatTool(app, "GetSigmaRailReadiness", {})).resolves.toEqual({ kind: "answer", value: { ready: true } });
  });

  it("reads the answer from the text when the chat app passes no structured part", async () => {
    const { app } = through({
      content: [{ type: "text", text: '{"result":{"data":{"sigmarailReadiness":{"ready":false}}},"toolName":"GetSigmaRailReadiness"}' }],
    });
    await expect(callChatTool(app, "GetSigmaRailReadiness", {})).resolves.toEqual({ kind: "answer", value: { ready: false } });
  });

  it("keeps a refusal the tool itself returned as its answer", async () => {
    const refusal = { ok: false, code: "hash_mismatch", message: "The strategy has changed." };
    const { app } = through({ structuredContent: { result: { data: { sigmarailEditStrategy: refusal } }, toolName: "EditSigmaRailStrategy" } });
    await expect(callChatTool(app, "EditSigmaRailStrategy", {})).resolves.toEqual({ kind: "answer", value: refusal });
  });

  describe("a result marked as an error", () => {
    const REFUSAL = { ok: false, code: "not_found", message: "No strategy has this ID." };
    it.each<[string, ChatToolResult, unknown]>([
      ["a disconnected app's sentence", { isError: true, content: [{ type: "text", text: "Claude is disconnected from SigmaRail." }] }, { kind: "error", message: "Claude is disconnected from SigmaRail." }],
      ["a timeout", { isError: true, content: [{ type: "text", text: "Request timed out" }] }, { kind: "error", message: "Request timed out" }],
      ["text that looks like a refusal in words only", { isError: true, content: [{ type: "text", text: "SigmaRail refused: nothing was saved" }] }, { kind: "error", message: "SigmaRail refused: nothing was saved" }],
      ["no content", { isError: true, content: [] }, { kind: "error", message: "" }],
      ["content that is absent", { isError: true }, { kind: "error", message: "" }],
      [
        "an ok false with no code",
        { isError: true, content: [{ type: "text", text: '{"data":{"sigmarailEditStrategy":{"ok":false}}}' }] },
        { kind: "error", message: '{"data":{"sigmarailEditStrategy":{"ok":false}}}' },
      ],
      [
        "SigmaRail's own refusal, told by ok false and a code",
        { isError: true, structuredContent: { result: { data: { sigmarailEditStrategy: REFUSAL } }, toolName: "EditSigmaRailStrategy" } },
        { kind: "answer", value: REFUSAL },
      ],
    ])("%s", async (_, result, expected) => {
      const { app } = through(result);
      await expect(callChatTool(app, "EditSigmaRailStrategy", {})).resolves.toEqual(expected);
    });
  });

  it("gives every sentence when a permission check refused the field", async () => {
    const { app } = through({
      structuredContent: { result: { data: null, errors: [{ message: "Saving strategies is turned off for Claude." }, { message: "Second." }] }, toolName: "EditSigmaRailStrategy" },
    });
    await expect(callChatTool(app, "EditSigmaRailStrategy", {})).resolves.toEqual({
      kind: "error",
      message: "Saving strategies is turned off for Claude.\nSecond.",
    });
  });

  it("reads an errors list as an error even beside data, and when it has no sentence", async () => {
    const { app } = through({ structuredContent: { data: { sigmarailEditStrategy: { ok: true, irContentHash: "h" } }, errors: [{}] } });
    await expect(callChatTool(app, "EditSigmaRailStrategy", {})).resolves.toEqual({ kind: "error", message: "" });
  });

  it("rejects when no answer came", async () => {
    const app = { callServerTool: jest.fn(async () => Promise.reject(new Error("Request timed out"))) };
    await expect(callChatTool(app, "EditSigmaRailStrategy", {})).rejects.toThrow("Request timed out");
  });
});
