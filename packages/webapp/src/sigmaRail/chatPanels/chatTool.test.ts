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

  it("gives the server's own sentence when the request was refused before the tool ran", async () => {
    const { app } = through({ isError: true, content: [{ type: "text", text: "Claude is disconnected from SigmaRail." }] });
    await expect(callChatTool(app, "EditSigmaRailStrategy", {})).resolves.toEqual({
      kind: "refused",
      message: "Claude is disconnected from SigmaRail.",
    });
  });

  it("gives every sentence when a permission check refused the field", async () => {
    const { app } = through({
      structuredContent: { result: { data: null, errors: [{ message: "Saving strategies is turned off for Claude." }, { message: "Second." }] }, toolName: "EditSigmaRailStrategy" },
    });
    await expect(callChatTool(app, "EditSigmaRailStrategy", {})).resolves.toEqual({
      kind: "refused",
      message: "Saving strategies is turned off for Claude.\nSecond.",
    });
  });

  it("rejects when no answer came", async () => {
    const app = { callServerTool: jest.fn(async () => Promise.reject(new Error("Request timed out"))) };
    await expect(callChatTool(app, "EditSigmaRailStrategy", {})).rejects.toThrow("Request timed out");
  });
});
