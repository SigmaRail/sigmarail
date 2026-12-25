/**
 * SAMPLE DATA. Nothing here comes from SigmaRail: the trial edit is not built, and these answers
 * only follow its proposed shape so the panel's states can be seen and tested. `sampleHost` is a
 * stand-in for the chat app and the two tools; it is used by the stand-in page and by tests, and
 * by nothing that ships.
 */
import { EDIT_TOOL, TRIAL_TOOL, type PanelHost, type PanelReport, type ToolAnswer } from "./panelHost";
import type { PanelRequest } from "./panelModel";
import type { Checks, Diagnostic, EditOperation, Refusal, TrialChange, TrialOk } from "./trialAnswer";

export const SAMPLE_NAME = "Momentum 20";
export const SAMPLE_LONG_NAME =
  "Momentum 20 with a regime filter, quarterly rebalance and a cap on the largest position, second draft";
/** How long the sample save takes to answer where it is slow, in milliseconds. */
export const SAMPLE_SLOW_SAVE_MS = 4000;
export const SAMPLE_HASH = "sample-hash-1";
export const SAMPLE_NEWER_HASH = "sample-hash-2";

/**
 * The sample proposal. Position 2 needs position 1, position 5 makes two changes, and position 4
 * is refused when its value is above 1.
 */
export const SAMPLE_OPERATIONS: EditOperation[] = [
  { op: "set_schedule", value: { at: "close" } },
  { op: "add_rule", slot: "alpha", rule: { id: "buy-above-average" } },
  { op: "add_rule", slot: "alpha", rule: { id: "add-on-strength" }, after: "buy-above-average" },
  { op: "remove_rule", slot: "alpha", rule: "exit-20" },
  { op: "set_allocation", field: "max_weight", value: 0.08 },
  { op: "insert_method", method: "trend-stop" },
  { op: "move_rule", slot: "execution", rule: "limit-entry", to: 0 },
];

type Made = Omit<TrialChange, "operation_indexes">;

/** The changes each sample operation makes, by its position in the proposal. */
const MADE: Made[][] = [
  [{ item: "schedule", change: "changed", title: "When it trades", unit: null, display: null, described: [{ path: "schedule", before: "Trade at the open", after: "Trade at the close" }] }],
  [{ item: "alpha.rule.buy-above-average", change: "added", title: null, unit: null, display: null, described: [{ path: "alpha.rule.buy-above-average", after: "Buy when the close is above its 50-day average." }] }],
  [{ item: "alpha.rule.add-on-strength", change: "added", title: null, unit: null, display: null, described: [{ path: "alpha.rule.add-on-strength", after: "Buy more when the close is a 20-session high." }] }],
  [{ item: "alpha.rule.exit-20", change: "removed", title: null, unit: null, display: null, described: [{ path: "alpha.rule.exit-20", before: "Sell after 20 sessions." }] }],
  [{ item: "portfolio.allocation.max_weight", change: "changed", title: "Largest position", unit: "fraction of equity", display: "percent_of_equity", before: 0.1, after: 0.08 }],
  [
    { item: "defs.avg50", change: "added", title: null, unit: null, display: null, described: [{ path: "defs.avg50", after: "The 50-session average of the close." }] },
    { item: "risk.rule.trend-stop", change: "added", title: null, unit: null, display: null, after: { id: "trend-stop", when: { op: "lt", left: { field: "close" }, right: { def: "avg50" } }, then: { action: "exit" } } },
  ],
  [{ item: "execution.order", change: "moved", title: "Rule order", unit: null, display: null, described: [{ path: "execution.order", before: "Market order, then limit order.", after: "Limit order, then market order." }] }],
];

export const SAMPLE_EXIT_PROBLEM: Diagnostic = {
  code: "sample_unknown_definition",
  path: "alpha.rule.exit-20.when",
  message: "Sample problem: the rule exit-20 reads a definition that isn't there.",
};
export const SAMPLE_LIMIT_PROBLEM: Diagnostic = {
  code: "sample_limit_too_large",
  path: "portfolio.allocation.max_weight",
  message: "Sample problem: the largest position is more than the most invested allows.",
};

const SAMPLE_BEFORE: Checks = {
  runnable: false,
  diagnostics: [SAMPLE_EXIT_PROBLEM, SAMPLE_LIMIT_PROBLEM],
  requirements: [
    { id: "sample_exit_rule", met: true, paths: [] },
    { id: "sample_position_limit", met: false, paths: [] },
  ],
};

export const SAMPLE_DEPENDENCY_MESSAGE =
  'Sample refusal: operation 1 (add_rule) names after "buy-above-average", and alpha has no rule with that ID.';

export const SAMPLE_VALUE_MESSAGE = "Sample refusal: operation 0 (set_allocation) max_weight must be at most 1.";
export const SAMPLE_PROPOSAL_MESSAGE = "Sample refusal: operation 3 (remove_rule) names a rule alpha does not have.";
export const SAMPLE_CONFLICT_MESSAGE = "Sample refusal: expectedHash is not the strategy's current hash.";

/** The sample trial: what the sent operations do to the sample strategy. A null `name` is an answer without one. */
export function sampleTrial(sent: EditOperation[], base: string | null = SAMPLE_HASH, name: string | null = SAMPLE_NAME): TrialOk | Refusal {
  const positions = sent.map((operation) => SAMPLE_OPERATIONS.findIndex((o) => o.op === operation.op && o.field === operation.field && JSON.stringify(o.rule) === JSON.stringify(operation.rule)));
  const limit = positions.indexOf(4);
  if (limit !== -1 && (sent[limit]!.value as number) > 1) {
    return { ok: false, code: "invalid_edit", message: SAMPLE_VALUE_MESSAGE, index: limit, reason: "value" };
  }
  const needs = positions.indexOf(2);
  if (needs !== -1 && !positions.includes(1)) {
    return { ok: false, code: "invalid_edit", message: SAMPLE_DEPENDENCY_MESSAGE, index: needs, reason: "after" };
  }
  const changes = positions.flatMap((position, index) =>
    (MADE[position] ?? []).map((made): TrialChange => ({
      ...made,
      ...(position === 4 ? { after: sent[index]!.value } : {}),
      operation_indexes: [index],
    })),
  );
  const diagnostics = [
    ...(positions.includes(3) ? [] : [SAMPLE_EXIT_PROBLEM]),
    ...(positions.includes(4) ? [] : [SAMPLE_LIMIT_PROBLEM]),
  ];
  return {
    ok: true,
    saved: false,
    ...(name === null ? {} : { name }),
    base_hash: base,
    after_hash: `${base ?? "sample-document"}+${positions.join(".")}`,
    operations: sent,
    changes,
    checks_before: SAMPLE_BEFORE,
    checks_after: {
      runnable: diagnostics.length === 0,
      diagnostics,
      requirements: [
        { id: "sample_exit_rule", met: !positions.includes(3), paths: [] },
        { id: "sample_position_limit", met: positions.includes(4), paths: [] },
      ],
    },
  };
}

export const SAMPLE_REQUEST: PanelRequest = {
  tenantContext: "sample-workspace",
  irId: "sample-strategy",
  expectedHash: SAMPLE_HASH,
  operations: SAMPLE_OPERATIONS,
};

export const SAMPLE_PERMISSION_SENTENCE =
  "Sample app isn't allowed to do this: Save strategies and screens is off. You can turn it on in SigmaRail, in your profile under Connected apps.";

export const SAMPLE_SEE_SENTENCE =
  "Sample app isn't allowed to do this: See strategies and screens is off. You can turn it on in SigmaRail, in your profile under Connected apps.";

export type SampleCase =
  | "answers"
  /** The trial never answers, so the panel stays on its first words. */
  | "waiting"
  | "trialNoAnswer"
  /** The app is not allowed to see strategies: a request error with no code. */
  | "trialNotAllowed"
  /** One of the proposed changes can't be made to the strategy. */
  | "proposalRefused"
  | "sharedStrategy"
  | "olderFormat"
  | "noStrategy"
  | "incompleteRequest"
  | "nothingChanged"
  | "neverSaved"
  | "nameUnknown"
  | "emptyName"
  | "noLinks"
  /** The strategy changed before the panel was opened again. */
  | "changedBeforeOpening"
  /** The same, and one of the changes no longer fits the current version. */
  | "changedAndNoLongerFits"
  | "saveConflict"
  /** The app is not allowed to save: a request error with no code. */
  | "saveNotAllowed"
  | "saveRefused"
  | "saveNoAnswer"
  /** The save got no answer, and it did land. */
  | "saveLandedUnseen"
  /** The save got no answer, and the strategy was changed by someone else meanwhile. */
  | "saveLostAndChanged"
  /** The same, and one of the changes no longer fits the current version. */
  | "saveLostAndNoLongerFits"
  /** The same, and the current version already holds everything the changes would do. */
  | "saveLostAndAlreadyIn"
  /** The save got no answer, and neither does any trial after it. */
  | "saveLostThenNoAnswer"
  /** The save got no answer, and every trial after it is refused as an incomplete request. */
  | "saveLostThenIncomplete"
  /** The save got no answer and the strategy was changed by someone else; the next save is refused. */
  | "saveLostThenRefused"
  /** The same, and the next save gets no answer either: it was not stored. */
  | "saveLostTwice"
  /** A trial of fewer changes is refused without naming one of them. */
  | "refusalNamesNoChange"
  | "longName"
  /** The save answers after a few seconds. */
  | "saveSlow";

const REFUSALS: Partial<Record<SampleCase, { code: string; message: string; index?: number }>> = {
  proposalRefused: { code: "invalid_edit", message: SAMPLE_PROPOSAL_MESSAGE, index: 3 },
  sharedStrategy: { code: "strategy_shared_read_only", message: "Sample refusal: this strategy is shared to read, so it can't be edited." },
  olderFormat: { code: "legacy_read_only", message: "Sample refusal: this strategy is in the older format." },
  noStrategy: { code: "not_found", message: "Sample refusal: no strategy has this ID." },
  incompleteRequest: { code: "hash_required", message: "Sample refusal: expectedHash is required to edit a saved strategy." },
};

export type SampleCall = { tool: string; args: Record<string, unknown> };

/** A stand-in chat app whose two tools answer with sample data, and which records what it is sent. */
export function sampleHost(sample: SampleCase = "answers"): PanelHost & { calls: SampleCall[]; reports: PanelReport[] } {
  const calls: SampleCall[] = [];
  const reports: PanelReport[] = [];
  let current =
    sample === "changedBeforeOpening" || sample === "changedAndNoLongerFits" ? SAMPLE_NEWER_HASH : SAMPLE_HASH;
  let lostSaves = 0;
  const answer = (value: unknown): ToolAnswer => ({ kind: "answer", value });
  const conflict = () => answer({ ok: false, code: "conflict", message: SAMPLE_CONFLICT_MESSAGE, currentHash: current });

  function trial(args: Record<string, unknown>): Promise<ToolAnswer> {
    const sent = args.operations as EditOperation[];
    if (sample === "waiting") return new Promise(() => undefined);
    if (sample === "trialNoAnswer") return Promise.reject(new Error("sample: no answer"));
    if (sample === "trialNotAllowed") return Promise.resolve({ kind: "refused", message: SAMPLE_SEE_SENTENCE });
    if (REFUSALS[sample]) return Promise.resolve(answer({ ok: false, ...REFUSALS[sample] }));
    if (sample === "neverSaved") return Promise.resolve(answer(sampleTrial(sent, null)));
    if (sample === "saveLostThenNoAnswer" && lostSaves > 0) return Promise.reject(new Error("sample: no answer"));
    if (sample === "saveLostThenIncomplete" && lostSaves > 0) {
      return Promise.resolve(answer({ ok: false, ...REFUSALS.incompleteRequest }));
    }
    if (sample === "refusalNamesNoChange" && sent.length < SAMPLE_OPERATIONS.length) {
      return Promise.resolve(answer({ ok: false, code: "invalid_edit", message: SAMPLE_DEPENDENCY_MESSAGE }));
    }
    if (args.expectedHash !== current) return Promise.resolve(conflict());
    if (sample === "changedAndNoLongerFits" || sample === "saveLostAndNoLongerFits") {
      if (current !== SAMPLE_NEWER_HASH) return Promise.resolve(answer(sampleTrial(sent, current)));
      return Promise.resolve(answer({ ok: false, code: "invalid_edit", message: SAMPLE_PROPOSAL_MESSAGE, index: 3 }));
    }
    if (sample === "nothingChanged") return Promise.resolve(answer({ ...sampleTrial([]), operations: sent }));
    const name =
      sample === "nameUnknown" ? null : sample === "emptyName" ? "" : sample === "longName" ? SAMPLE_LONG_NAME : SAMPLE_NAME;
    const tried = sampleTrial(sent, current, name);
    if (sample === "saveLostAndAlreadyIn" && current === SAMPLE_NEWER_HASH && tried.ok) {
      return Promise.resolve(answer({ ...tried, after_hash: current, changes: [] }));
    }
    if (sample === "noLinks" && tried.ok) {
      return Promise.resolve(answer({ ...tried, changes: tried.changes.map(({ operation_indexes: _, ...change }) => change) }));
    }
    return Promise.resolve(answer(tried));
  }

  function save(args: Record<string, unknown>): Promise<ToolAnswer> {
    const stored = sampleTrial(args.operations as EditOperation[], current);
    if (sample === "saveNoAnswer" || sample === "saveLostThenNoAnswer" || sample === "saveLostThenIncomplete") {
      lostSaves += 1;
      return Promise.reject(new Error("sample: no answer"));
    }
    const changedToo =
      sample === "saveLostAndChanged" || sample === "saveLostAndNoLongerFits" || sample === "saveLostAndAlreadyIn" ||
      sample === "saveLostThenRefused" || sample === "saveLostTwice";
    // Only the first save is lost: one sent on the newer version is answered.
    if (sample === "saveLandedUnseen" || (changedToo && current === SAMPLE_HASH)) {
      current = sample === "saveLandedUnseen" && stored.ok ? stored.after_hash : SAMPLE_NEWER_HASH;
      return Promise.reject(new Error("sample: no answer"));
    }
    if (sample === "saveNotAllowed") return Promise.resolve({ kind: "refused", message: SAMPLE_PERMISSION_SENTENCE });
    // The second save is lost too, and was not stored.
    if (sample === "saveLostTwice" && ++lostSaves === 1) return Promise.reject(new Error("sample: no answer"));
    if (sample === "saveRefused" || sample === "saveLostThenRefused") {
      return Promise.resolve(answer({ ok: false, code: "strategy_shared_read_only", message: REFUSALS.sharedStrategy!.message }));
    }
    if (sample === "saveConflict" && current === SAMPLE_HASH) current = SAMPLE_NEWER_HASH;
    if (args.expectedHash !== current || !stored.ok) return Promise.resolve(conflict());
    current = stored.after_hash;
    const saved = answer({ ok: true, irContentHash: stored.after_hash });
    if (sample === "saveSlow") return new Promise((resolve) => setTimeout(() => resolve(saved), SAMPLE_SLOW_SAVE_MS));
    return Promise.resolve(saved);
  }

  return {
    calls,
    reports,
    callTool(tool, args) {
      calls.push({ tool, args });
      return tool === TRIAL_TOOL ? trial(args) : tool === EDIT_TOOL ? save(args) : Promise.reject(new Error("sample: unknown tool"));
    },
    tellAssistant: (report) => void reports.push(report),
  };
}
