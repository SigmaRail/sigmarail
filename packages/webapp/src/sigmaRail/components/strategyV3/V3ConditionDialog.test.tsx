import { readFileSync } from "fs";
import { join } from "path";
import { useState } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import {
  completeExpression,
  ExpressionCallError,
  parseExpression,
  printExpression,
  type CompletedExpression,
  type ParsedExpression,
  type ServedSuggestion,
} from "../../api/expressionText";
import { DiagnosticMessage, PARSE_DEBOUNCE_MS, V3ConditionDialog } from "./V3ConditionDialog";
import { documentForEditing, type V3Document, type V3Expr } from "./v3Document";

// The server is the only thing mocked: its answers are the Spec's own for these texts
// (sigmarail_spec.lang.text and lang.complete on the trend-template-breakout example).
jest.mock("../../api/expressionText", () => ({
  ...jest.requireActual("../../api/expressionText"),
  parseExpression: jest.fn(),
  printExpression: jest.fn(),
  completeExpression: jest.fn(),
}));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const read = <T,>(path: string): T => JSON.parse(readFileSync(path, "utf-8")) as T;
const doc = documentForEditing(read<V3Document>(join(SPEC, "examples/v3/trend-template-breakout.json")));

const ref = (field: string): V3Expr => ({ type: "ref", ns: "row", field });
const STORED: V3Expr = { type: "gte", left: ref("rs_rating"), right: { type: "lit", value: 80 } };
// The same tree as the server dumps it, keys in another order.
const STORED_PARSED: V3Expr = { left: ref("rs_rating"), right: { type: "lit", value: 80 }, type: "gte" };
const CHANGED: V3Expr = { type: "gte", left: ref("rs_rating"), right: { type: "lit", value: 85 } };

const RS80 = "Relative strength rating (percentile 0-100) is at least 80";
const RS85 = "Relative strength rating (percentile 0-100) is at least 85";
const answers: Record<string, ParsedExpression> = {
  "px.rs_rating >= 80": { tree: STORED_PARSED, result_type: "bool", diagnostics: [], sentence: RS80 },
  "px.rs_rating  >=   80": { tree: STORED_PARSED, result_type: "bool", diagnostics: [], sentence: RS80 },
  "px.rs_rating >= 85": { tree: CHANGED, result_type: "bool", diagnostics: [], sentence: RS85 },
  "px.rs_rating >= ": {
    tree: null,
    result_type: null,
    sentence: null,
    diagnostics: [
      {
        code: "incomplete",
        path: "$",
        message: "The expression ends before it is complete. Finish it, or remove the last operator.",
        span: [16, 16],
      },
    ],
  },
  "rs_rating >= 85": {
    tree: null,
    result_type: null,
    sentence: null,
    diagnostics: [
      { code: "bare_name", path: "$", message: "rs_rating needs its table name. Write it as px.rs_rating.", span: [0, 9] },
    ],
  },
  "px.adv20_dollar": {
    tree: ref("adv20_dollar"),
    result_type: "number",
    diagnostics: [],
    sentence: "Average daily dollar volume, 20 sessions (USD)",
  },
  "px.rs_r": {
    tree: ref("rs_r"),
    result_type: null,
    sentence: null,
    diagnostics: [
      { code: "unknown_field", path: "$", message: "There is no field called rs_r. Check the spelling.", span: [0, 7] },
    ],
  },
};

const ADV20: ServedSuggestion = {
  text: "px.adv20_dollar",
  ns: "row",
  name: "adv20_dollar",
  title: "Average daily dollar volume, 20 sessions (USD)",
  meaning:
    "The average daily dollar volume over the last 20 sessions: the average of the split-adjusted close times the split-adjusted volume.",
};
const RS_SUGGESTIONS: ServedSuggestion[] = [
  { text: "px.rs_rating", ns: "row", name: "rs_rating", title: "Relative strength rating (percentile 0-100)", meaning: null },
  { text: "px.rs_rating_12m", ns: "row", name: "rs_rating_12m", title: "Relative strength rating, 12 months (percentile 0-100)", meaning: null },
];
// lang.complete's answers, keyed by text and caret.
const completions: Record<string, CompletedExpression> = {
  "adv20@5": { word: [0, 5], suggestions: [ADV20] },
  "px.rs_r@7": { word: [0, 7], suggestions: RS_SUGGESTIONS },
};

const parse = jest.mocked(parseExpression);
const print = jest.mocked(printExpression);
const complete = jest.mocked(completeExpression);

beforeEach(() => {
  parse.mockReset();
  print.mockReset();
  complete.mockReset();
  complete.mockImplementation(async (text, caret) => completions[`${text}@${caret}`] ?? { word: null, suggestions: [] });
  parse.mockImplementation(async (text) => {
    const answer = answers[text];
    if (!answer) throw new Error(`no answer for ${JSON.stringify(text)}`);
    return answer;
  });
  print.mockImplementation(async (expr) => {
    if (expr.type === "ref") return { writable: true, text: `px.${String(expr.field)}`, reason: null };
    return { writable: true, text: "px.rs_rating >= 80", reason: null };
  });
});

function open(value: V3Expr | null, title = value ? "Edit condition 2" : "New condition", example?: string) {
  const onSave = jest.fn();
  const onClose = jest.fn();
  render(
    <V3ConditionDialog
      open
      title={title}
      value={value}
      site="universe.query.where"
      example={example}
      doc={doc}
      sentence="Relative strength rating (percentile 0-100) is at least 80"
      onSave={onSave}
      onClose={onClose}
    />,
  );
  return { onSave, onClose };
}

const textBox = () => screen.getByLabelText("Condition") as HTMLTextAreaElement;
const saveButton = () => screen.getByRole("button", { name: "Save condition" }) as HTMLButtonElement;
const type = (text: string) => fireEvent.change(textBox(), { target: { value: text, selectionStart: text.length } });

describe("the Expression editor dialog edits a version 3 condition as text (ADR 0107 rule 7)", () => {
  test("opening prints the stored node, titled for its row, with its result type and Save off", async () => {
    open(STORED);
    expect(screen.getByRole("dialog", { name: "Edit condition 2" })).toBeTruthy();
    await waitFor(() => expect(textBox().value).toBe("px.rs_rating >= 80"));
    expect(print).toHaveBeenCalledWith(STORED, expect.anything());
    await waitFor(() => expect(screen.getByTestId("condition-result-type")).toHaveTextContent(/^Result: true or false$/));
    // The served sentence, as the Universe rows read it.
    expect(screen.getByTestId("condition-sentence")).toHaveTextContent(/^Reads: Relative strength rating \(percentile 0-100\) is at least 80$/);
    // The opened text is checked once, at the condition's place in this document.
    expect(parse).toHaveBeenCalledTimes(1);
    expect(parse).toHaveBeenCalledWith("px.rs_rating >= 80", "universe.query.where", doc, expect.anything());
    expect(saveButton().disabled).toBe(true);
    expect(screen.getByRole("button", { name: "Cancel" })).toBeTruthy();
  });

  test("a whitespace-only edit parses to the same tree, so Save stays off and nothing is written", async () => {
    const { onSave } = open(STORED);
    await waitFor(() => expect(screen.getByTestId("condition-result-type")).toBeTruthy());
    type("px.rs_rating  >=   80");
    await waitFor(() => expect(parse).toHaveBeenCalledWith("px.rs_rating  >=   80", "universe.query.where", doc, expect.anything()));
    await waitFor(() => expect(screen.getByTestId("condition-result-type")).toHaveTextContent("Result: true or false"));
    expect(saveButton().disabled).toBe(true);
    fireEvent.click(saveButton());
    fireEvent.keyDown(textBox(), { key: "Enter" });
    expect(onSave).not.toHaveBeenCalled();
  });

  test("a text that parses to a different tree with no diagnostics turns Save on and saves that tree", async () => {
    const { onSave } = open(STORED);
    await waitFor(() => expect(screen.getByTestId("condition-result-type")).toBeTruthy());
    type("px.rs_rating >= 85");
    await waitFor(() => expect(saveButton().disabled).toBe(false));
    expect(screen.getByTestId("condition-sentence")).toHaveTextContent(/^Reads: Relative strength rating \(percentile 0-100\) is at least 85$/);
    fireEvent.click(saveButton());
    expect(onSave).toHaveBeenCalledWith({ type: "gte", left: ref("rs_rating"), right: { type: "lit", value: 85 } });
  });

  test("typing is checked once it pauses, and only the last text is asked", async () => {
    jest.useFakeTimers();
    try {
      open(null);
      type("px.rs_rating >");
      type("px.rs_rating >=");
      type("px.rs_rating >= 85");
      expect(screen.getByTestId("condition-checking")).toHaveTextContent(/^Checking…$/);
      act(() => jest.advanceTimersByTime(PARSE_DEBOUNCE_MS - 1));
      expect(parse).not.toHaveBeenCalled();
      await act(async () => {
        jest.advanceTimersByTime(1);
      });
      expect(parse).toHaveBeenCalledTimes(1);
      expect(parse).toHaveBeenCalledWith("px.rs_rating >= 85", "universe.query.where", doc, expect.anything());
    } finally {
      jest.useRealTimers();
    }
  });

  test("diagnostics show beside the text with the part they name; the text stays and Save stays off", async () => {
    open(STORED);
    await waitFor(() => expect(screen.getByTestId("condition-result-type")).toBeTruthy());
    type("rs_rating >= 85");
    const list = await screen.findByTestId("condition-diagnostics");
    // The served message, then only the marked word: nothing else of the text is echoed.
    const item = within(list).getByRole("listitem");
    expect(item.textContent).toBe("rs_rating needs its table name. Write it as px.rs_rating.rs_rating");
    // The span [0, 9) is the bare name.
    expect(within(list).getByTestId("diagnostic-span").textContent).toBe("rs_rating");
    // Ink on the dialog's surface, never amber text on pale yellow.
    expect(list.className).toContain("text-ink");
    expect(list.className).toContain("bg-surface");
    expect(list.className).not.toMatch(/\btext-warn\b|\bbg-warn-soft\b/);
    // The edge and the underline: amber-700 is 5.0:1 on the light surface, amber-400 11.9:1 on the dark.
    expect(list.className.split(" ")).toEqual(expect.arrayContaining(["border-l-amber-700", "dark:border-l-amber-400"]));
    expect(within(list).getByTestId("diagnostic-span").querySelector("mark")!.className.split(" ")).toEqual(
      expect.arrayContaining(["decoration-amber-700", "dark:decoration-amber-400"]),
    );
    expect(textBox().value).toBe("rs_rating >= 85");
    expect(textBox().getAttribute("aria-invalid")).toBe("true");
    expect(saveButton().disabled).toBe(true);
    // Choosing the diagnostic selects its part of the text.
    fireEvent.click(within(list).getByTestId("diagnostic-span"));
    expect([textBox().selectionStart, textBox().selectionEnd]).toEqual([0, 9]);
  });

  test("a diagnostic with an empty span shows its message alone", async () => {
    open(null);
    type("px.rs_rating >= ");
    const list = await screen.findByTestId("condition-diagnostics");
    expect(list.textContent).toBe("The expression ends before it is complete. Finish it, or remove the last operator.");
    expect(within(list).queryByTestId("diagnostic-span")).toBeNull();
    expect(saveButton().disabled).toBe(true);
  });

  test("a condition with no text form opens read-only with its sentence and the reason, and no Save", async () => {
    print.mockResolvedValue({ writable: false, text: null, reason: "This value is not a valid expression, so it opens read-only." });
    const { onClose } = open(STORED);
    const box = await screen.findByTestId("condition-read-only");
    expect(box).toHaveTextContent("This condition can't be edited as text.");
    expect(box).toHaveTextContent("Relative strength rating (percentile 0-100) is at least 80");
    expect(screen.getByTestId("condition-read-only-reason")).toHaveTextContent(
      /^This value is not a valid expression, so it opens read-only\.$/,
    );
    expect(screen.queryByRole("button", { name: "Save condition" })).toBeNull();
    expect(screen.queryByLabelText("Condition")).toBeNull();
    expect(parse).not.toHaveBeenCalled();
    // The footer's Close, and the corner close, both close without asking.
    const [footerClose, cornerClose] = screen.getAllByRole("button", { name: "Close" });
    fireEvent.click(footerClose!);
    fireEvent.click(cornerClose!);
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  test("Cancel and Escape on unchanged text close at once", async () => {
    const { onClose } = open(STORED);
    await waitFor(() => expect(textBox().value).toBe("px.rs_rating >= 80"));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.keyDown(textBox(), { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  test("closing with changed text asks first; Keep editing keeps it, Discard closes", async () => {
    const { onClose, onSave } = open(STORED);
    await waitFor(() => expect(textBox().value).toBe("px.rs_rating >= 80"));
    type("px.rs_rating >= 85");
    fireEvent.keyDown(textBox(), { key: "Escape" });
    const ask = screen.getByRole("alertdialog", { name: "Discard your changes?" });
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(within(ask).getByRole("button", { name: "Keep editing" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(textBox().value).toBe("px.rs_rating >= 85");
    // The text box has the focus again.
    await waitFor(() => expect(document.activeElement).toBe(textBox()));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Discard" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onSave).not.toHaveBeenCalled();
  });

  test("the corner close asks first too when the text changed", async () => {
    const { onClose } = open(STORED);
    await waitFor(() => expect(textBox().value).toBe("px.rs_rating >= 80"));
    type("px.rs_rating >= 85");
    const corner = screen.getAllByRole("button", { name: "Close" }).at(-1)!;
    fireEvent.click(corner);
    expect(screen.getByRole("alertdialog", { name: "Discard your changes?" })).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
  });

  test("a check the server didn't answer says so with Try again, never an empty result", async () => {
    parse.mockRejectedValueOnce(new ExpressionCallError("network", "The server didn't answer"));
    open(STORED);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't check this condition because the server didn't answer. Try again");
    expect(saveButton().disabled).toBe(true);
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getByTestId("condition-result-type")).toHaveTextContent("Result: true or false"));
  });

  test("a condition the server couldn't print says so with Try again", async () => {
    print.mockRejectedValueOnce(new Error("502"));
    open(STORED);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't open this condition as text because the server didn't answer. Try again");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(textBox().value).toBe("px.rs_rating >= 80"));
  });

  test("a new condition opens empty and saves once its text checks clean", async () => {
    const { onSave } = open(null);
    expect(screen.getByRole("dialog", { name: "New condition" })).toBeTruthy();
    expect(textBox().value).toBe("");
    expect(saveButton().disabled).toBe(true);
    expect(print).not.toHaveBeenCalled();
    type("px.rs_rating >= 85");
    await waitFor(() => expect(saveButton().disabled).toBe(false));
    fireEvent.keyDown(textBox(), { key: "Enter" });
    expect(onSave).toHaveBeenCalledWith(CHANGED);
  });

  test("autocomplete offers the served names by title and inserts the served spelling", async () => {
    open(null);
    type("adv20");
    const list = await screen.findByRole("listbox", { name: "Suggestions" });
    expect(complete).toHaveBeenCalledWith("adv20", 5, "universe.query.where", doc, expect.anything());
    const options = within(list).getAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(["Average daily dollar volume, 20 sessions (USD)px.adv20_dollar"]);
    expect(screen.getByTestId("suggestion-meaning").textContent).toBe(ADV20.meaning);
    fireEvent.keyDown(textBox(), { key: "Enter" });
    expect(textBox().value).toBe("px.adv20_dollar");
    // The spelling came with the suggestion: nothing is printed on the side.
    expect(print).not.toHaveBeenCalled();
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  test("the list sits in the dialog's flow with its own scroll height, so its foot is never clipped (#1130)", async () => {
    open(null);
    type("px.rs_r");
    const list = await screen.findByRole("listbox", { name: "Suggestions" });
    expect(list.className.split(" ")).toEqual(expect.arrayContaining(["max-h-48", "overflow-y-auto"]));
    expect(list.className).not.toMatch(/\babsolute\b/);
    expect(within(list).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Relative strength rating (percentile 0-100)px.rs_rating",
      "Relative strength rating, 12 months (percentile 0-100)px.rs_rating_12m",
    ]);
  });

  test("a diagnostic about the word being completed waits while its list is open", async () => {
    open(null);
    type("px.rs_r");
    await screen.findByRole("listbox", { name: "Suggestions" });
    await waitFor(() => expect(parse).toHaveBeenCalledWith("px.rs_r", "universe.query.where", doc, expect.anything()));
    await act(async () => {});
    expect(screen.queryByTestId("condition-diagnostics")).toBeNull();
    // The check line says what to do next, never a blank line with Save off.
    expect(screen.getByTestId("condition-picking").textContent).toBe("Pick a name from the list, or keep typing.");
    expect(saveButton().disabled).toBe(true);
    // Escape closes the list; the word is what was typed, so its diagnostic shows.
    fireEvent.keyDown(textBox(), { key: "Escape" });
    expect(screen.getByTestId("condition-diagnostics").textContent).toBe(
      "There is no field called rs_r. Check the spelling.px.rs_r",
    );
    expect(screen.queryByTestId("condition-picking")).toBeNull();
  });

  test("an older list answering after newer typing is never shown", async () => {
    let late!: (answer: CompletedExpression) => void;
    complete.mockImplementation((text) =>
      text === "adv20" ? new Promise((resolve) => (late = resolve)) : Promise.resolve({ word: null, suggestions: [] }),
    );
    open(null);
    type("adv20");
    await waitFor(() => expect(complete).toHaveBeenCalledWith("adv20", 5, "universe.query.where", doc, expect.anything()));
    type("adv20 > 1");
    await act(async () => late({ word: [0, 5], suggestions: [ADV20] }));
    expect(screen.queryByRole("listbox")).toBeNull();
  });
  test("if the opened text's check fails, the failure and Try again stay up after editing, and Try again turns Save on", async () => {
    parse.mockRejectedValueOnce(new Error("502"));
    const { onSave } = open(STORED);
    await screen.findByRole("alert");
    type("px.rs_rating >= 85");
    await waitFor(() => expect(parse).toHaveBeenCalledWith("px.rs_rating >= 85", "universe.query.where", doc, expect.anything()));
    // The edited text checks clean, but without the opened tree Save can't compare, so the failure stays.
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't check this condition because the server didn't answer. Try again");
    expect(saveButton().disabled).toBe(true);
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(saveButton().disabled).toBe(false));
    expect(textBox().value).toBe("px.rs_rating >= 85");
    // Try again asks for the opened text's check only; the edited text is not asked again.
    expect(parse.mock.calls.map(([text]) => text)).toEqual(["px.rs_rating >= 80", "px.rs_rating >= 85", "px.rs_rating >= 80"]);
    fireEvent.click(saveButton());
    expect(onSave).toHaveBeenCalledWith(CHANGED);
  });

  test("an answer with no tree and nothing said says the check came back empty, never an empty area", async () => {
    parse.mockImplementation(async () => ({ tree: null, result_type: null, diagnostics: [], sentence: null }));
    open(null);
    type("px.rs_rating >= 85");
    const alert = await screen.findByTestId("condition-check-failed");
    expect(alert.textContent).toBe("Couldn't check this condition because the check came back empty. Try again");
    expect(screen.queryByTestId("condition-result-type")).toBeNull();
    expect(saveButton().disabled).toBe(true);
  });

  test("a malformed answer says the check came back empty with Try again, never a stuck Checking…", async () => {
    // expressionText turns an answer like {} into this failure.
    parse.mockRejectedValueOnce(new ExpressionCallError("empty", "The server returned no answer"));
    open(null);
    type("px.rs_rating >= 85");
    const alert = await screen.findByTestId("condition-check-failed");
    expect(alert.textContent).toBe("Couldn't check this condition because the check came back empty. Try again");
    expect(screen.queryByTestId("condition-checking")).toBeNull();
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(saveButton().disabled).toBe(false));
  });

  test("a GraphQL error says the server returned an error, with Try again", async () => {
    parse.mockRejectedValueOnce(new ExpressionCallError("server_error", "Not allowed"));
    open(STORED);
    const alert = await screen.findByTestId("condition-check-failed");
    expect(alert.textContent).toBe("Couldn't check this condition because the server returned an error. Try again");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getByTestId("condition-result-type")).toHaveTextContent("Result: true or false"));
  });

  test("the empty text box shows the example its caller gives for the site, and none without one", () => {
    open(null, "New condition", "px.close >= 10");
    expect(textBox().getAttribute("placeholder")).toBe("For example: px.close >= 10");
    cleanup();
    open(null);
    expect(textBox().hasAttribute("placeholder")).toBe(false);
  });

  test("Cancel, Save and the corner close carry the 44px target classes", async () => {
    open(null);
    for (const name of ["Cancel", "Save condition"]) {
      expect(screen.getByRole("button", { name }).className.split(" ")).toContain("min-h-11");
    }
    // The corner close is the dialog's last child; every dialog's is 44px square.
    const corner = screen.getAllByRole("button", { name: "Close" }).at(-1)!;
    expect(corner.parentElement!.lastElementChild).toBe(corner);
    // The shared button in the shared place: this dialog moves nothing (#1402).
    expect(corner).toHaveClass("right-0.5", "top-0.5", "h-11", "w-11");
    expect(corner.parentElement!.className).not.toContain("last-child");
  });

  test("a new object for the same stored condition keeps what was typed", async () => {
    const props = {
      open: true,
      title: "Edit condition 2",
      site: "universe.query.where",
      doc,
      onSave: jest.fn(),
      onClose: jest.fn(),
    };
    const { rerender } = render(<V3ConditionDialog {...props} value={STORED} />);
    await waitFor(() => expect(textBox().value).toBe("px.rs_rating >= 80"));
    type("px.rs_rating >= 85");
    rerender(<V3ConditionDialog {...props} value={structuredClone(STORED)} />);
    await act(async () => {});
    expect(textBox().value).toBe("px.rs_rating >= 85");
    expect(print).toHaveBeenCalledTimes(1);
  });

  test("a suggestion the server didn't spell says so with Try again and leaves the text", async () => {
    complete.mockResolvedValueOnce({ word: [0, 5], suggestions: [{ ...ADV20, text: null as unknown as string }] });
    open(null);
    type("adv20");
    await screen.findByRole("listbox", { name: "Suggestions" });
    fireEvent.keyDown(textBox(), { key: "Enter" });
    const alert = screen.getByTestId("condition-insert-failed");
    expect(alert.textContent).toBe("Couldn't add that field because the server didn't say how to write it. Try again");
    expect(textBox().value).toBe("adv20");
    // Try again asks again; this time the name comes spelled and goes in.
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(textBox().value).toBe("px.adv20_dollar"));
    expect(screen.queryByTestId("condition-insert-failed")).toBeNull();
  });

  test("Try again answering after the caret moved adds nothing, and a second Try again stops the first", async () => {
    const unspelled = { word: [0, 5] as [number, number], suggestions: [{ ...ADV20, text: null as unknown as string }] };
    complete.mockResolvedValueOnce(unspelled);
    open(null);
    type("adv20");
    await screen.findByRole("listbox", { name: "Suggestions" });
    fireEvent.keyDown(textBox(), { key: "Enter" });
    const late: Array<(answer: CompletedExpression) => void> = [];
    const signals: AbortSignal[] = [];
    complete.mockImplementation((_text, _caret, _site, _doc, signal) => {
      signals.push(signal!);
      return new Promise((resolve) => late.push(resolve));
    });
    const retry = () => within(screen.getByTestId("condition-insert-failed")).getByRole("button", { name: "Try again" });
    fireEvent.click(retry());
    fireEvent.click(retry());
    expect(signals.map((signal) => signal.aborted)).toEqual([true, false]);
    // The caret moves to the start of the word before the answer comes.
    textBox().setSelectionRange(0, 0);
    fireEvent.select(textBox());
    await act(async () => late[1]!({ word: [0, 5], suggestions: [ADV20] }));
    expect(textBox().value).toBe("adv20");
  });

  test("an older check answering after a newer one is ignored", async () => {
    let lateAnswer!: (result: ParsedExpression) => void;
    parse.mockImplementation((text) =>
      text === "px.rs_rating >= "
        ? new Promise((resolve) => (lateAnswer = resolve))
        : Promise.resolve(answers[text]),
    );
    open(null);
    type("px.rs_rating >= ");
    await waitFor(() => expect(parse).toHaveBeenCalledWith("px.rs_rating >= ", "universe.query.where", doc, expect.anything()));
    type("px.rs_rating >= 85");
    await waitFor(() => expect(saveButton().disabled).toBe(false));
    await act(async () => lateAnswer(answers["px.rs_rating >= "]));
    expect(screen.queryByTestId("condition-diagnostics")).toBeNull();
    expect(screen.getByTestId("condition-result-type")).toHaveTextContent("Result: true or false");
    expect(saveButton().disabled).toBe(false);
  });

  test("a click outside the dialog goes through the same close: unchanged closes, changed asks", async () => {
    const { onClose } = open(STORED);
    await waitFor(() => expect(textBox().value).toBe("px.rs_rating >= 80"));
    type("px.rs_rating >= 85");
    await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
    fireEvent.pointerDown(document.body);
    expect(screen.getByRole("alertdialog", { name: "Discard your changes?" })).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
    type("px.rs_rating >= 80");
    fireEvent.pointerDown(document.body);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("diagnostic messages", () => {
  test("back-quoted names are set in code type without their quotes", () => {
    const { container } = render(<DiagnosticMessage message="`rs_r` is not a field. Did you mean `px.rs_rating`?" />);
    expect(container.textContent).toBe("rs_r is not a field. Did you mean px.rs_rating?");
    expect([...container.querySelectorAll("code")].map((c) => c.textContent)).toEqual(["rs_r", "px.rs_rating"]);
  });
});

describe("the highlighted name's meaning and the dialog's foot (#1436)", () => {
  const CLOSE: ServedSuggestion = { text: "px.close", ns: "row", name: "close", title: "Close (price)", meaning: "The session's last price, adjusted for splits." };
  const NAMES: ServedSuggestion[] = [ADV20, CLOSE, ...RS_SUGGESTIONS];
  const meaning = () => screen.queryByTestId("suggestion-meaning");

  beforeEach(() => {
    complete.mockResolvedValue({ word: [0, 5], suggestions: NAMES });
  });
  const list = () => screen.findByRole("listbox", { name: "Suggestions" });

  test("the meaning is whole in its own box right under the list, never inside what scrolls", async () => {
    open(null);
    type("adv20");
    const names = await list();
    expect(names).not.toContainElement(meaning());
    expect(names.nextElementSibling).toBe(meaning());
    expect(meaning()!.textContent).toBe(ADV20.meaning);
    expect(meaning()!.className).not.toMatch(/overflow|max-h|truncate|line-clamp/);
    // About four names tall while a meaning shows.
    expect(names.className.split(" ")).toEqual(expect.arrayContaining(["max-h-28", "overflow-y-auto"]));
  });

  test("the arrow keys change it with the highlight, and keep the highlighted name in view", async () => {
    const seen: Array<string | null> = [];
    const before = HTMLElement.prototype.scrollIntoView;
    HTMLElement.prototype.scrollIntoView = function (this: HTMLElement) {
      seen.push(this.textContent);
    };
    try {
      open(null);
      type("adv20");
      await list();
      seen.length = 0;
      fireEvent.keyDown(textBox(), { key: "ArrowDown" });
      expect(meaning()!.textContent).toBe(CLOSE.meaning);
      expect(seen).toEqual(["Close (price)px.close"]);
      fireEvent.keyDown(textBox(), { key: "ArrowDown" });
      // This name has no meaning: no box, and the list has its full height.
      expect(meaning()).toBeNull();
      expect((await list()).className.split(" ")).toContain("max-h-48");
      fireEvent.keyDown(textBox(), { key: "ArrowUp" });
      expect(meaning()!.textContent).toBe(CLOSE.meaning);
    } finally {
      HTMLElement.prototype.scrollIntoView = before;
    }
  });

  test("the body scrolls; Cancel and Save condition are outside it", async () => {
    open(null);
    type("adv20");
    const body = screen.getByTestId("condition-body");
    expect(body.className.split(" ")).toEqual(expect.arrayContaining(["min-h-0", "overflow-y-auto"]));
    expect(body).toContainElement(await list());
    expect(body).not.toContainElement(screen.getByRole("button", { name: "Cancel" }));
    expect(body).not.toContainElement(saveButton());
    expect(screen.getByTestId("v3-condition-dialog").className.split(" ")).toEqual(expect.arrayContaining(["flex", "flex-col", "overflow-hidden"]));
  });
});

test("with the button that opened the dialog gone, the strategy's name has focus (#1412)", async () => {
  function Host() {
    const [isOpen, setOpen] = useState(false);
    return (
      <>
        <input data-focus-home="page" aria-label="Name of this strategy" />
        {isOpen ? null : <button key={String(isOpen)} type="button" onClick={() => setOpen(true)}>Edit</button>}
        <V3ConditionDialog open={isOpen} title="New condition" value={null} site="universe.query.where" doc={doc} sentence={null} onSave={() => undefined} onClose={() => setOpen(false)} />
      </>
    );
  }
  render(<Host />);
  fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(screen.getByRole("textbox", { name: "Name of this strategy" })).toHaveFocus());
});
