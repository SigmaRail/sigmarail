import { chatPanelHost, requestFromToolInput, type ChatApp } from "./chatHost";
import { reportText } from "./chatWords";
import { EDIT_TOOL, TRIAL_TOOL, type PanelReport, type PanelTool } from "./panelHost";

const OPERATIONS = [{ op: "set_name", name: "Momentum 21" }];

function chatApp(result: unknown = { structuredContent: { result: { data: { sigmarailStrategyTryEdit: { ok: true } } }, toolName: TRIAL_TOOL } }) {
  const calls: unknown[] = [];
  const told: unknown[] = [];
  const app: ChatApp = {
    callServerTool: async (params) => {
      calls.push(params);
      return result as never;
    },
    updateModelContext: async (params) => {
      told.push(params);
      return {};
    },
  };
  return { app, calls, told };
}

describe("the panel's host in a chat app", () => {
  it("sends the trial as the tool's arguments and hands back only the answer", async () => {
    const { app, calls } = chatApp();
    const answer = await chatPanelHost(app).callTool(TRIAL_TOOL, { tenantContext: "acme", irId: "s1", expectedHash: "h1", operations: OPERATIONS });
    expect(calls).toEqual([{ name: TRIAL_TOOL, arguments: { tenantContext: "acme", irId: "s1", expectedHash: "h1", operations: OPERATIONS } }]);
    expect(answer).toEqual({ kind: "answer", value: { ok: true } });
  });

  it("names no organization when the assistant named none", async () => {
    const { app, calls } = chatApp();
    await chatPanelHost(app).callTool(EDIT_TOOL, { tenantContext: "", irId: "s1", expectedHash: "h1", operations: OPERATIONS });
    expect(calls).toEqual([{ name: EDIT_TOOL, arguments: { irId: "s1", expectedHash: "h1", operations: OPERATIONS } }]);
  });

  it("calls no tool but the panel's two", async () => {
    const { app, calls } = chatApp();
    await expect(chatPanelHost(app).callTool("execute" as PanelTool, { query: "{ __typename }" })).rejects.toThrow(
      "The panel may not call execute.",
    );
    expect(calls).toEqual([]);
  });

  it("tells the assistant what is ticked, as text and as the report itself", () => {
    const { app, told } = chatApp();
    const report: PanelReport = { status: "not_saved", tickedOperations: OPERATIONS, proposedOperations: 3, savedHash: null };
    chatPanelHost(app).tellAssistant(report);
    expect(told).toEqual([
      {
        content: [
          {
            type: "text",
            text: 'Strategy change panel: 1 of 3 proposed operations is ticked. Nothing has been saved. Ticked operations, as they would be sent: [{"op":"set_name","name":"Momentum 21"}]',
          },
        ],
        structuredContent: report,
      },
    ]);
  });

  it("carries on when the chat app takes no such message", async () => {
    const { app } = chatApp();
    app.updateModelContext = () => Promise.reject(new Error("not supported"));
    expect(() => chatPanelHost(app).tellAssistant({ status: "discarded", tickedOperations: [], proposedOperations: 1, savedHash: null })).not.toThrow();
    await Promise.resolve();
  });
});

describe("what the assistant is told", () => {
  const told = (report: Partial<PanelReport>) =>
    reportText({ status: "not_saved", tickedOperations: [], proposedOperations: 2, savedHash: null, ...report });

  it.each([
    [{ status: "saved", tickedOperations: OPERATIONS, savedHash: "h2" }, "Strategy change panel: 1 of 2 proposed operations is ticked. The person saved the ticked operations from the panel. The strategy's hash is now h2."],
    [{ status: "discarded" }, "Strategy change panel: 0 of 2 proposed operations are ticked. The person discarded the proposal in the panel. Nothing was saved."],
    [{ status: "holds_changes" }, "Strategy change panel: 0 of 2 proposed operations are ticked. The strategy already holds these changes. No save from this panel was seen to store them, so don't say who saved them."],
    [
      { status: "save_not_confirmed" },
      "Strategy change panel: 0 of 2 proposed operations are ticked. A save was sent from the panel and no answer came back, so the strategy may or may not hold these changes. Read the strategy before you say what was saved, and before you send any edit.",
    ],
  ] as [Partial<PanelReport>, string][])("%j", (report, sentence) => {
    expect(told(report)).toBe(`${sentence} Ticked operations, as they would be sent: ${JSON.stringify(report.tickedOperations ?? [])}`);
  });
});

describe("what the panel is opened with", () => {
  it("reads a saved strategy's proposal", () => {
    expect(requestFromToolInput({ tenantContext: "acme", irId: "s1", expectedHash: "h1", operations: OPERATIONS, includeDocument: true })).toEqual({
      tenantContext: "acme",
      irId: "s1",
      expectedHash: "h1",
      operations: OPERATIONS,
    });
  });

  it("reads a proposal on a document, with no organization named", () => {
    const document = { kind: "sigmarail.strategy", version: 3 };
    expect(requestFromToolInput({ document, operations: OPERATIONS })).toEqual({
      tenantContext: "",
      irId: null,
      expectedHash: null,
      document,
      operations: OPERATIONS,
    });
  });

  it.each([
    ["nothing", undefined],
    ["no operations", { irId: "s1", expectedHash: "h1", operations: [] }],
    ["operations that are not operations", { irId: "s1", expectedHash: "h1", operations: ["set_name"] }],
    ["a saved strategy without its hash", { irId: "s1", operations: OPERATIONS }],
    ["neither a strategy nor a document", { operations: OPERATIONS }],
  ])("reads no proposal from %s", (_name, input) => {
    expect(requestFromToolInput(input)).toBeNull();
  });
});
