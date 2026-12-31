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
    const report: PanelReport = { status: "not_saved", tickedOperations: OPERATIONS, proposedOperations: 3, strategyHash: null };
    chatPanelHost(app).tellAssistant(report);
    expect(told).toEqual([
      {
        content: [
          {
            type: "text",
            text: `Strategy change panel: 1 of 3 proposed operations is ticked. Where the person changed a value in the panel and the panel tried it, the list has their value, not the one you proposed. Where they are still typing, or typed a value the panel can't send, the list does not have what they typed. Nothing has been saved from this panel. Ticked operations, as they would be sent: [{"op":"set_name","name":"Momentum 21"}]`,
          },
        ],
        structuredContent: report,
      },
    ]);
  });

  it("carries on when the chat app takes no such message", async () => {
    const { app } = chatApp();
    app.updateModelContext = () => Promise.reject(new Error("not supported"));
    expect(() => chatPanelHost(app).tellAssistant({ status: "discarded", tickedOperations: [], proposedOperations: 1, strategyHash: null })).not.toThrow();
    await Promise.resolve();
  });
});

describe("what the assistant is told", () => {
  const told = (report: Partial<PanelReport>) =>
    reportText({ status: "not_saved", tickedOperations: [], proposedOperations: 2, strategyHash: null, ...report });

  const FIRST = "Strategy change panel: 1 of 2 proposed operations is ticked.";
  const NONE = "Strategy change panel: 0 of 2 proposed operations are ticked.";
  const THEIRS = "Where the person changed a value in the panel and the panel tried it, the list has their value, not the one you proposed.";
  const TYPING = "Where they are still typing, or typed a value the panel can't send, the list does not have what they typed.";
  const LIST = '[{"op":"set_name","name":"Momentum 21"}]';
  const NOT_CONFIRMED =
    "A save was sent from the panel and no answer said whether it was stored, so the strategy may or may not hold these changes. Read the strategy before you say what was saved, and before you send any edit.";

  it.each([
    [{ status: "not_saved", tickedOperations: OPERATIONS }, `${FIRST} ${THEIRS} ${TYPING} Nothing has been saved from this panel. Ticked operations, as they would be sent: ${LIST}`],
    [{ status: "not_saved" }, `${NONE} ${THEIRS} ${TYPING} Nothing has been saved from this panel. No operation is ticked.`],
    [
      { status: "saved", tickedOperations: OPERATIONS, strategyHash: "h2" },
      `${FIRST} ${THEIRS} The person saved these operations from the panel. The strategy's hash is now h2; use it for any later edit. The operations saved: ${LIST}`,
    ],
    [{ status: "saved", tickedOperations: OPERATIONS }, `${FIRST} ${THEIRS} The person saved these operations from the panel. The operations saved: ${LIST}`],
    [{ status: "discarded" }, `${NONE} The person discarded the proposal in the panel. Nothing was saved from this panel.`],
    [
      { status: "holds_changes", tickedOperations: OPERATIONS },
      `${FIRST} ${THEIRS} The strategy holds exactly these changes. No save from this panel was seen to store them, so don't say who saved them. The operations tried: ${LIST}`,
    ],
    [
      { status: "holds_changes", tickedOperations: OPERATIONS, strategyHash: "h3" },
      `${FIRST} ${THEIRS} The strategy holds exactly these changes. Its hash is h3; use it for any later edit. A save was sent from this panel, but no answer said it stored them, so don't say who saved them. The operations tried: ${LIST}`,
    ],
    [{ status: "save_not_confirmed", tickedOperations: OPERATIONS }, `${FIRST} ${THEIRS} ${TYPING} ${NOT_CONFIRMED} Ticked operations, as they would be sent: ${LIST}`],
    [{ status: "save_not_confirmed" }, `${NONE} ${THEIRS} ${TYPING} ${NOT_CONFIRMED} No operation is ticked now. That does not show that nothing was saved.`],
  ] as [Partial<PanelReport>, string][])("%j", (report, sentence) => {
    expect(told(report)).toBe(sentence);
  });

  it("after a later proposal, sends the last report again and every later one with one sentence added after the first", () => {
    const LATER =
      "This panel still shows the proposal it was opened with. A later proposal sent to it was not shown, so the person has not seen it. Don't describe it as shown. If sending it again does not open a new panel, describe those changes in the chat.";
    const { app, told: sent } = chatApp();
    const host = chatPanelHost(app);
    host.laterProposal();
    expect(sent).toEqual([]);
    const report: PanelReport = { status: "discarded", tickedOperations: [], proposedOperations: 2, strategyHash: null };
    const fresh = chatApp();
    const second = chatPanelHost(fresh.app);
    second.tellAssistant(report);
    second.laterProposal();
    second.tellAssistant(report);
    const plain = `${NONE} The person discarded the proposal in the panel. Nothing was saved from this panel.`;
    const added = `${NONE} ${LATER} The person discarded the proposal in the panel. Nothing was saved from this panel.`;
    expect(fresh.told).toEqual(
      [plain, added, added].map((text) => ({ content: [{ type: "text", text }], structuredContent: report })),
    );
  });
});

describe("a later proposal while a save has no answer yet", () => {
  const NOT_SAVED: PanelReport = { status: "not_saved", tickedOperations: OPERATIONS, proposedOperations: 1, strategyHash: null };
  const SAVED: PanelReport = { ...NOT_SAVED, status: "saved", strategyHash: "h2" };
  const statuses = (told: unknown[]) => told.map((sent) => (sent as { structuredContent: PanelReport }).structuredContent.status);
  const texts = (told: unknown[]) => told.map((sent) => (sent as { content: { text: string }[] }).content[0].text);

  it("never says nothing was saved, from the save's sending until the panel's next report", async () => {
    const { app, told } = chatApp();
    const host = chatPanelHost(app);
    host.tellAssistant(NOT_SAVED);
    const saving = host.callTool(EDIT_TOOL, { irId: "s1", expectedHash: "h1", operations: OPERATIONS });
    host.laterProposal();
    await saving;
    host.laterProposal();
    // The panel reads the strategy again before it reports: the save is still not known.
    await host.callTool(TRIAL_TOOL, { irId: "s1", expectedHash: "h1", operations: OPERATIONS });
    host.laterProposal();
    host.tellAssistant(SAVED);
    host.laterProposal();
    expect(statuses(told)).toEqual(["not_saved", "save_not_confirmed", "save_not_confirmed", "save_not_confirmed", "saved", "saved"]);
    for (const text of texts(told).slice(1)) expect(text).not.toMatch(/Nothing (has been|was) saved/);
  });

  it("says nothing was saved again once the panel has reported a refused save", async () => {
    const { app, told } = chatApp();
    const host = chatPanelHost(app);
    host.tellAssistant(NOT_SAVED);
    await host.callTool(EDIT_TOOL, { irId: "s1", expectedHash: "h1", operations: OPERATIONS });
    host.tellAssistant(NOT_SAVED);
    host.laterProposal();
    expect(statuses(told)).toEqual(["not_saved", "not_saved", "not_saved"]);
  });

  it("a trial alone changes nothing about what is told", async () => {
    const { app, told } = chatApp();
    const host = chatPanelHost(app);
    host.tellAssistant(NOT_SAVED);
    const trial = host.callTool(TRIAL_TOOL, { irId: "s1", expectedHash: "h1", operations: OPERATIONS });
    host.laterProposal();
    await trial;
    expect(statuses(told)).toEqual(["not_saved", "not_saved"]);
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
