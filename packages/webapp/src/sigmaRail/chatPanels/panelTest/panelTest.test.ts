import type { ToolAnswer } from "../strategyChange/panelHost";
import { drawPanelTest, type PanelTestHost } from "./panelTest";

function open(answer: () => Promise<ToolAnswer>, tenantContext?: string, connect?: PanelTestHost["connect"], post: PanelTestHost["postMessage"] = async () => ({})) {
  const callTool = jest.fn((_name: string, _args: Record<string, unknown>) => answer());
  const postMessage = jest.fn(post);
  const root = document.createElement("div");
  drawPanelTest(root, {
    connect: connect ?? (async () => ({ buttonsMayCall: true, mayPost: true, display: "inline", platform: "web" })),
    callTool,
    postMessage,
    tenantContext: () => tenantContext,
  });
  const [read, write, postIt] = Array.from(root.querySelectorAll("button"));
  const texts = () => Array.from(root.querySelectorAll("p, pre"), (node) => node.textContent);
  return { root, callTool, postMessage, read, write, postIt, texts };
}
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

const HINTS = [
  "This panel checks that SigmaRail can draw in this chat and that its buttons reach SigmaRail. It also tests whether a panel can post a message into the chat. It uses your own SigmaRail connection. Opening it asked SigmaRail for nothing.",
  "Asks SigmaRail which data is ready. It changes nothing.",
  "Asks SigmaRail to rename the strategy with the ID “panel-test-no-such-strategy” to “Panel test”. No strategy should have that ID, so SigmaRail should refuse and save nothing. That refusal is the result that shows the button works. The request names no other strategy.",
  "Asks the app to post this message into the chat as yours: “The panel test posted this message. Please reply with the word received.” The expected result is that the message appears in the chat and Claude replies to it.",
];

describe("the panel test", () => {
  it("calls nothing on opening, and says before the save button is pressed which strategy it names", async () => {
    const { root, callTool, postMessage, texts, read, write, postIt } = open(async () => ({ kind: "answer", value: 1 }));
    await settle();
    expect(callTool).not.toHaveBeenCalled();
    expect(postMessage).not.toHaveBeenCalled();
    expect([read.textContent, write.textContent, postIt.textContent]).toEqual(["Read data readiness", "Try a save", "Post it"]);
    expect(root.querySelector("h2")?.textContent).toBe("Post a message");
    expect(texts()).toEqual([
      HINTS[0],
      "Connected to the chat app. Buttons may call SigmaRail: yes. Display: inline. Platform: web.",
      HINTS[1], "", "",
      HINTS[2], "", "",
      "The app says panels can post messages.", HINTS[3], "", "",
    ]);
  });

  it("the read button calls the readiness tool and shows the whole answer", async () => {
    const { callTool, read, texts } = open(async () => ({ kind: "answer", value: { overall_status: "ready", data: ["a", "b"] } }), "tenant-1");
    read.click();
    expect(texts()[3]).toBe("Waiting for SigmaRail.");
    await settle();
    expect(callTool.mock.calls).toEqual([["GetSigmaRailReadiness", { tenantContext: "tenant-1" }]]);
    expect(texts().slice(3, 5)).toEqual(["SigmaRail answered:", '{\n  "overall_status": "ready",\n  "data": [\n    "a",\n    "b"\n  ]\n}']);
  });

  it("the save button names only the throwaway strategy and shows the whole of an error that came back", async () => {
    const { callTool, write, texts } = open(async () => ({ kind: "error", message: "Saving strategies is turned off for Claude." }));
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
    expect(texts().slice(6, 8)).toEqual([
      "Not the expected result: the request came back as an error, not as SigmaRail's refusal. It can save nothing unless a strategy has the ID “panel-test-no-such-strategy”. What came back:",
      "Saving strategies is turned off for Claude.",
    ]);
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
    expect(texts()[3]).toBe("No answer came back, so it is not known whether this button reached SigmaRail: Request timed out");
    expect(read.disabled).toBe(false);
  });
});

describe("the panel test's save button, by the shape of the answer", () => {
  const ERROR =
    "Not the expected result: the request came back as an error, not as SigmaRail's refusal. It can save nothing unless a strategy has the ID “panel-test-no-such-strategy”. What came back:";
  const UNREADABLE = "What came back is not a save answer this panel can read, so it is not known whether anything was saved:";
  it.each<[string, ToolAnswer, string, string]>([
    [
      "SigmaRail's refusal that no strategy has the ID",
      { kind: "answer", value: { ok: false, code: "not_found" } },
      "The expected result: SigmaRail refused, because no strategy has this ID. Nothing was saved. This button reaches SigmaRail.",
      '{\n  "ok": false,\n  "code": "not_found"\n}',
    ],
    [
      "SigmaRail's refusal with another code",
      { kind: "answer", value: { ok: false, code: "legacy_read_only" } },
      "SigmaRail refused, but not for the expected reason. Nothing was saved. This button reaches SigmaRail. What SigmaRail said:",
      '{\n  "ok": false,\n  "code": "legacy_read_only"\n}',
    ],
    [
      "a save",
      { kind: "answer", value: { ok: true } },
      "Not the expected result: SigmaRail saved the change. A strategy has the ID “panel-test-no-such-strategy” and is now named “Panel test”.",
      '{\n  "ok": true\n}',
    ],
    ["an error that is a permission turned off", { kind: "error", message: "Saving strategies is turned off for Claude." }, ERROR, "Saving strategies is turned off for Claude."],
    ["an error that is a timeout", { kind: "error", message: "Request timed out" }, ERROR, "Request timed out"],
    ["an error with text nobody wrote for a person", { kind: "error", message: "502 Bad Gateway" }, ERROR, "502 Bad Gateway"],
    ["an error with no text", { kind: "error", message: "" }, ERROR, ""],
    ["ok false with no code", { kind: "answer", value: { ok: false } }, UNREADABLE, '{\n  "ok": false\n}'],
    ["a value that is not an object", { kind: "answer", value: "done" }, UNREADABLE, "done"],
    ["a server's error page", { kind: "answer", value: "<html>504 Gateway Timeout</html>" }, UNREADABLE, "<html>504 Gateway Timeout</html>"],
    ["an empty reply", { kind: "answer", value: "" }, "The reply was empty, so it is not known whether anything was saved.", ""],
  ])("%s", async (_, got, line, shown) => {
    const { write, texts } = open(async () => got);
    write.click();
    await settle();
    expect(texts().slice(6, 8)).toEqual([line, shown]);
  });

  it("a call that fails", async () => {
    const { write, texts } = open(() => Promise.reject(new Error("Request timed out")));
    write.click();
    await settle();
    expect(texts().slice(6, 8)).toEqual(["No answer came back, so it is not known whether this button reached SigmaRail: Request timed out", ""]);
  });

  it("the read button calls an error an error, not SigmaRail's refusal, and a chat app that says little reads not said", async () => {
    const { read, texts } = open(async () => ({ kind: "error", message: "off" }), undefined, async () => ({ buttonsMayCall: false, mayPost: false }));
    read.click();
    await settle();
    expect(texts()[1]).toBe("Connected to the chat app. Buttons may call SigmaRail: the chat app did not say. Display: not said. Platform: not said.");
    expect(texts().slice(3, 5)).toEqual(["The request came back as an error:", "off"]);
  });
});

describe("the panel test's read button, when what came back is not a readiness answer", () => {
  const UNREADABLE = "What came back is not a readiness answer this panel can read, so it is not known whether this button reached SigmaRail:";
  const EMPTY = "The reply was empty, so it is not known whether this button reached SigmaRail.";
  it.each<[string, unknown, string, string]>([
    ["a server's error page", "<html>504 Gateway Timeout</html>", UNREADABLE, "<html>504 Gateway Timeout</html>"],
    ["another object", { message: "off" }, UNREADABLE, '{\n  "message": "off"\n}'],
    ["null", null, UNREADABLE, "null"],
    ["an empty reply", "", EMPTY, ""],
    ["only spaces", " \n", EMPTY, ""],
    ["nothing at all", undefined, EMPTY, ""],
  ])("%s", async (_, value, line, below) => {
    const { read, texts } = open(async () => ({ kind: "answer", value }));
    read.click();
    await settle();
    expect(texts().slice(3, 5)).toEqual([line, below]);
  });
});

describe("the panel test's message button", () => {
  const answer = async (): Promise<ToolAnswer> => ({ kind: "answer", value: 1 });
  const silent = async () => ({ buttonsMayCall: true, mayPost: false });
  const NOT_SAID = "The app does not say that panels can post messages. You can still try.";

  it("posts the message, and says only that the app accepted it", async () => {
    const { callTool, postMessage, postIt, texts } = open(answer);
    postIt.click();
    expect(texts()[10]).toBe("Waiting for the app.");
    await settle();
    expect(postMessage.mock.calls).toEqual([["The panel test posted this message. Please reply with the word received."]]);
    expect(callTool).not.toHaveBeenCalled();
    expect(texts().slice(10)).toEqual(["The app accepted the message. Look for it in the chat.", ""]);
  });

  it("shows a refusal with the app's whole answer, and still asks when the app did not say it can", async () => {
    const { postMessage, postIt, texts } = open(answer, undefined, silent, async () => ({ isError: true }));
    await settle();
    expect(texts()[8]).toBe(NOT_SAID);
    expect(postIt.disabled).toBe(false);
    postIt.click();
    await settle();
    expect(postMessage).toHaveBeenCalledTimes(1);
    expect(texts().slice(10)).toEqual(["The app refused the message. What the app answered:", '{\n  "isError": true\n}']);
  });

  it("shows an error, and can be pressed again", async () => {
    const { postIt, texts } = open(answer, undefined, silent, () => Promise.reject(new Error("Method not found")));
    postIt.click();
    await settle();
    expect(texts().slice(10)).toEqual([
      "The request ended in an error, so it is not known whether the message was posted: Method not found",
      "",
    ]);
    expect(postIt.disabled).toBe(false);
  });

  it("does not claim to know what the app supports when it did not connect", async () => {
    const { texts } = open(answer, undefined, () => Promise.reject(new Error("no chat app answered")));
    await settle();
    expect(texts()[8]).toBe("It is not known whether the app lets panels post messages.");
  });
});
