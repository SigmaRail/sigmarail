import { EDIT_TOOL, TRIAL_TOOL, onlyPanelTools, type PanelHost, type ToolAnswer } from "./panelHost";
import {
  alterable,
  canSave,
  emptied,
  fieldFault,
  noSave,
  open,
  saveNeverRead,
  saveOff,
  saveUnread,
  problemLists,
  proposedText,
  readsAsPercent,
  report,
  requirementsNotMet,
  step,
  strategyName,
  tickedLines,
  type PanelEvent,
  type PanelState,
} from "./panelModel";
import {
  SAMPLE_DEPENDENCY_MESSAGE,
  SAMPLE_EXIT_PROBLEM,
  SAMPLE_HASH,
  SAMPLE_LIMIT_PROBLEM,
  SAMPLE_NEWER_HASH,
  SAMPLE_OPERATIONS as OPS,
  SAMPLE_PROPOSAL_MESSAGE,
  SAMPLE_VALUE_MESSAGE,
  SAMPLE_REQUEST,
  sampleTrial,
} from "./samples";
import { asPercent, inFormOf, plainValue, type EditOperation, type TrialOk } from "./trialAnswer";

const answer = (value: unknown): ToolAnswer => ({ kind: "answer", value });
const sentOps = (state: PanelState) => state.pending!.args.operations as EditOperation[];
/** Answers the pending trial with the sample trial of exactly what was sent. */
const answerTrial = (state: PanelState) =>
  step(state, { type: "answered", seq: state.pending!.seq, answer: answer(sampleTrial(sentOps(state), state.pending!.args.expectedHash as string)) });
const opened = () => answerTrial(open(SAMPLE_REQUEST));
const CONFLICT = { ok: false, code: "conflict", message: "changed", currentHash: SAMPLE_NEWER_HASH };

describe("opening", () => {
  it("asks for one trial of the whole proposal on the hash it was given, and nothing else", () => {
    const state = open(SAMPLE_REQUEST);
    expect(state.phase).toBe("loading");
    expect(state.pending).toEqual({
      kind: "trial",
      seq: 1,
      tool: TRIAL_TOOL,
      args: { tenantContext: "sample-workspace", irId: "sample-strategy", expectedHash: SAMPLE_HASH, operations: OPS },
      sent: [0, 1, 2, 3, 4, 5, 6],
    });
  });

  it("tries a never-saved document without a strategy or a hash", () => {
    const document = { name: "Draft" };
    const state = open({ ...SAMPLE_REQUEST, irId: null, expectedHash: null, document });
    expect(state.pending!.args).toEqual({ tenantContext: "sample-workspace", document, operations: OPS });
  });

  it("gives each change a checkbox, and one checkbox to the two changes one operation makes", () => {
    const state = opened();
    expect(state.units).toEqual([
      { id: "u0", operations: [0] },
      { id: "u1", operations: [1] },
      { id: "u2", operations: [2] },
      { id: "u3", operations: [3] },
      { id: "u4", operations: [4] },
      { id: "u5", operations: [5] },
      { id: "u6", operations: [6] },
    ]);
    expect(state.lines.map((line) => [line.unit, line.change.item])).toEqual([
      ["u0", "schedule"],
      ["u1", "alpha.rule.buy-above-average"],
      ["u2", "alpha.rule.add-on-strength"],
      ["u3", "alpha.rule.exit-20"],
      ["u4", "portfolio.allocation.max_weight"],
      ["u5", "defs.avg50"],
      ["u5", "risk.rule.trend-stop"],
      ["u6", "execution.order"],
    ]);
    expect(tickedLines(state)).toBe(8);
    expect(strategyName(state)).toBe("Momentum 20");
    expect(canSave(state)).toBe(true);
  });

  it("joins two operations that make one change, and keeps an operation no change lists", () => {
    const operations = [{ op: "a" }, { op: "b" }, { op: "c" }, { op: "d" }];
    const first = open({ ...SAMPLE_REQUEST, operations });
    const state = step(first, {
      type: "answered",
      seq: 1,
      answer: answer({
        ok: true, saved: false, name: "N", base_hash: SAMPLE_HASH, after_hash: "h", operations,
        changes: [
          { item: "alpha.rule.x", change: "changed", operation_indexes: [0, 2] },
          { item: "name", change: "changed", operation_indexes: [3] },
        ],
      }),
    });
    expect(state.units).toEqual([{ id: "u0", operations: [0, 2] }, { id: "u3", operations: [3] }]);
    const without = step(state, { type: "toggle", unit: "u0" });
    expect(sentOps(without)).toEqual([{ op: "b" }, { op: "d" }]);
  });

  it("gives every line one shared checkbox when the answer doesn't say which operation makes which change", () => {
    const first = open(SAMPLE_REQUEST);
    const tried = sampleTrial(OPS);
    if (!tried.ok) throw new Error("sample");
    const changes = tried.changes.map(({ operation_indexes: _, ...change }) => change);
    const state = step(first, { type: "answered", seq: 1, answer: answer({ ...tried, changes }) });
    expect(state.units).toEqual([{ id: "all", operations: [0, 1, 2, 3, 4, 5, 6] }]);
    expect(state.lines.map((line) => line.unit)).toEqual(["all", "all", "all", "all", "all", "all", "all", "all"]);
    const none = step(state, { type: "toggle", unit: "all" });
    expect(none.pending).toBeNull();
    expect(canSave(none)).toBe(false);
  });

  it("tries again on the current version when the strategy changed before the panel was opened", () => {
    const state = step(open(SAMPLE_REQUEST), { type: "answered", seq: 1, answer: answer(CONFLICT) });
    expect(state.movedOn).toBe(true);
    expect(state.pending!.seq).toBe(2);
    expect(state.pending!.args.expectedHash).toBe(SAMPLE_NEWER_HASH);
    expect(sentOps(state)).toEqual(OPS);
  });

  it("drops an answer to a call that a newer one replaced", () => {
    const state = step(opened(), { type: "toggle", unit: "u3" });
    expect(step(state, { type: "answered", seq: state.pending!.seq - 1, answer: answer(sampleTrial(OPS)) })).toBe(state);
  });
});

describe("unticking and altering", () => {
  it("leaves out the unticked change's operations, tries the rest, and keeps its line in place", () => {
    const trying = step(opened(), { type: "toggle", unit: "u3" });
    expect(trying.phase).toBe("trying");
    expect(trying.pending!.sent).toEqual([0, 1, 2, 4, 5, 6]);
    expect(sentOps(trying)).toEqual([OPS[0], OPS[1], OPS[2], OPS[4], OPS[5], OPS[6]]);
    expect(canSave(trying)).toBe(false);
    const state = answerTrial(trying);
    expect(state.lines.map((line) => line.change.item)).toEqual([
      "schedule", "alpha.rule.buy-above-average", "alpha.rule.add-on-strength", "alpha.rule.exit-20",
      "portfolio.allocation.max_weight", "defs.avg50", "risk.rule.trend-stop", "execution.order",
    ]);
    expect(tickedLines(state)).toBe(7);
    expect(state.tried!.answer.checks_after!.diagnostics).toEqual([SAMPLE_EXIT_PROBLEM]);
    expect(canSave(state)).toBe(true);
  });

  it("shows the server's refusal at the change it names, counted in the list that trial sent", () => {
    const trying = step(opened(), { type: "toggle", unit: "u1" });
    expect(trying.pending!.sent).toEqual([0, 2, 3, 4, 5, 6]);
    const state = answerTrial(trying);
    // The refusal's index is 1 in the sent list, which is position 2 in the proposal.
    expect(state.problem).toEqual({ kind: "lineRefused", operation: 2, cause: "untick", message: SAMPLE_DEPENDENCY_MESSAGE });
    expect(state.unticked).toEqual(["u1"]);
    expect(canSave(state)).toBe(false);
    const cleared = answerTrial(step(state, { type: "toggle", unit: "u1" }));
    expect(cleared.problem).toBeNull();
    expect(canSave(cleared)).toBe(true);
  });

  it("does not try or save anything when no change is ticked", () => {
    let state = opened();
    for (const unit of ["u0", "u2", "u1", "u3", "u4", "u5"]) state = answerOrKeep(step(state, { type: "toggle", unit }));
    const none = step(state, { type: "toggle", unit: "u6" });
    expect(none.pending).toBeNull();
    expect(none.phase).toBe("ready");
    expect(tickedLines(none)).toBe(0);
    expect(canSave(none)).toBe(false);
    expect(step(none, { type: "save" })).toBe(none);
    expect(report(none).tickedOperations).toEqual([]);
  });

  it("offers a field only where one operation sets one number or text", () => {
    const state = opened();
    expect(state.lines.map((line) => alterable(state, line))).toEqual([null, null, null, null, 4, null, null, null]);
  });

  it("reads a percent of equity as a percent and sends the typed percent back as a fraction", () => {
    const state = opened();
    expect([readsAsPercent(state, 4), proposedText(state, 4)]).toEqual([true, "8"]);
    const trying = step(state, { type: "alter", operation: 4, text: "7" });
    // 7 goes back as 0.07, not as 7 / 100 worked out in floating point from 0.07 * 100.
    expect(sentOps(trying)[4]).toEqual({ op: "set_allocation", field: "max_weight", value: 0.07 });
    const tried = answerTrial(trying);
    expect(tried.lines[4]!.change.after).toBe(0.07);
    expect(asPercent(0.07)).toBe(7);
    expect([asPercent(0.08), asPercent(0.085), asPercent(0.29), asPercent(0.1)]).toEqual([8, 8.5, 29, 10]);
    const half = step(tried, { type: "alter", operation: 4, text: "8.5" });
    expect(sentOps(half)[4]!.value).toBe(0.085);
    const same = step(tried, { type: "alter", operation: 4, text: " 8 " });
    expect(sentOps(same)[4]).toEqual(OPS[4]);
    expect(same.altered).toEqual({});
    const undone = step(tried, { type: "undo", operation: 4 });
    expect(sentOps(undone)[4]).toEqual(OPS[4]);
  });

  it("sends a value back in the form the proposal had it, and converts nothing without the percent hint", () => {
    expect(plainValue({ type: "lit", value: 0.08 })).toBe(0.08);
    expect(plainValue({ every: "week" })).toBeUndefined();
    expect(inFormOf({ type: "lit", value: 0.08 }, 0.07)).toEqual({ type: "lit", value: 0.07 });
    expect(inFormOf(0.08, 0.07)).toBe(0.07);
    // The same answer without the hint: the field holds the stored number and sends what is typed.
    const first = open(SAMPLE_REQUEST);
    const tried = sampleTrial(OPS);
    if (!tried.ok) throw new Error("sample");
    const changes = tried.changes.map((change) => ({ ...change, display: null }));
    const state = step(first, { type: "answered", seq: 1, answer: answer({ ...tried, changes }) });
    expect([readsAsPercent(state, 4), proposedText(state, 4)]).toEqual([false, "0.08"]);
    expect(sentOps(step(state, { type: "alter", operation: 4, text: "0.07" }))[4]!.value).toBe(0.07);
  });

  it("shows a refusal after an altered value beside the altered change", () => {
    const state = answerTrial(step(opened(), { type: "alter", operation: 4, text: "250" }));
    expect(state.problem).toEqual({ kind: "lineRefused", operation: 4, cause: "alter", message: SAMPLE_VALUE_MESSAGE });
    expect(canSave(state)).toBe(false);
    expect(answerTrial(step(state, { type: "undo", operation: 4 })).problem).toBeNull();
  });

  it("treats text that is not a number in a number's field as nothing to send", () => {
    const state = step(opened(), { type: "alter", operation: 4, text: "eight" });
    expect(state.pending).toBeNull();
    expect(emptied(state)).toEqual([4]);
  });

  it("tries nothing and fills nothing in for an emptied field", () => {
    const state = step(opened(), { type: "alter", operation: 4, text: " " });
    expect(state.pending).toBeNull();
    expect(emptied(state)).toEqual([4]);
    expect(canSave(state)).toBe(false);
    expect(step(state, { type: "save" })).toBe(state);
  });
});

function answerOrKeep(state: PanelState): PanelState {
  if (!state.pending) return state;
  const next = answerTrial(state);
  return next;
}

describe("a trial refused as a whole", () => {
  const refuse = (state: PanelState, value: unknown) => step(state, { type: "answered", seq: state.pending!.seq, answer: answer(value) });
  const INVALID = { ok: false, code: "invalid_edit", message: SAMPLE_PROPOSAL_MESSAGE, index: 3 };

  it("reads a first trial's refused operation as a proposal that can't be made, not as a line's refusal", () => {
    const state = refuse(open(SAMPLE_REQUEST), INVALID);
    expect(state.problem).toEqual({ kind: "trialRefused", why: "firstTrial", message: SAMPLE_PROPOSAL_MESSAGE });
    expect(state.lines).toEqual([]);
    expect(step(state, { type: "tryAgain" })).toBe(state);
  });

  it("reads the same refusal after the strategy changed as a change that no longer fits", () => {
    const moved = refuse(open(SAMPLE_REQUEST), CONFLICT);
    expect(refuse(moved, INVALID).problem).toEqual({ kind: "trialRefused", why: "noLongerFits", message: SAMPLE_PROPOSAL_MESSAGE });
  });

  it("names the reason by the refusal's code", () => {
    const why = (code: string) => {
      const problem = refuse(open(SAMPLE_REQUEST), { ok: false, code, message: "m" }).problem;
      return problem?.kind === "trialRefused" ? problem.why : problem?.kind;
    };
    expect(["strategy_shared_read_only", "legacy_read_only", "not_found", "hash_required", "invalid_request"].map(why)).toEqual([
      "shared", "legacy", "notFound", "other", "other",
    ]);
  });

  it("keeps a request error's sentence and lets the person try again", () => {
    const first = open(SAMPLE_REQUEST);
    const state = step(first, { type: "answered", seq: 1, answer: { kind: "error", message: "Seeing is off." } });
    expect(state.problem).toEqual({ kind: "trialRefused", why: "request", message: "Seeing is off." });
    const again = step(state, { type: "tryAgain" });
    expect([again.pending!.tool, again.pending!.seq, again.phase]).toEqual([TRIAL_TOOL, 2, "loading"]);
    expect(sentOps(again)).toEqual(OPS);
  });
});

describe("saving", () => {
  it("sends exactly the last answered trial's operations and hash to the edit, only on Save", () => {
    const state = answerTrial(step(opened(), { type: "toggle", unit: "u3" }));
    const saving = step(state, { type: "save" });
    expect(saving.phase).toBe("saving");
    expect(saving.pending).toEqual({
      kind: "save",
      seq: 3,
      tool: EDIT_TOOL,
      args: {
        tenantContext: "sample-workspace",
        irId: "sample-strategy",
        expectedHash: SAMPLE_HASH,
        operations: [OPS[0], OPS[1], OPS[2], OPS[4], OPS[5], OPS[6]],
      },
      sent: [0, 1, 2, 4, 5, 6],
    });
    const saved = step(saving, { type: "answered", seq: 3, answer: answer({ ok: true, irContentHash: "stored" }) });
    expect(saved.phase).toBe("saved");
    expect(saved.saved).toEqual({ count: 7, unticked: 1, hash: "stored", changedAfter: false });
    expect(report(saved)).toEqual({
      status: "saved",
      tickedOperations: [OPS[0], OPS[1], OPS[2], OPS[4], OPS[5], OPS[6]],
      proposedOperations: 7,
      strategyHash: "stored",
    });
  });

  it("says the strategy changed, and tries again on the version the refusal names", () => {
    const saving = step(opened(), { type: "save" });
    const refused = step(saving, { type: "answered", seq: saving.pending!.seq, answer: answer(CONFLICT) });
    expect(refused.problem).toEqual({ kind: "conflict", message: "changed" });
    expect(refused.phase).toBe("ready");
    expect(canSave(refused)).toBe(false);
    const again = step(refused, { type: "tryAgain" });
    expect(again.pending!.kind).toBe("trial");
    expect(again.pending!.args.expectedHash).toBe(SAMPLE_NEWER_HASH);
    expect(again.movedOn).toBe(true);
    expect(answerTrial(again).tried!.answer.base_hash).toBe(SAMPLE_NEWER_HASH);
  });

  describe("what counts as a refused save", () => {
    const afterSave = (answer: ToolAnswer) => {
      const saving = step(opened(), { type: "save" });
      return step(saving, { type: "answered", seq: saving.pending!.seq, answer });
    };
    const NOT_CONFIRMED = { status: "save_not_confirmed", tickedOperations: OPS, proposedOperations: 7, strategyHash: null };

    it("only SigmaRail's own refusal, ok false with a code: nothing was stored, and the status stays not saved", () => {
      const refused = afterSave(answer({ ok: false, code: "strategy_shared_read_only", message: "shared" }));
      expect([refused.problem, refused.afterLostSave, refused.saveError]).toEqual([{ kind: "saveRefused", message: "shared" }, null, null]);
      expect(report(refused).status).toBe("not_saved");
    });

    it.each<[string, ToolAnswer, string | null]>([
      ["an error whose text is a permission turned off", { kind: "error", message: "Saving strategies is turned off for Sample app." }, "Saving strategies is turned off for Sample app."],
      ["an error whose text is a timeout", { kind: "error", message: "AI assistant request timed out. Please try again." }, "AI assistant request timed out. Please try again."],
      ["an error with text nobody wrote for a person", { kind: "error", message: "502 Bad Gateway" }, "502 Bad Gateway"],
      ["an error with no text", { kind: "error", message: "" }, ""],
      ["ok false with no code", answer({ ok: false, message: "no" }), null],
      ["ok false with an empty code", answer({ ok: false, code: "", message: "no" }), null],
      ["ok true with no hash", answer({ ok: true }), null],
      ["a value that is not an object", answer("saved"), null],
      ["no value", answer(null), null],
    ])("%s is a save with no answer, never a refusal", (_, got, error) => {
      const lost = afterSave(got);
      expect([lost.problem, lost.saveError, saveUnread(lost), canSave(lost)]).toEqual([{ kind: "saveNoAnswer" }, error, true, false]);
      expect(report(lost)).toEqual(NOT_CONFIRMED);
    });

    it("a call that fails is a save with no answer too", () => {
      const saving = step(opened(), { type: "save" });
      const lost = step(saving, { type: "noAnswer", seq: saving.pending!.seq });
      expect([lost.problem, lost.saveError, saveUnread(lost)]).toEqual([{ kind: "saveNoAnswer" }, null, true]);
      expect(report(lost)).toEqual(NOT_CONFIRMED);
    });

    it("after an error, a trial that answers on the same version reads not saved, and keeps the error until Save is pressed", () => {
      const lost = afterSave({ kind: "error", message: "off" });
      const reading = step(lost, { type: "tryAgain" });
      expect([reading.pending!.kind, reading.pending!.args.expectedHash]).toEqual(["trial", SAMPLE_HASH]);
      const read = answerTrial(reading);
      expect([read.problem, read.saveDidNotLand, read.saveError, read.afterLostSave, canSave(read)]).toEqual([null, true, "off", null, true]);
      expect(report(read)).toEqual({ ...NOT_CONFIRMED, status: "not_saved" });
      expect(step(read, { type: "save" }).saveError).toBeNull();
    });

    it("after an error, a trial that finds the save's hash stored reads holds the changes, with that hash", () => {
      const lost = afterSave({ kind: "error", message: "timed out" });
      const reading = step(lost, { type: "tryAgain" });
      const landed = opened().tried!.answer.after_hash;
      const held = step(reading, {
        type: "answered",
        seq: reading.pending!.seq,
        answer: answer({ ok: false, code: "conflict", message: "changed", currentHash: landed }),
      });
      expect(held.phase).toBe("held");
      expect(report(held)).toEqual({ ...NOT_CONFIRMED, status: "holds_changes", strategyHash: landed });
    });
  });

  it("offers Try again, not Save, for a save refused with a code, and Try again runs the trial", () => {
    const saving = step(opened(), { type: "save" });
    const value = { ok: false, code: "strategy_shared_read_only", message: "shared" };
    const refused = step(saving, { type: "answered", seq: saving.pending!.seq, answer: answer(value) });
    expect(refused.problem).toEqual({ kind: "saveRefused", message: "shared" });
    expect(canSave(refused)).toBe(false);
    expect(step(refused, { type: "tryAgain" }).pending!.tool).toBe(TRIAL_TOOL);
  });

  describe("a save that got no answer", () => {
    const lost = () => {
      const saving = step(opened(), { type: "save" });
      return step(step(saving, { type: "noAnswer", seq: saving.pending!.seq }), { type: "tryAgain" });
    };

    it("runs the trial, not the save, with the same hash", () => {
      const saving = step(opened(), { type: "save" });
      const unknown = step(saving, { type: "noAnswer", seq: saving.pending!.seq });
      expect(unknown.problem).toEqual({ kind: "saveNoAnswer" });
      expect(canSave(unknown)).toBe(false);
      const again = lost();
      expect(again.pending!.tool).toBe(TRIAL_TOOL);
      expect(again.pending!.args.expectedHash).toBe(SAMPLE_HASH);
    });

    it("is as before when the trial answers: the save did not land", () => {
      const state = answerTrial(lost());
      expect(state.problem).toBeNull();
      expect(state.saveDidNotLand).toBe(true);
      expect(state.phase).toBe("ready");
      expect(canSave(state)).toBe(true);
    });

    it("reads a current hash equal to the trial's after-hash as the strategy holding these changes", () => {
      const again = lost();
      const landed = `${SAMPLE_HASH}+0.1.2.3.4.5.6`;
      const state = step(again, { type: "answered", seq: again.pending!.seq, answer: answer({ ...CONFLICT, currentHash: landed }) });
      expect(state.phase).toBe("held");
      expect(state.saved).toEqual({ count: 8, unticked: 0, hash: landed, changedAfter: false });
      expect(report(state).status).toBe("holds_changes");
      expect(step(state, { type: "save" })).toBe(state);
    });

    it("reads any other current hash as a strategy that changed, with the save still not known", () => {
      const again = lost();
      const state = step(again, { type: "answered", seq: again.pending!.seq, answer: answer(CONFLICT) });
      expect(state.problem).toEqual({ kind: "conflict", message: "changed" });
      expect(state.newHash).toBe(SAMPLE_NEWER_HASH);
      expect(state.phase).toBe("ready");
      // The save may have landed before the strategy was changed again: the record of it stays.
      expect(state.afterLostSave).toMatchObject({ hash: `${SAMPLE_HASH}+0.1.2.3.4.5.6`, moved: true });
      expect(report(state)).toMatchObject({ status: "save_not_confirmed", strategyHash: null });
    });
  });

  it("offers no Save for a trial on a version that isn't saved, an answer with no name, or no change", () => {
    const first = open(SAMPLE_REQUEST);
    const settle = (value: unknown) => step(first, { type: "answered", seq: 1, answer: answer(value) });
    const neverSaved = settle(sampleTrial(OPS, null));
    expect([noSave(neverSaved), canSave(neverSaved)]).toEqual(["neverSaved", false]);
    const { name: _, ...unnamed } = sampleTrial(OPS) as { name?: string };
    expect([noSave(settle(unnamed)), canSave(settle(unnamed))]).toEqual(["nameUnknown", false]);
    const unchanged = settle({ ...sampleTrial([]), operations: OPS });
    expect([noSave(unchanged), canSave(unchanged)]).toEqual(["nothingChanged", false]);
    const emptyName = settle(sampleTrial(OPS, SAMPLE_HASH, ""));
    expect([strategyName(emptyName), noSave(emptyName), canSave(emptyName)]).toEqual(["", null, true]);
  });

  it("sends nothing on Discard and tells the assistant nothing is ticked", () => {
    const state = step(opened(), { type: "discard" });
    expect(state.pending).toBeNull();
    expect(report(state)).toEqual({
      status: "discarded", tickedOperations: [], proposedOperations: 7, strategyHash: null,
    });
    expect(step(state, { type: "save" })).toBe(state);
  });

  it("shows a trial that got no answer as a failure, never as no change", () => {
    const state = step(open(SAMPLE_REQUEST), { type: "noAnswer", seq: 1 });
    expect(state.problem).toEqual({ kind: "trialNoAnswer" });
    expect(noSave(state)).toBeNull();
    expect(step(state, { type: "tryAgain" }).pending!.args.expectedHash).toBe(SAMPLE_HASH);
  });
});

describe("checks", () => {
  const other = { code: "c", path: "alpha.rule.a.when", message: "Third." };

  it("marks a problem new or gone only when code, path and message all match", () => {
    const sameWordsElsewhere = { ...SAMPLE_EXIT_PROBLEM, path: "alpha.rule.other.when" };
    expect(
      problemLists({ diagnostics: [SAMPLE_EXIT_PROBLEM, SAMPLE_LIMIT_PROBLEM] }, { diagnostics: [SAMPLE_LIMIT_PROBLEM, sameWordsElsewhere, other] }),
    ).toEqual({
      kind: "marked",
      after: [
        { problem: SAMPLE_LIMIT_PROBLEM, isNew: false },
        { problem: sameWordsElsewhere, isNew: true },
        { problem: other, isNew: true },
      ],
      gone: [SAMPLE_EXIT_PROBLEM],
    });
  });

  it("shows the two lists without marks when a path has a numbered position, or a side is absent", () => {
    const numbered = { code: "c", path: "portfolio.allocation.order_by[1]", message: "Numbered." };
    expect(problemLists({ diagnostics: [numbered] }, { diagnostics: [other] })).toEqual({ kind: "sides", before: [numbered], after: [other] });
    expect(problemLists({}, { diagnostics: [other] })).toEqual({ kind: "sides", before: null, after: [other] });
  });

  it("reads an empty or absent requirements list as not checked, never as all met", () => {
    expect(requirementsNotMet({ requirements: [] })).toBeNull();
    expect(requirementsNotMet({})).toBeNull();
    expect(requirementsNotMet({ requirements: [{ id: "a", met: true }, { id: "b", met: false }, { id: "c", met: false }] })).toBe(2);
    expect(requirementsNotMet({ requirements: [{ id: "a", met: true }] })).toBe(0);
  });
});

describe("the host guard", () => {
  it("passes on the panel's two tools and refuses any other, without calling the host", async () => {
    const called: string[] = [];
    const host: PanelHost = {
      callTool: (name) => {
        called.push(name);
        return Promise.resolve({ kind: "answer", value: 1 });
      },
      tellAssistant: () => undefined,
    };
    const guarded = onlyPanelTools(host);
    await expect(guarded.callTool(TRIAL_TOOL, {})).resolves.toEqual({ kind: "answer", value: 1 });
    await expect(guarded.callTool(EDIT_TOOL, {})).resolves.toEqual({ kind: "answer", value: 1 });
    await expect(guarded.callTool("SaveSigmaRailStrategy" as never, {})).rejects.toThrow("The panel may not call SaveSigmaRailStrategy.");
    expect(called).toEqual([TRIAL_TOOL, EDIT_TOOL]);
  });
});

describe("what the review found", () => {
  const ans = (state: PanelState, value: unknown) => step(state, { type: "answered", seq: state.pending!.seq, answer: answer(value) });
  const LANDED = `${SAMPLE_HASH}+0.1.2.3.4.5.6`;
  const lostSave = () => {
    const saving = step(opened(), { type: "save" });
    return step(saving, { type: "noAnswer", seq: saving.pending!.seq });
  };

  it("sends a typed percent as the same fraction after its line drops out of an answer", () => {
    // A strategy whose largest position is 0.5%: a typed 0.5 changes nothing, so the answer lists no line for it.
    const server = (state: PanelState) => {
      const tried = sampleTrial(sentOps(state), SAMPLE_HASH) as TrialOk;
      const changes = tried.changes
        .map((change) => (change.item === "portfolio.allocation.max_weight" ? { ...change, before: 0.005 } : change))
        .filter((change) => !(change.item === "portfolio.allocation.max_weight" && change.after === 0.005));
      return { ...tried, changes };
    };
    let state = ans(open(SAMPLE_REQUEST), server(open(SAMPLE_REQUEST)));
    state = step(state, { type: "alter", operation: 4, text: "0.5" });
    expect(sentOps(state)[4]).toEqual({ op: "set_allocation", field: "max_weight", value: 0.005 });
    state = ans(state, server(state));
    expect(state.lines.map((line) => line.change.item)).not.toContain("portfolio.allocation.max_weight");
    state = step(state, { type: "toggle", unit: "u0" });
    // 0.5 typed as a percent is 0.005 again, not 0.5.
    expect(sentOps(state)).toContainEqual({ op: "set_allocation", field: "max_weight", value: 0.005 });
    expect(sentOps(state)).toHaveLength(6);
  });

  it("offers no Save while a field holds text that was not tried, and sends it once it is", () => {
    const typing = step(opened(), { type: "typing", operation: 4, text: "7" });
    expect(typing.pending).toBeNull();
    expect(canSave(typing)).toBe(false);
    expect(step(typing, { type: "save" })).toBe(typing);
    // Putting back what the field held leaves nothing to apply.
    expect(canSave(step(typing, { type: "typing", operation: 4, text: "8" }))).toBe(true);
    const applied = answerTrial(step(typing, { type: "alter", operation: 4, text: "7" }));
    expect(canSave(applied)).toBe(true);
    expect((step(applied, { type: "save" }).pending!.args.operations as EditOperation[])[4]).toEqual({
      op: "set_allocation", field: "max_weight", value: 0.07,
    });
  });

  it("still reads a lost save as landed when a change was unticked before the answer", () => {
    const unticked = step(lostSave(), { type: "toggle", unit: "u0" });
    expect(unticked.pending!.args.expectedHash).toBe(SAMPLE_HASH);
    const state = ans(unticked, { ...CONFLICT, currentHash: LANDED });
    // The strategy holds what the lost save sent: all seven operations, eight changes.
    expect(state.phase).toBe("held");
    expect(state.unticked).toEqual([]);
    // The untick came after Save was pressed, so it is not in what was saved.
    expect(state.saved).toEqual({ count: 8, unticked: 0, hash: LANDED, changedAfter: true });
    expect(canSave(state)).toBe(false);
    expect(report(state)).toEqual({
      status: "holds_changes", tickedOperations: OPS, proposedOperations: 7, strategyHash: LANDED,
    });
  });

  it("still reads a lost save as landed after a request error in between", () => {
    const again = step(lostSave(), { type: "tryAgain" });
    const refused = step(again, { type: "answered", seq: again.pending!.seq, answer: { kind: "error", message: "busy" } });
    expect(canSave(refused)).toBe(false);
    const state = ans(step(refused, { type: "tryAgain" }), { ...CONFLICT, currentHash: LANDED });
    expect(state.phase).toBe("held");
    expect(state.saved).toEqual({ count: 8, unticked: 0, hash: LANDED, changedAfter: false });
  });

  it("reads an answer on the same hash after a lost save and an untick as a save that did not land", () => {
    const state = answerTrial(step(lostSave(), { type: "toggle", unit: "u0" }));
    expect([state.saveDidNotLand, state.afterLostSave, canSave(state), tickedLines(state)]).toEqual([true, null, true, 7]);
  });

  it("shows a refusal after a tick beside the change it names, not beside an altered one", () => {
    let state = answerTrial(step(opened(), { type: "alter", operation: 4, text: "7" }));
    state = answerTrial(step(state, { type: "toggle", unit: "u3" }));
    state = ans(step(state, { type: "toggle", unit: "u3" }), { ok: false, code: "invalid_edit", message: "op 3 can't", index: 3 });
    expect(state.problem).toEqual({ kind: "lineRefused", operation: 3, cause: "other", message: "op 3 can't" });
  });

  it("tells the assistant only the operations that are ticked, after a refused trial too", () => {
    const state = answerTrial(step(opened(), { type: "toggle", unit: "u1" }));
    expect(state.problem!.kind).toBe("lineRefused");
    expect(report(state).tickedOperations).toEqual([OPS[0], OPS[2], OPS[3], OPS[4], OPS[5], OPS[6]]);
  });

  it("keeps the list when a refusal after an untick names no line, so the change can be ticked again", () => {
    const state = ans(step(opened(), { type: "toggle", unit: "u1" }), { ok: false, code: "invalid_edit", message: "m" });
    expect(state.problem).toEqual({ kind: "listRefused", message: "m" });
    expect(state.lines).toHaveLength(8);
    expect(canSave(state)).toBe(false);
    expect(sentOps(step(state, { type: "toggle", unit: "u1" }))).toEqual(OPS);
  });

  it("shows a refused retry on a new version at the line the refusal names, and in place when it names none", () => {
    const saving = step(opened(), { type: "save" });
    const again = step(ans(saving, CONFLICT), { type: "tryAgain" });
    expect(ans(again, { ok: false, code: "invalid_edit", message: "gone", index: 3 }).problem).toEqual({
      kind: "lineRefused", operation: 3, cause: "moved", message: "gone",
    });
    expect(ans(again, { ok: false, code: "invalid_edit", message: "gone" }).problem).toEqual({
      kind: "trialRefused", why: "noLongerFits", message: "gone",
    });
  });

  it("does not read an answer without both hashes as a trial", () => {
    const tried = sampleTrial(OPS) as TrialOk;
    const { base_hash: _b, ...noBase } = tried;
    const { after_hash: _a, ...noAfter } = tried;
    for (const value of [noBase, noAfter]) {
      const state = ans(open(SAMPLE_REQUEST), value);
      expect(state.problem).toEqual({ kind: "trialNoAnswer" });
      expect(canSave(state)).toBe(false);
    }
  });

  it("gives a checkbox to an operation that changed nothing at first and makes a change later", () => {
    const first = open(SAMPLE_REQUEST);
    const tried = sampleTrial(OPS) as TrialOk;
    const schedule = tried.changes.find((change) => change.item === "schedule")!;
    let state = ans(first, { ...tried, changes: tried.changes.filter((change) => change.item !== "schedule") });
    expect(state.units!.map((unit) => unit.id)).toEqual(["u1", "u2", "u3", "u4", "u5", "u6"]);
    state = step(state, { type: "toggle", unit: "u3" });
    const later = sampleTrial(sentOps(state)) as TrialOk;
    state = ans(state, later);
    expect(state.problem).toBeNull();
    expect(state.units!.map((unit) => unit.id)).toEqual(["u0", "u1", "u2", "u3", "u4", "u5", "u6"]);
    expect(state.lines.find((line) => line.change.item === "schedule")).toEqual({ unit: "u0", change: { ...schedule, operation_indexes: [0] } });
    expect(state.unticked).toEqual(["u3"]);
  });

  it("joins two checkboxes when a later answer says one change is made by operations of both", () => {
    let state = step(opened(), { type: "toggle", unit: "u3" });
    const tried = sampleTrial(sentOps(state)) as TrialOk;
    // Positions 0 and 3 in the list sent are the proposal's 0 and 4.
    state = ans(state, { ...tried, changes: tried.changes.map((change) => (change.item === "schedule" ? { ...change, operation_indexes: [0, 3] } : change)) });
    expect(state.units).toEqual([
      { id: "u0", operations: [0, 4] }, { id: "u1", operations: [1] }, { id: "u2", operations: [2] },
      { id: "u3", operations: [3] }, { id: "u5", operations: [5] }, { id: "u6", operations: [6] },
    ]);
    expect(state.lines.filter((line) => line.unit === "u0").map((line) => line.change.item)).toEqual(["schedule", "portfolio.allocation.max_weight"]);
    expect(step(state, { type: "toggle", unit: "u4" })).toBe(state);
    expect(sentOps(step(state, { type: "toggle", unit: "u0" }))).toEqual([OPS[1], OPS[2], OPS[5], OPS[6]]);
  });

  it("says a proposal with no operations changes nothing, and tries nothing", () => {
    const state = open({ ...SAMPLE_REQUEST, operations: [] });
    expect([state.phase, state.pending, noSave(state), canSave(state)]).toEqual(["ready", null, "nothingChanged", false]);
  });

  it("tells an emptied number field from one that holds something other than a number, and sends neither", () => {
    const fault = (text: string) => {
      const state = step(opened(), { type: "alter", operation: 4, text });
      return [state.pending, fieldFault(state, 4)];
    };
    expect(fault(" ")).toEqual([null, "empty"]);
    expect(fault("eight")).toEqual([null, "notNumber"]);
    expect(fault("1e3")).toEqual([null, "notNumber"]);
    // 320 digits are more than a number can hold: never sent as null.
    expect(fault("9".repeat(320))).toEqual([null, "notNumber"]);
    expect(fieldFault(step(opened(), { type: "alter", operation: 4, text: "57" }), 4)).toBeNull();
  });

  it("sends 57 percent as exactly 0.57", () => {
    expect(sentOps(step(opened(), { type: "alter", operation: 4, text: "57" }))[4]!.value).toBe(0.57);
    expect(sentOps(step(opened(), { type: "alter", operation: 4, text: " 14.7 " }))[4]!.value).toBe(0.147);
  });

  it("sends typed text without the spaces around it", () => {
    const operations = [{ op: "set_name", value: "A" }];
    const first = open({ ...SAMPLE_REQUEST, operations });
    const state = ans(first, {
      ok: true, saved: false, name: "Old", base_hash: SAMPLE_HASH, after_hash: "h", operations,
      changes: [{ item: "name", change: "changed", title: "Strategy name", before: "Old", after: "A", operation_indexes: [0] }],
    });
    expect(sentOps(step(state, { type: "alter", operation: 0, text: "  B side " }))).toEqual([{ op: "set_name", value: "B side" }]);
  });

  it("saves with the hash of the trial it shows, after a retry on a new version", () => {
    const saving = step(opened(), { type: "save" });
    const retried = answerTrial(step(ans(saving, CONFLICT), { type: "tryAgain" }));
    const again = step(retried, { type: "save" });
    expect(again.pending!.tool).toBe(EDIT_TOOL);
    expect(again.pending!.args.expectedHash).toBe(SAMPLE_NEWER_HASH);
    expect(again.pending!.args.operations).toEqual(OPS);
  });

  it("never reads a save's answer as saved unless it says so", () => {
    const notSaved = [
      { irContentHash: "h" }, { ok: "true", irContentHash: "h" }, { ok: true, saved: false, after_hash: "h" }, null, "ok",
      // Saved, but with no hash of what was stored: that is no answer either.
      { ok: true }, { ok: true, irContentHash: 5 },
    ];
    for (const value of notSaved) {
      const saving = step(opened(), { type: "save" });
      const state = ans(saving, value);
      expect([state.phase, state.problem, state.saved]).toEqual(["ready", { kind: "saveNoAnswer" }, null]);
    }
  });

  it("sends a typed 0.14 percent as exactly 0.0014", () => {
    // 0.14 / 100 is 0.0014000000000000002: the typed text is read as a fraction, never divided.
    const state = step(opened(), { type: "alter", operation: 4, text: "0.14" });
    expect(sentOps(state)[4]).toEqual({ op: "set_allocation", field: "max_weight", value: 0.0014 });
  });

  it("saves with the hash the trial's answer was worked out on, not the one the panel asked with", () => {
    const first = open(SAMPLE_REQUEST);
    const state = ans(first, sampleTrial(OPS, "hash-the-answer-names"));
    expect(state.hash).toBe(SAMPLE_HASH);
    expect(step(state, { type: "save" }).pending!.args.expectedHash).toBe("hash-the-answer-names");
  });

  it("drops a field's untried text when its change is unticked, so Save is not left waiting for it", () => {
    const typing = step(opened(), { type: "typing", operation: 4, text: "7" });
    expect(typing.typing).toEqual({ 4: "7" });
    const unticked = step(typing, { type: "toggle", unit: "u4" });
    expect(unticked.typing).toEqual({});
    expect(sentOps(unticked)).toEqual([OPS[0], OPS[1], OPS[2], OPS[3], OPS[5], OPS[6]]);
    expect(canSave(answerTrial(unticked))).toBe(true);
  });

  it("drops untried text when an answer no longer lists its field's line", () => {
    const typing = step(opened(), { type: "typing", operation: 4, text: "7" });
    const trying = step(typing, { type: "toggle", unit: "u3" });
    expect(trying.typing).toEqual({ 4: "7" });
    const tried = sampleTrial(sentOps(trying), SAMPLE_HASH) as TrialOk;
    const state = ans(trying, { ...tried, changes: tried.changes.filter((change) => change.item !== "portfolio.allocation.max_weight") });
    expect(state.lines.map((line) => line.change.item)).not.toContain("portfolio.allocation.max_weight");
    expect(state.typing).toEqual({});
    expect(canSave(state)).toBe(true);
  });

  it("reads a save refused as changed, on the hash that save would store, as the strategy holding the changes", () => {
    const state = ans(step(opened(), { type: "save" }), { ...CONFLICT, currentHash: LANDED });
    expect(state.phase).toBe("held");
    expect(state.problem).toBeNull();
    expect(state.saved).toEqual({ count: 8, unticked: 0, hash: LANDED, changedAfter: false });
    expect(report(state)).toEqual({
      status: "holds_changes", tickedOperations: OPS, proposedOperations: 7, strategyHash: LANDED,
    });
  });

  describe("Try again after a refused save", () => {
    const SHARED = { ok: false, code: "strategy_shared_read_only", message: "shared" };

    it("does not blame an untick made before the save", () => {
      const refused = ans(step(answerTrial(step(opened(), { type: "toggle", unit: "u3" })), { type: "save" }), SHARED);
      const state = ans(step(refused, { type: "tryAgain" }), { ok: false, code: "invalid_edit", message: "no", index: 2 });
      expect(state.problem).toEqual({ kind: "lineRefused", operation: 2, cause: "other", message: "no" });
    });

    it("does not blame a value typed before the save", () => {
      const refused = ans(step(answerTrial(step(opened(), { type: "alter", operation: 4, text: "7" })), { type: "save" }), SHARED);
      const state = ans(step(refused, { type: "tryAgain" }), { ok: false, code: "invalid_edit", message: "no", index: 2 });
      expect(state.problem).toEqual({ kind: "lineRefused", operation: 2, cause: "other", message: "no" });
    });

    it("says so when the trial passes, until something else is done", () => {
      const refused = ans(step(opened(), { type: "save" }), SHARED);
      const state = answerTrial(step(refused, { type: "tryAgain" }));
      expect([state.problem, canSave(state)]).toEqual([null, true]);
      expect(state).toMatchObject({ triedAgain: true });
      expect(answerTrial(step(state, { type: "toggle", unit: "u3" }))).toMatchObject({ triedAgain: false });
    });
  });

  describe("while it is not known whether a save went through", () => {
    const NOT_KNOWN = { status: "save_not_confirmed", tickedOperations: OPS, proposedOperations: 7, strategyHash: null };
    const untickAll = (from: PanelState) =>
      ["u0", "u1", "u2", "u3", "u4", "u5", "u6"].reduce((state, unit) => step(state, { type: "toggle", unit }), from);
    /** The lost save was read once the strategy had been changed to something else. */
    const moved = () => ans(step(lostSave(), { type: "tryAgain" }), CONFLICT);

    it("tells the assistant so from the moment the save gets no answer", () => {
      expect(report(lostSave())).toEqual(NOT_KNOWN);
    });

    it("sends nothing on Discard, and tells the assistant the save is still not known", () => {
      const state = step(lostSave(), { type: "discard" });
      expect([state.phase, state.pending]).toEqual(["discarded", null]);
      expect(state.afterLostSave).not.toBeNull();
      expect(report(state)).toEqual({
        status: "save_not_confirmed", tickedOperations: [], proposedOperations: 7, strategyHash: null,
      });
    });

    it("keeps saying so when every change is unticked, and Try again reads the result with what the save sent", () => {
      const none = untickAll(lostSave());
      expect([none.pending, none.phase, tickedLines(none), canSave(none)]).toEqual([null, "ready", 0, false]);
      expect(none.problem).toEqual({ kind: "saveNoAnswer" });
      expect(report(none)).toEqual({ ...NOT_KNOWN, tickedOperations: [] });
      const reading = step(none, { type: "tryAgain" });
      expect(reading.pending).toMatchObject({
        kind: "trial",
        tool: TRIAL_TOOL,
        args: { tenantContext: "sample-workspace", irId: "sample-strategy", expectedHash: SAMPLE_HASH, operations: OPS },
        sent: [0, 1, 2, 3, 4, 5, 6],
      });
      // The strategy still has the hash the save was sent with: it did not land. The ticks stay as they are.
      const notSaved = answerTrial(reading);
      expect([notSaved.afterLostSave, notSaved.saveDidNotLand, notSaved.problem]).toEqual([null, true, null]);
      expect([tickedLines(notSaved), notSaved.unticked.length, canSave(notSaved)]).toEqual([0, 7, false]);
      expect(report(notSaved)).toEqual({ ...NOT_KNOWN, status: "not_saved", tickedOperations: [] });
      // Or it holds what the save sent: all eight changes, whatever is ticked now.
      const held = ans(reading, { ...CONFLICT, currentHash: LANDED });
      expect(held.phase).toBe("held");
      expect(held.saved).toEqual({ count: 8, unticked: 0, hash: LANDED, changedAfter: true });
    });

    it("keeps saying so when a field is emptied", () => {
      const emptiedField = step(lostSave(), { type: "alter", operation: 4, text: "" });
      expect([emptiedField.pending, emptiedField.problem]).toEqual([null, { kind: "saveNoAnswer" }]);
      const reading = step(emptiedField, { type: "tryAgain" });
      expect(reading.pending!.args).toMatchObject({ expectedHash: SAMPLE_HASH, operations: OPS });
      const state = answerTrial(reading);
      expect([state.afterLostSave, state.saveDidNotLand, fieldFault(state, 4)]).toEqual([null, true, "empty"]);
    });

    it("keeps the record of the save when a value is typed, so a save that landed is still found", () => {
      const typed = step(lostSave(), { type: "alter", operation: 4, text: "7" });
      expect(typed.afterLostSave).not.toBeNull();
      expect(sentOps(typed)[4]).toEqual({ op: "set_allocation", field: "max_weight", value: 0.07 });
      const state = ans(typed, { ...CONFLICT, currentHash: LANDED });
      expect(state.phase).toBe("held");
      // What the strategy holds is what the save sent: the proposed 8%, not the 7 typed afterwards.
      expect(state.altered).toEqual({});
      expect(state.saved).toEqual({ count: 8, unticked: 0, hash: LANDED, changedAfter: true });
    });

    it("stays not known after a change by someone else, through a clean trial, until the person saves", () => {
      const changed = moved();
      expect(canSave(changed)).toBe(false);
      const again = step(changed, { type: "tryAgain" });
      expect(again.pending!.args).toMatchObject({ expectedHash: SAMPLE_NEWER_HASH, operations: OPS });
      const tried = answerTrial(again);
      expect([tried.problem, tried.movedOn, tried.saveDidNotLand, canSave(tried)]).toEqual([null, true, false, true]);
      expect(tried.afterLostSave).toMatchObject({ moved: true });
      expect(report(tried)).toEqual(NOT_KNOWN);
      // Unticking everything there does not bring back "Try again to find out": no trial can find out now.
      expect(untickAll(tried).problem).toBeNull();
      const saving = step(tried, { type: "save" });
      expect(saving.pending!.args).toMatchObject({ expectedHash: SAMPLE_NEWER_HASH, operations: OPS });
      const saved = ans(saving, { ok: true, irContentHash: "stored" });
      expect(saved.afterLostSave).toBeNull();
      expect(report(saved)).toEqual({
        status: "saved", tickedOperations: OPS, proposedOperations: 7, strategyHash: "stored",
      });
    });

    it("shows a change that no longer fits the new version as possibly already made", () => {
      const again = step(moved(), { type: "tryAgain" });
      const beside = ans(again, { ok: false, code: "invalid_edit", message: "gone", index: 3 });
      expect(beside.problem).toEqual({ kind: "lineRefused", operation: 3, cause: "movedUnknown", message: "gone" });
      expect(report(beside)).toEqual(NOT_KNOWN);
      expect(report(step(beside, { type: "discard" }))).toEqual({
        status: "save_not_confirmed", tickedOperations: [], proposedOperations: 7, strategyHash: null,
      });
      // Unticking the named change tries the rest as usual.
      const rest = step(beside, { type: "toggle", unit: "u3" });
      expect(rest.pending!.args).toMatchObject({ expectedHash: SAMPLE_NEWER_HASH, operations: [OPS[0], OPS[1], OPS[2], OPS[4], OPS[5], OPS[6]] });
      expect(ans(again, { ok: false, code: "invalid_edit", message: "gone" }).problem).toEqual({
        kind: "trialRefused", why: "noLongerFitsUnknown", message: "gone",
      });
    });

    it("reads an empty answer on the new version as a strategy that already holds every change", () => {
      const again = step(moved(), { type: "tryAgain" });
      const tried = sampleTrial(OPS, SAMPLE_NEWER_HASH) as TrialOk;
      const state = ans(again, { ...tried, after_hash: SAMPLE_NEWER_HASH, changes: [] });
      expect([state.phase, state.problem, state.pending]).toEqual(["alreadyHeld", null, null]);
      // Not saved by this panel and not discarded: the version holds the changes, and the save is still not known.
      expect(report(state)).toEqual({
        status: "holds_changes", tickedOperations: OPS, proposedOperations: 7, strategyHash: null,
      });
      expect(step(state, { type: "save" })).toBe(state);
      expect(step(state, { type: "discard" })).toBe(state);
      expect(step(state, { type: "toggle", unit: "u0" })).toBe(state);
    });
  });
});

describe("while an earlier save is not confirmed: what the last check found", () => {
  const ans = (state: PanelState, value: unknown) => step(state, { type: "answered", seq: state.pending!.seq, answer: answer(value) });
  const noAnswer = (state: PanelState) => step(state, { type: "noAnswer", seq: state.pending!.seq });
  const LANDED = `${SAMPLE_HASH}+0.1.2.3.4.5.6`;
  const LANDED_ON_NEWER = `${SAMPLE_NEWER_HASH}+0.1.2.3.4.5.6`;
  const ALL = [0, 1, 2, 3, 4, 5, 6];
  const WITHOUT_3 = [OPS[0], OPS[1], OPS[2], OPS[4], OPS[5], OPS[6]];
  const untickAll = (from: PanelState) =>
    ["u0", "u1", "u2", "u3", "u4", "u5", "u6"].reduce((state, unit) => step(state, { type: "toggle", unit }), from);
  const lostSave = () => noAnswer(step(opened(), { type: "save" }));
  /** The lost save was read once the strategy had been changed to something else. */
  const moved = () => ans(step(lostSave(), { type: "tryAgain" }), CONFLICT);
  /** Then the changes were tried on that newer version. */
  const onNewer = () => answerTrial(step(moved(), { type: "tryAgain" }));
  /** Then saved there, and that save got no answer either. */
  const lostTwice = () => noAnswer(step(onNewer(), { type: "save" }));
  const NOT_KNOWN = { status: "save_not_confirmed", tickedOperations: OPS, proposedOperations: 7, strategyHash: null };

  it("keeps the person's ticks, the lines and the last trial when Try again only reads the save", () => {
    // Unticking the exit rule after the lost save is refused beside the change that needs it.
    const refused = ans(step(lostSave(), { type: "toggle", unit: "u3" }), { ok: false, code: "invalid_edit", message: "no", index: 2 });
    expect(refused.problem).toEqual({ kind: "lineRefused", operation: 2, cause: "untick", message: "no" });
    const reading = step(refused, { type: "tryAgain" });
    expect(reading.pending).toMatchObject({ why: "read", sent: ALL, args: { expectedHash: SAMPLE_HASH, operations: OPS } });
    const read = answerTrial(reading);
    expect([read.afterLostSave, read.saveDidNotLand]).toEqual([null, true]);
    expect(read.unticked).toEqual(["u3"]);
    expect([read.lines.length, tickedLines(read)]).toEqual([8, 7]);
    expect(read.tried).toBe(refused.tried);
    expect(read.problem).toEqual(refused.problem);
    expect(canSave(read)).toBe(false);
    expect(report(read)).toEqual({ ...NOT_KNOWN, status: "not_saved", tickedOperations: WITHOUT_3 });
  });

  it("reads the lost save on the hash that save was sent with, not the one the request gave", () => {
    // The request came without a hash; the first answer says which version it tried.
    const first = open({ ...SAMPLE_REQUEST, expectedHash: null });
    expect(first.pending!.args.expectedHash).toBeNull();
    const saving = step(ans(first, sampleTrial(OPS, SAMPLE_HASH)), { type: "save" });
    expect(saving.pending!.args.expectedHash).toBe(SAMPLE_HASH);
    const none = untickAll(noAnswer(saving));
    expect(none.hash).toBeNull();
    expect(step(none, { type: "tryAgain" }).pending!.args).toEqual({
      tenantContext: "sample-workspace", irId: "sample-strategy", expectedHash: SAMPLE_HASH, operations: OPS,
    });
  });

  it("reads an empty answer as already held only after a change by someone else, with every change ticked", () => {
    const empty = (state: PanelState) =>
      ans(state, { ...(sampleTrial(sentOps(state), state.pending!.args.expectedHash as string) as TrialOk), changes: [] });
    // With one change unticked, the version does not hold everything that was proposed.
    const unticked = empty(step(onNewer(), { type: "toggle", unit: "u3" }));
    expect([unticked.phase, unticked.lines.length, tickedLines(unticked)]).toEqual(["ready", 1, 0]);
    expect(report(unticked)).toEqual({ ...NOT_KNOWN, tickedOperations: [] });
    // On the version the save was sent to, an empty answer says only that the save did not land.
    const same = empty(step(lostSave(), { type: "tryAgain" }));
    expect([same.phase, same.afterLostSave, same.saveDidNotLand, noSave(same)]).toEqual(["ready", null, true, "nothingChanged"]);
    // With no save lost at all, it is a proposal that changes nothing.
    const plain = empty(step(opened(), { type: "toggle", unit: "u3" }));
    expect([plain.phase, report(plain).status]).toEqual(["ready", "not_saved"]);
  });

  it("counts text typed after Save was pressed, tried or not, as changed after the save", () => {
    const typed = step(lostSave(), { type: "typing", operation: 4, text: "7" });
    expect(typed.pending).toBeNull();
    const held = ans(step(typed, { type: "tryAgain" }), { ...CONFLICT, currentHash: LANDED });
    expect([held.phase, held.typing]).toEqual(["held", {}]);
    expect(held.saved).toEqual({ count: 8, unticked: 0, hash: LANDED, changedAfter: true });
    const untouched = ans(step(lostSave(), { type: "tryAgain" }), { ...CONFLICT, currentHash: LANDED });
    expect(untouched.saved).toEqual({ count: 8, unticked: 0, hash: LANDED, changedAfter: false });
  });

  describe("Try again", () => {
    it("tries what is ticked now when that can be tried and was not just refused", () => {
      const unanswered = noAnswer(step(lostSave(), { type: "toggle", unit: "u3" }));
      expect(unanswered.problem).toEqual({ kind: "trialNoAnswer" });
      const again = step(unanswered, { type: "tryAgain" });
      expect(again.pending).toEqual({
        kind: "trial",
        seq: again.seq,
        tool: TRIAL_TOOL,
        args: { tenantContext: "sample-workspace", irId: "sample-strategy", expectedHash: SAMPLE_HASH, operations: WITHOUT_3 },
        sent: [0, 1, 2, 4, 5, 6],
      });
    });

    it("reads what the save sent when the list was just refused, beside a change or as a whole", () => {
      const unticked = step(lostSave(), { type: "toggle", unit: "u3" });
      const beside = ans(unticked, { ok: false, code: "invalid_edit", message: "no", index: 2 });
      const whole = ans(unticked, { ok: false, code: "invalid_edit", message: "no" });
      expect(whole.problem).toEqual({ kind: "listRefused", message: "no" });
      for (const refused of [beside, whole]) {
        const reading = step(refused, { type: "tryAgain" });
        expect(reading.pending).toMatchObject({ why: "read", sent: ALL, args: { expectedHash: SAMPLE_HASH, operations: OPS } });
        // The refusal stays while the save is read.
        expect(reading.problem).toEqual(refused.problem);
      }
    });

    it("reads nothing once the strategy was changed by someone else: it tries what is ticked on the newer version", () => {
      const unanswered = noAnswer(step(onNewer(), { type: "toggle", unit: "u3" }));
      expect([unanswered.problem, saveUnread(unanswered), saveNeverRead(unanswered)]).toEqual([{ kind: "trialNoAnswer" }, false, true]);
      const again = step(unanswered, { type: "tryAgain" });
      expect(again.pending!.why).toBeUndefined();
      expect(again.pending!.args).toMatchObject({ expectedHash: SAMPLE_NEWER_HASH, operations: WITHOUT_3 });
    });

    it("does nothing after a refusal beside a change on the newer version, where the save can't be read", () => {
      const refused = ans(step(onNewer(), { type: "toggle", unit: "u3" }), { ok: false, code: "invalid_edit", message: "no", index: 2 });
      expect(refused.problem).toMatchObject({ kind: "lineRefused", operation: 2 });
      expect(step(refused, { type: "tryAgain" })).toBe(refused);
    });

    it("does nothing after a refusal beside a change when no save was lost", () => {
      const refused = ans(step(opened(), { type: "toggle", unit: "u3" }), { ok: false, code: "invalid_edit", message: "no", index: 2 });
      expect(step(refused, { type: "tryAgain" })).toBe(refused);
    });
  });

  it("stays not confirmed when a trial after the lost save gets no answer or is refused as a whole", () => {
    const again = step(lostSave(), { type: "tryAgain" });
    const unanswered = noAnswer(again);
    expect([unanswered.problem, saveUnread(unanswered), canSave(unanswered)]).toEqual([{ kind: "trialNoAnswer" }, true, false]);
    expect(report(unanswered)).toEqual(NOT_KNOWN);
    const incomplete = ans(again, { ok: false, code: "hash_required", message: "hash" });
    expect(incomplete.problem).toEqual({ kind: "trialRefused", why: "other", message: "hash" });
    expect([saveUnread(incomplete), canSave(incomplete)]).toEqual([true, false]);
    expect(report(incomplete)).toEqual(NOT_KNOWN);
    // The same on the newer version, where no trial can read the save any more.
    const later = noAnswer(step(moved(), { type: "tryAgain" }));
    expect([later.problem, saveUnread(later), saveNeverRead(later)]).toEqual([{ kind: "trialNoAnswer" }, false, true]);
    expect(report(later)).toEqual(NOT_KNOWN);
  });

  it("stays not confirmed when a later save is refused, and through Try again after it", () => {
    const saving = step(onNewer(), { type: "save" });
    const refused = ans(saving, { ok: false, code: "strategy_shared_read_only", message: "shared" });
    expect(refused.problem).toEqual({ kind: "saveRefused", message: "shared" });
    expect(refused.afterLostSave).toMatchObject({ hash: LANDED, moved: true, earlier: null });
    expect(report(refused)).toEqual(NOT_KNOWN);
    const again = answerTrial(step(refused, { type: "tryAgain" }));
    expect([again.problem, canSave(again), saveNeverRead(again)]).toEqual([null, true, true]);
    expect(report(again)).toEqual(NOT_KNOWN);
    const error = step(saving, { type: "answered", seq: saving.pending!.seq, answer: { kind: "error", message: "off" } });
    expect([error.problem, error.saveError]).toEqual([{ kind: "saveNoAnswer" }, "off"]);
    expect(report(error)).toEqual(NOT_KNOWN);
  });

  describe("a second save that gets no answer", () => {
    it("does not forget the first", () => {
      const twice = lostTwice();
      expect(twice.problem).toEqual({ kind: "saveNoAnswer" });
      expect(twice.afterLostSave).toMatchObject({ hash: LANDED_ON_NEWER, moved: false, earlier: { hash: LANDED, moved: true, earlier: null } });
      expect([saveUnread(twice), saveNeverRead(twice), canSave(twice)]).toEqual([true, true, false]);
      expect(report(twice)).toEqual(NOT_KNOWN);
      expect(report(step(twice, { type: "discard" }))).toEqual({ ...NOT_KNOWN, tickedOperations: [] });
    });

    it("stays not confirmed when Try again shows only the second was not stored, by a trial or by a read", () => {
      const twice = lostTwice();
      const trying = step(twice, { type: "tryAgain" });
      expect(trying.pending!.args).toMatchObject({ expectedHash: SAMPLE_NEWER_HASH, operations: OPS });
      const tried = answerTrial(trying);
      expect(tried.afterLostSave).toMatchObject({ hash: LANDED, moved: true, earlier: null });
      expect([tried.saveDidNotLand, tried.problem, canSave(tried), saveUnread(tried), saveNeverRead(tried)]).toEqual([true, null, true, false, true]);
      expect(report(tried)).toEqual(NOT_KNOWN);
      const reading = step(untickAll(twice), { type: "tryAgain" });
      expect(reading.pending).toMatchObject({ why: "read", args: { expectedHash: SAMPLE_NEWER_HASH, operations: OPS } });
      const read = answerTrial(reading);
      expect(read.afterLostSave).toMatchObject({ hash: LANDED, moved: true, earlier: null });
      expect([read.saveDidNotLand, canSave(read)]).toEqual([true, false]);
      expect(report(read)).toEqual({ ...NOT_KNOWN, tickedOperations: [] });
      // Saving then settles both.
      const saved = ans(step(tried, { type: "save" }), { ok: true, irContentHash: "stored" });
      expect(saved.afterLostSave).toBeNull();
      expect(report(saved)).toEqual({ status: "saved", tickedOperations: OPS, proposedOperations: 7, strategyHash: "stored" });
    });

    it("reads the strategy as holding the changes when the second is found stored", () => {
      const held = ans(step(lostTwice(), { type: "tryAgain" }), { ...CONFLICT, currentHash: LANDED_ON_NEWER });
      expect([held.phase, held.afterLostSave]).toEqual(["held", null]);
      expect(report(held)).toEqual({ status: "holds_changes", tickedOperations: OPS, proposedOperations: 7, strategyHash: LANDED_ON_NEWER });
    });

    it("keeps both when the strategy is then found changed again", () => {
      const again = ans(step(lostTwice(), { type: "tryAgain" }), { ...CONFLICT, currentHash: "third" });
      expect(again.afterLostSave).toMatchObject({ hash: LANDED_ON_NEWER, moved: true, earlier: { hash: LANDED, moved: true } });
      expect(report(again)).toEqual(NOT_KNOWN);
    });
  });

  it("says a value is missing before it says one is not a number", () => {
    const emptiedField = step(opened(), { type: "alter", operation: 4, text: "" });
    expect([fieldFault(emptiedField, 4), saveOff(emptiedField)]).toEqual(["empty", "missing"]);
    const text = step(opened(), { type: "alter", operation: 4, text: "abc" });
    expect([fieldFault(text, 4), saveOff(text)]).toEqual(["notNumber", "notNumber"]);
  });

  it("never offers Save while a save can still be read, and never tells the assistant not saved or discarded while one is unanswered", () => {
    // A fixed sequence of pseudo-random numbers, so a failure can be run again.
    let seed = 20261225;
    const next = (n: number) => {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      return Math.floor((seed / 2147483648) * n);
    };
    const trialAnswers = (state: PanelState): (() => PanelState)[] => {
      const hash = state.pending!.args.expectedHash as string;
      return [
        () => answerTrial(state),
        () => answerTrial(state),
        () => ans(state, { ...CONFLICT, currentHash: hash === SAMPLE_NEWER_HASH ? "third" : SAMPLE_NEWER_HASH }),
        () => ans(state, { ...CONFLICT, currentHash: state.afterLostSave?.hash ?? LANDED }),
        () => ans(state, { ok: false, code: "invalid_edit", message: "no", index: 0 }),
        () => ans(state, { ok: false, code: "invalid_edit", message: "no" }),
        () => ans(state, { ok: false, code: "hash_required", message: "hash" }),
        () => ans(state, { ok: false, code: "not_found", message: "none" }),
        () => step(state, { type: "answered", seq: state.pending!.seq, answer: { kind: "error", message: "off" } }),
        () => noAnswer(state),
      ];
    };
    const saveAnswers = (state: PanelState): (() => PanelState)[] => [
      () => ans(state, { ok: true, irContentHash: "stored" }),
      () => noAnswer(state),
      () => noAnswer(state),
      () => noAnswer(state),
      () => ans(state, { ...CONFLICT, currentHash: "third" }),
      () => ans(state, { ok: false, code: "strategy_shared_read_only", message: "shared" }),
      () => step(state, { type: "answered", seq: state.pending!.seq, answer: { kind: "error", message: "off" } }),
    ];
    const events: PanelEvent[] = [
      { type: "save" }, { type: "save" }, { type: "save" }, { type: "tryAgain" }, { type: "tryAgain" }, { type: "tryAgain" },
      { type: "toggle", unit: "u3" }, { type: "toggle", unit: "u0" }, { type: "toggle", unit: "u4" },
      { type: "typing", operation: 4, text: "7" }, { type: "alter", operation: 4, text: "7" },
      { type: "alter", operation: 4, text: "" }, { type: "alter", operation: 4, text: "abc" }, { type: "undo", operation: 4 },
      { type: "discard" },
    ];
    let unread = 0;
    let neverRead = 0;
    for (let path = 0; path < 400; path += 1) {
      // Every other path starts where a lost save could no longer be read.
      let state = path % 2 ? onNewer() : opened();
      for (let at = 0; at < 14; at += 1) {
        if (state.pending) {
          const answers = state.pending.kind === "save" ? saveAnswers(state) : trialAnswers(state);
          state = answers[next(answers.length)]!();
        } else {
          state = step(state, events[next(events.length)]!);
        }
        if (saveUnread(state)) {
          unread += 1;
          expect(canSave(state)).toBe(false);
        }
        if (saveNeverRead(state)) neverRead += 1;
        const told = report(state);
        const settled = state.phase === "saved" || state.phase === "held" || state.phase === "alreadyHeld";
        if (state.afterLostSave !== null && !settled) {
          expect([told.status, told.strategyHash]).toEqual(["save_not_confirmed", null]);
          expect(told.tickedOperations.length === 0 || state.phase !== "discarded").toBe(true);
        } else {
          expect(told.status).not.toBe("save_not_confirmed");
        }
        if (state.phase === "alreadyHeld") expect([told.status, told.strategyHash]).toEqual(["holds_changes", null]);
      }
    }
    // The walk did reach what it checks.
    expect(unread).toBeGreaterThan(200);
    expect(neverRead).toBeGreaterThan(200);
  });
});
