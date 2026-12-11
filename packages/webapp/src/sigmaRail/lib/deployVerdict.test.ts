import { ApiError } from "../api/httpErrors";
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
    expect(v({})).toEqual({ kind: "can_deploy", text: "This strategy trades at the open. You can run it on a paper account." });
  });

  it("says Trade at the close can't trade on paper yet, from the run's schedule or the gate", () => {
    const text = "This strategy trades at the close. Paper trading at the close isn't available yet; backtests work.";
    expect(v({ run: close, gateLoading: true })).toEqual({ kind: "at_close", text });
    const refused = new ApiError("live trading … (ADR 0096 rule 7)", 400, { ok: false, code: "live_schedule_not_built" });
    expect(v({ run: { ...open, schedule: null }, gate: undefined, gateError: refused })).toEqual({ kind: "at_close", text });
  });

  it("gives a refused run's reason in plain words, never the server's code or record numbers", () => {
    const refused = new ApiError("the backtest's recorded strategy hash differs", 400, { ok: false, code: "run_snapshot_mismatch" });
    const verdict = v({ gate: undefined, gateError: refused });
    expect(verdict.text).toBe(
      "This run can't approve a deployment: the strategy it ran differs from the copy saved with it. Run a new backtest of this strategy and choose that run.",
    );
    expect(verdict.text).not.toMatch(/run_snapshot_mismatch|ADR|ir_id/);
  });

  it("says a version that isn't approved for paper in the designer's words, not 'run a new backtest'", () => {
    expect(v({ gate: { ok: false, code: "risk_sign_off_missing" } }).text).toBe("Not approved for paper: this run wasn't made under a Risk sign-off on its version. Once Risk signs off, run a new backtest of it.");
    // not_promoted: the sign-off records couldn't be read, so Studio couldn't check (#904).
    expect(v({ gate: { ok: false, code: "not_promoted" } }).kind).toBe("check_failed");
    expect(v({ gate: { ok: false, code: "costs_not_stated" } }).text).toMatch(/trading costs haven.t been stated/);
  });
});
