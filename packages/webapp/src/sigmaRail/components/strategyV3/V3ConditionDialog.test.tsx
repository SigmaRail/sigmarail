import { readFileSync } from "fs";
import { join } from "path";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { parseExpression, printExpression, type ParsedExpression } from "../../api/expressionText";
import { PARSE_DEBOUNCE_MS, spanExcerpt, suggestionsFor, tokenAt, V3ConditionDialog } from "./V3ConditionDialog";
import { documentForEditing, type V3Authoring, type V3Document, type V3Expr } from "./v3Document";

// The server is the only thing mocked: its answers are the Spec's own for these texts
// (sigmarail_spec.lang.text on the trend-template-breakout example).
jest.mock("../../api/expressionText", () => ({
  ...jest.requireActual("../../api/expressionText"),
  parseExpression: jest.fn(),
  printExpression: jest.fn(),
}));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const read = <T,>(path: string): T => JSON.parse(readFileSync(path, "utf-8")) as T;
const authoring = read<V3Authoring>(join(SPEC, "tests/fixtures/editing/authoring.json"));
const doc = documentForEditing(read<V3Document>(join(SPEC, "examples/v3/trend-template-breakout.json")));

const ref = (field: string): V3Expr => ({ type: "ref", ns: "row", field });
const STORED: V3Expr = { type: "gte", left: ref("rs_rating"), right: { type: "lit", value: 80 } };
// The same tree as the server dumps it, keys in another order.
const STORED_PARSED: V3Expr = { left: ref("rs_rating"), right: { type: "lit", value: 80 }, type: "gte" };
const CHANGED: V3Expr = { type: "gte", left: ref("rs_rating"), right: { type: "lit", value: 85 } };

const answers: Record<string, ParsedExpression> = {
  "px.rs_rating >= 80": { tree: STORED_PARSED, result_type: "bool", diagnostics: [] },
  "px.rs_rating  >=   80": { tree: STORED_PARSED, result_type: "bool", diagnostics: [] },
  "px.rs_rating >= 85": { tree: CHANGED, result_type: "bool", diagnostics: [] },
  "px.rs_rating >= ": {
    tree: null,
    result_type: null,
    diagnostics: [
      {
        code: "incomplete",
        path: "$",
        message: "The expression ends before it is complete. Finish it, or remove the last operator.",
        span: [16, 16],
      },
    ],
  },
  "rt.rs_rating >= 85": {
    tree: null,
    result_type: null,
    diagnostics: [{ code: "wrong_prefix", path: "$", message: "`rs_rating` is `px.rs_rating`.", span: [0, 12] }],
  },
  "px.adv20_dollar": { tree: ref("adv20_dollar"), result_type: "number", diagnostics: [] },
};

const parse = jest.mocked(parseExpression);
const print = jest.mocked(printExpression);

beforeEach(() => {
  parse.mockReset();
  print.mockReset();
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

function open(value: V3Expr | null, title = value ? "Edit condition 2" : "New condition") {
  const onSave = jest.fn();
  const onClose = jest.fn();
  render(
    <V3ConditionDialog
      open
      title={title}
      value={value}
      site="universe.query.where"
      doc={doc}
      authoring={authoring}
      namespaces={["row", "param", "def"]}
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
    type("rt.rs_rating >= 85");
    const list = await screen.findByTestId("condition-diagnostics");
    expect(within(list).getByRole("listitem")).toHaveTextContent("`rs_rating` is `px.rs_rating`.");
    // The span [0, 12) is the prefixed field.
    expect(within(list).getByTestId("diagnostic-span").querySelector("mark")!.textContent).toBe("rt.rs_rating");
    expect(textBox().value).toBe("rt.rs_rating >= 85");
    expect(textBox().getAttribute("aria-invalid")).toBe("true");
    expect(saveButton().disabled).toBe(true);
    // Choosing the diagnostic selects its part of the text.
    fireEvent.click(within(list).getByTestId("diagnostic-span"));
    expect([textBox().selectionStart, textBox().selectionEnd]).toEqual([0, 12]);
  });

  test("an empty span marks the place where the text stops", async () => {
    open(null);
    type("px.rs_rating >= ");
    const list = await screen.findByTestId("condition-diagnostics");
    expect(list).toHaveTextContent("The expression ends before it is complete. Finish it, or remove the last operator.");
    expect(within(list).getByTestId("diagnostic-span").querySelector("mark")!.textContent).toBe("‸");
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

  test("a check the server didn't answer says so with Retry, never an empty result", async () => {
    parse.mockRejectedValueOnce(new Error("502"));
    open(STORED);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't check this condition because the server didn't answer. Retry");
    expect(saveButton().disabled).toBe(true);
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.getByTestId("condition-result-type")).toHaveTextContent("Result: true or false"));
  });

  test("a condition the server couldn't print says so with Retry", async () => {
    print.mockRejectedValueOnce(new Error("502"));
    open(STORED);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't open this condition as text because the server didn't answer. Retry");
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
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

  test("autocomplete offers served fields by title and inserts the server's spelling", async () => {
    open(null);
    type("adv20");
    const list = screen.getByRole("listbox", { name: "Suggestions" });
    const options = within(list).getAllByRole("option");
    expect(options[0]).toHaveTextContent("adv20_dollar");
    fireEvent.keyDown(textBox(), { key: "Enter" });
    await waitFor(() => expect(textBox().value).toBe("px.adv20_dollar"));
    expect(print).toHaveBeenCalledWith({ type: "ref", ns: "row", field: "adv20_dollar" });
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  test("if the opened text's check fails, the failure and Retry stay up after editing, and Retry turns Save on", async () => {
    parse.mockRejectedValueOnce(new Error("502"));
    const { onSave } = open(STORED);
    await screen.findByRole("alert");
    type("px.rs_rating >= 85");
    await waitFor(() => expect(parse).toHaveBeenCalledWith("px.rs_rating >= 85", "universe.query.where", doc, expect.anything()));
    // The edited text checks clean, but without the opened tree Save can't compare, so the failure stays.
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't check this condition because the server didn't answer. Retry");
    expect(saveButton().disabled).toBe(true);
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(saveButton().disabled).toBe(false));
    expect(textBox().value).toBe("px.rs_rating >= 85");
    // Retry asks for the opened text's check only; the edited text is not asked again.
    expect(parse.mock.calls.map(([text]) => text)).toEqual(["px.rs_rating >= 80", "px.rs_rating >= 85", "px.rs_rating >= 80"]);
    fireEvent.click(saveButton());
    expect(onSave).toHaveBeenCalledWith(CHANGED);
  });

  test("an answer with no tree and nothing said says the check failed, never an empty area", async () => {
    parse.mockImplementation(async () => ({ tree: null, result_type: null, diagnostics: [] }));
    open(null);
    type("px.rs_rating >= 85");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't check this condition because the server didn't answer. Retry");
    expect(screen.queryByTestId("condition-result-type")).toBeNull();
    expect(saveButton().disabled).toBe(true);
  });

  test("a new object for the same stored condition keeps what was typed", async () => {
    const props = {
      open: true,
      title: "Edit condition 2",
      site: "universe.query.where",
      doc,
      authoring,
      namespaces: ["row"],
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

  test("typing while a suggestion's spelling is fetched keeps the typing and drops the suggestion", async () => {
    let answer!: (printed: { writable: boolean; text: string; reason: null }) => void;
    print.mockImplementation(() => new Promise((resolve) => (answer = resolve)));
    open(null);
    type("adv20");
    fireEvent.keyDown(textBox(), { key: "Enter" });
    expect(print).toHaveBeenCalledWith({ type: "ref", ns: "row", field: "adv20_dollar" });
    type("adv20_d");
    await act(async () => answer({ writable: true, text: "px.adv20_dollar", reason: null }));
    expect(textBox().value).toBe("adv20_d");
  });

  test("a suggestion the server couldn't spell says so with Retry and leaves the text", async () => {
    print.mockRejectedValueOnce(new Error("502"));
    open(null);
    type("adv20");
    fireEvent.keyDown(textBox(), { key: "Enter" });
    const alert = await screen.findByTestId("condition-insert-failed");
    expect(alert).toHaveTextContent("Couldn't check this condition because the server didn't answer. Retry");
    expect(textBox().value).toBe("adv20");
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(textBox().value).toBe("px.adv20_dollar"));
    expect(screen.queryByTestId("condition-insert-failed")).toBeNull();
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

describe("autocomplete words", () => {
  test("the word at the caret, and none inside a string or a number", () => {
    expect(tokenAt("px.rs_rating >= par", 19)).toEqual({ word: "par", start: 16, end: 19 });
    expect(tokenAt("px.rs_r", 7)).toEqual({ word: "px.rs_r", start: 0, end: 7 });
    expect(tokenAt('px.sector == "Tech', 18)).toBeNull();
    expect(tokenAt("x >= 1.5", 8)).toBeNull();
  });

  test("param. and def. offer the document's own; a table prefix searches row fields", () => {
    const ns = ["row", "param", "def"];
    expect(suggestionsFor("param.", authoring, doc, ns).map((s) => s.name)).toEqual(["param.risk_pct", "param.stop_atr", "param.max_names"]);
    expect(suggestionsFor("def.", authoring, doc, ns).map((s) => s.name)).toEqual(["def.stop_distance"]);
    const rows = suggestionsFor("px.rs_rating_1", authoring, doc, ns);
    expect(rows.map((s) => s.name)).toEqual(["rs_rating_12m", "rs_rating_1m"]);
    expect(rows[0]!.label).toBe("Relative strength rating, 12 months (percentile 0-100)");
    expect(rows[0]!.insert).toEqual({ rowField: "rs_rating_12m" });
    // A namespace the place can't read is never offered.
    expect(suggestionsFor("param.", authoring, doc, ["row"])).toEqual([]);
  });

  test("an excerpt shows the diagnosed part with a little text around it", () => {
    const { container } = render(<span>{spanExcerpt("px.rs_rating >= 80 and rt.close > 1", [23, 31])}</span>);
    expect(container.textContent).toBe("…ating >= 80 and rt.close > 1");
    expect(container.querySelector("mark")!.textContent).toBe("rt.close");
  });
});
