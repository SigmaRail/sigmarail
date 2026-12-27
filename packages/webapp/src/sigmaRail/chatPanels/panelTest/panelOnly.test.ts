import { drawPanelOnly, type OpeningResult } from "./panelOnly";

function open() {
  let give: (result: OpeningResult) => void = () => undefined;
  const root = document.createElement("div");
  drawPanelOnly(root, (listener) => (give = listener));
  return { status: () => root.querySelector("[role=status]")?.textContent, give: (result: OpeningResult) => give(result) };
}

// The shapes the MCP server sends for `{ __typename panelOnly: __typename @private }`.
const OPEN_PART = { result: { data: { __typename: "Query" } }, toolName: "ShowSigmaRailPanelTest" };
const WHOLE = { result: { data: { __typename: "Query", panelOnly: "Query" } }, toolName: "ShowSigmaRailPanelTest" };
const text = (value: unknown) => [{ type: "text", text: JSON.stringify(value) }];

it("waits until the chat app hands over the answer that opened the panel", () => {
  expect(open().status()).toBe("Waiting for the app to give this panel the answer that opened it.");
});

it.each<[string, OpeningResult, string]>([
  [
    "the marked part came to the panel alone",
    { content: text(OPEN_PART), structuredContent: OPEN_PART, _meta: { structuredContent: WHOLE } },
    "This panel received the marked part, and it was not in the rest of the answer.",
  ],
  [
    "the app dropped the marked part",
    { content: text(OPEN_PART), structuredContent: OPEN_PART },
    "This panel did not receive the marked part. A panel in this app has to ask SigmaRail for its data itself.",
  ],
  [
    "the server left the marked part in the open text",
    { content: text(WHOLE), _meta: { structuredContent: WHOLE } },
    "The marked part was also in the rest of the answer, which the conversation can hold.",
  ],
  [
    "the server left the marked part in the open data",
    { content: [], structuredContent: WHOLE },
    "The marked part was also in the rest of the answer, which the conversation can hold.",
  ],
])("says when %s", (_, result, line) => {
  const { give, status } = open();
  give(result);
  expect(status()).toBe(line);
});
