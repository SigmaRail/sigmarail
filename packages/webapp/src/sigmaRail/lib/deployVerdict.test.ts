import { ApiError } from "../api/httpErrors";
import type { BacktestRunSummary, LocalLiveRuntime } from "../types";
import { deployVerdict } from "./deployVerdict";

const open: BacktestRunSummary = { run_id: "r1", ir_id: "s1", status: "done", schedule: { decide: "before_open", minutes: 30, title: "Trade at the open" } };
const close: BacktestRunSummary = { ...open, schedule: { decide: "at_close", title: "Trade at the close" } };
const on = { enabled: true } as LocalLiveRuntime;
const off = { enabled: false } as LocalLiveRuntime;
const v = (args: Partial<Parameters<typeof deployVerdict>[0]>) =>
  deployVerdict({ run: open, runtime: on, gate: { ok: true }, gateError: null, gateLoading: false, ...args });

describe("whether a run can be deployed, said first (#869)", () => {
  it("lets a Trade at the open run deploy on paper when the server can", () => {
    expect(v({})).toEqual({ kind: "can_deploy", text: "This strategy trades at the open. You can run it on a paper account." });
  });

  it("says paper deployment is off, with no environment variable or old name", () => {
    const verdict = v({ runtime: off });
    expect(verdict.kind).toBe("controls_off");
    expect(verdict.text).toBe("Paper deployment isn't turned on for this server. Backtests work as usual.");
    expect(v({ runtime: undefined }).kind).toBe("controls_off");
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
});
