import type { ToolAnswer } from "../strategyChange/panelHost";
import { drawPanelTest, type PanelTestHost } from "./panelTest";

function open(answer: () => Promise<ToolAnswer>, tenantContext?: string, connect?: PanelTestHost["connect"]) {
  const callTool = jest.fn((_name: string, _args: Record<string, unknown>) => answer());
  const root = document.createElement("div");
  drawPanelTest(root, {
    connect: connect ?? (async () => ({ buttons: "yes", shownAs: "inline, web" })),
    callTool,
    tenantContext: () => tenantContext,
  });
  const [read, write] = Array.from(root.querySelectorAll("button"));
  const texts = () => Array.from(root.querySelectorAll("p, pre"), (node) => node.textContent);
  return { root, callTool, read, write, texts };
}
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

const HINTS = [
  "This panel checks that SigmaRail can draw in this chat and that its buttons reach SigmaRail. Opening it asked SigmaRail for nothing.",
  "Asks SigmaRail which data is ready. It changes nothing.",
  "Asks SigmaRail to rename a strategy called “panel-test-no-such-strategy”. No strategy should have that name, so SigmaRail should refuse and save nothing. No other strategy is named.",
];

describe("the panel test", () => {
  it("calls nothing on opening, and says before the save button is pressed which strategy it names", async () => {
    const { callTool, texts, read, write } = open(async () => ({ kind: "answer", value: 1 }));
    await settle();
    expect(callTool).not.toHaveBeenCalled();
    expect([read.textContent, write.textContent]).toEqual(["Read data readiness", "Try a save"]);
    expect(texts()).toEqual([
      HINTS[0],
      "Connected to the chat app. It says buttons may call tools: yes. Shown as: inline, web.",
      HINTS[1], "", "",
      HINTS[2], "", "",
    ]);
  });

  it("the read button calls the readiness tool and shows the whole answer", async () => {
    const { callTool, read, texts } = open(async () => ({ kind: "answer", value: { ready: true, tables: ["a", "b"] } }), "tenant-1");
    read.click();
    expect(texts()[3]).toBe("Waiting for SigmaRail.");
    await settle();
    expect(callTool.mock.calls).toEqual([["GetSigmaRailReadiness", { tenantContext: "tenant-1" }]]);
    expect(texts().slice(3, 5)).toEqual(["SigmaRail answered:", '{\n  "ready": true,\n  "tables": [\n    "a",\n    "b"\n  ]\n}']);
  });

  it("the save button names only the throwaway strategy and shows the whole refusal", async () => {
    const { callTool, write, texts } = open(async () => ({ kind: "refused", message: "Saving strategies is turned off for Claude." }));
    write.click();
    await settle();
    expect(callTool.mock.calls).toEqual([
      [
        "EditSigmaRailStrategy",
        {
          irId: "panel-test-no-such-strategy",
          expectedHash: "0000000000000000000000000000000000000000000000000000000000000000",
          operations: [{ op: "set_name", name: "Panel test" }],
        },
      ],
    ]);
    expect(texts().slice(6, 8)).toEqual(["SigmaRail refused the request:", "Saving strategies is turned off for Claude."]);
  });

  it("says so when no answer came back, and when the chat app did not connect", async () => {
    const { read, texts } = open(
      () => Promise.reject(new Error("Request timed out")),
      undefined,
      () => Promise.reject(new Error("no chat app answered")),
    );
    read.click();
    await settle();
    expect(texts()[1]).toBe("This panel could not connect to the chat app, so its buttons can do nothing: no chat app answered");
    expect(texts()[3]).toBe("No answer came back, so this button did not reach SigmaRail: Request timed out");
    expect(read.disabled).toBe(false);
  });
});
