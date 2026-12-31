import { ApiError, REFUSAL_FALLBACK } from "../api/httpErrors";
import type { BacktestRunSummary } from "../types";
import { deployVerdict } from "./deployVerdict";

const open: BacktestRunSummary = { run_id: "r1", ir_id: "s1", status: "done", schedule: { decide: "before_open", minutes: 30, title: "Trade at the open" } };
const close: BacktestRunSummary = { ...open, schedule: { decide: "at_close", title: "Trade at the close" } };
const v = (args: Partial<Parameters<typeof deployVerdict>[0]>) =>
  deployVerdict({ run: open, gate: { ok: true }, gateError: null, gateLoading: false, ...args });

describe("whether a run can be deployed, said first (#869)", () => {
  it("says a check that failed couldn't check, without advice about the run (#923 review)", () => {
    const failed = v({ gate: undefined, gateError: new ApiError("Unauthorized", 401, null) });
    expect(failed.kind).toBe("check_failed");
    expect(failed.text).not.toMatch(/Run a new backtest/);
    expect(v({ gate: undefined, gateError: new ApiError("Forbidden", 403, { code: "validator_rejected" }) }).kind).toBe("gate_failed");
  });

  it("lets a Trade at the open run deploy on paper", () => {
    expect(v({})).toEqual({ kind: "can_deploy", text: "This strategy trades at the open. You can run it on a simulated account." });
  });

  it("says Trade at the close can't trade on paper yet, from the run's schedule or the gate", () => {
    const text = "This strategy trades at the close. Paper trading at the close isn't available yet; backtests work.";
    expect(v({ run: close, gateLoading: true })).toEqual({ kind: "at_close", text });
    const refused = new ApiError("live trading … (ADR 0096 rule 7)", 400, { ok: false, code: "live_schedule_not_built" });
    expect(v({ run: { ...open, schedule: null }, gate: undefined, gateError: refused })).toEqual({ kind: "at_close", text });
  });

  it("says any refusal in the gate's own sentence, never the server's code (#951)", () => {
    const words = "The strategy this run ran differs from the copy saved with it. Run a new backtest and deploy that run.";
    const refused = new ApiError("the backtest's recorded strategy hash differs", 400, { ok: false, code: "run_snapshot_mismatch", message: words });
    expect(v({ gate: undefined, gateError: refused })).toEqual({ kind: "gate_failed", text: words });
    const approval = "Not approved for paper yet: this run's trading costs haven't been stated. Run a new backtest of this version; every new run states its trading costs.";
    expect(v({ gate: { ok: false, code: "costs_not_stated", message: approval } })).toEqual({ kind: "gate_failed", text: approval });
    // A code Studio has never seen is still the gate refusing, in its words.
    expect(v({ gate: { ok: false, code: "something_new", message: "New words." } }).text).toBe("New words.");
  });

  it("says one fallback sentence for a refusal that came without one", () => {
    expect(v({ gate: { ok: false, code: "validator_accept_missing" } }).text).toBe(REFUSAL_FALLBACK);
    expect(v({ gate: undefined, gateError: new ApiError("Conflict", 409, { code: "job_not_done" }) }).text).toBe(REFUSAL_FALLBACK);
  });

  it("says Studio couldn't check when the approval records couldn't be read (not_promoted, #904)", () => {
    expect(v({ gate: { ok: false, code: "not_promoted", message: "Not approved for paper: this run's approval records couldn't be read." } }).kind).toBe("check_failed");
  });
});
