import type { StrategyEvidence } from "../api/evidence";
import { approvalLines } from "./approvalChecklist";

const H = "hash-1";
const none: StrategyEvidence = { versions: [], sign_offs: [], decisions: [] };

describe("what a run still needs for paper (#904)", () => {
  it("names a missing Risk sign-off, and says a run made before the sign-off can't approve", () => {
    const lines = approvalLines({ evidence: { status: "exploratory", sign_off_id: null }, records: none, contentHash: H, gateCode: "risk_sign_off_missing" });
    expect(lines[0]).toEqual({ id: "risk", met: false, text: expect.stringMatching(/^Risk hasn't signed off this version's limits/) });
    // Since #936 the Validator's accept is required: no decision is a missing line, not "not required".
    expect(lines[1]).toEqual({ id: "validator", met: false, text: "The Validator hasn't accepted this version yet. Paper needs its accept." });
    expect(lines.map((l) => l.id)).not.toContain("costs");

    const signedLater: StrategyEvidence = {
      versions: [{ content_hash: H, standing_sign_off_id: "s1", standing_decision: null, standing_decision_id: null, rejection_overridden: false }],
      sign_offs: [{ sign_off_id: "s1", content_hash: H, withdrawn: false }],
      decisions: [],
    };
    expect(approvalLines({ evidence: { status: "exploratory", sign_off_id: null }, records: signedLater, contentHash: H, gateCode: "risk_sign_off_missing" })[0].text)
      .toMatch(/^This run started before Risk signed off this version.*A new backtest of this version can\.$/);
  });

  it("names a withdrawn sign-off, a standing rejection with its reasons, and unstated costs", () => {
    const records: StrategyEvidence = {
      versions: [{ content_hash: H, standing_sign_off_id: null, standing_decision: "reject", standing_decision_id: "d1", rejection_overridden: false }],
      sign_offs: [{ sign_off_id: "s1", content_hash: H, withdrawn: true }],
      decisions: [{ decision_id: "d1", content_hash: H, decision: "reject", reasons: ["overfit to 2021", "costs too low"] }],
    };
    const lines = approvalLines({ evidence: { status: "evidence", sign_off_id: "s1" }, records, contentHash: H, gateCode: "costs_not_stated" });
    expect(lines).toEqual([
      { id: "risk", met: false, text: "Risk withdrew the sign-off this run was made under." },
      { id: "validator", met: false, text: "The Validator rejected this version: overfit to 2021; costs too low" },
      { id: "costs", met: false, text: "This run's trading costs haven't been stated." },
    ]);
  });

  it("all met when the gate passes", () => {
    const records: StrategyEvidence = {
      versions: [{ content_hash: H, standing_sign_off_id: "s1", standing_decision: "accept", standing_decision_id: "d1", rejection_overridden: false }],
      sign_offs: [{ sign_off_id: "s1", content_hash: H, withdrawn: false }],
      decisions: [],
    };
    expect(approvalLines({ evidence: { status: "evidence", sign_off_id: "s1" }, records, contentHash: H, gateCode: null }).every((l) => l.met)).toBe(true);
  });
});

describe("the Next line from the checklist (#949 point 1)", () => {
  const { nextFromLines } = jest.requireActual("./runApproval") as typeof import("./runApproval");
  const line = (id: "risk" | "validator" | "costs", met: boolean, text: string) => ({ id, met, text });
  it("names every missing step once", () => {
    expect(nextFromLines([line("risk", false, "Risk hasn't signed off"), line("validator", false, "The Validator hasn't accepted")]))
      .toBe("Risk signs off this version's limits and the Validator accepts this version; then run it again.");
    expect(nextFromLines([line("risk", true, "ok"), line("validator", false, "The Validator rejected this version: x")]))
      .toBe("The owner overrides the Validator's rejection.");
    expect(nextFromLines([line("risk", false, "This run started before Risk signed off this version"), line("validator", true, "ok")]))
      .toBe("Run a new backtest of this version.");
    expect(nextFromLines([line("risk", true, "ok"), line("validator", true, "ok"), line("costs", true, "ok")])).toBeNull();
  });
});
