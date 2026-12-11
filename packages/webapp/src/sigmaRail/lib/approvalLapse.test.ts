import type { StrategyEvidence } from "../api/evidence";
import type { PaperDeployment } from "../api/paperDeployments";
import { approvalLapse, lapseWords } from "./approvalLapse";

const started = "2026-12-11T10:00:00Z";
const before = "2026-12-11T09:00:00Z";
const after = "2026-12-11T11:00:00Z";
const deployment = {
  deployment_id: "dep-1", ir_id: "s1", approval_run_id: "r1", status: "registered", requested_action: "start",
  requested_at: started, runner_status: "running", container_name: null, heartbeat_at: null, created_at: before,
  stopped_at: null, strategy_content_hash: "h1",
} as PaperDeployment;

function evidence(parts: Partial<StrategyEvidence>): StrategyEvidence {
  return { versions: [], sign_offs: [], decisions: [], ...parts };
}

describe("a running deployment's approval withdrawn after its start (#942 point 2)", () => {
  const rejected = (at: string, overridden = false) =>
    evidence({
      versions: [{ content_hash: "h1", standing_sign_off_id: "s", standing_decision: "reject", standing_decision_id: "d2", rejection_overridden: overridden }],
      decisions: [{ decision_id: "d2", content_hash: "h1", decision: "reject", reasons: ["x"], recorded_at: at }],
    });

  it("says a Validator rejection recorded after the start", () => {
    expect(approvalLapse(deployment, rejected(after))).toBe("validator_rejected");
    expect(lapseWords("validator_rejected")).toBe(
      "Since this deployment started, the Validator rejected this version. It keeps running until you stop it. A new start will be refused until this is resolved.",
    );
  });

  it("ignores a rejection from before the start, an overridden one, and an ended deployment", () => {
    expect(approvalLapse(deployment, rejected(before))).toBeNull();
    expect(approvalLapse(deployment, rejected(after, true))).toBeNull();
    expect(approvalLapse({ ...deployment, runner_status: "stopped" }, rejected(after))).toBeNull();
    expect(approvalLapse({ ...deployment, strategy_content_hash: "h2" }, rejected(after))).toBeNull();
  });

  it("says a Risk withdrawal after the start, unless another sign-off stands", () => {
    const withdrawn = (standing: string | null) =>
      evidence({
        versions: [{ content_hash: "h1", standing_sign_off_id: standing, standing_decision: "accept", standing_decision_id: "d1", rejection_overridden: false }],
        sign_offs: [{ sign_off_id: "s1", content_hash: "h1", withdrawn: true, withdrawal: { withdrawal_id: "w", reason: "r", label: "Risk", recorded_at: after } }],
      });
    expect(approvalLapse(deployment, withdrawn(null))).toBe("risk_sign_off_withdrawn");
    expect(approvalLapse(deployment, withdrawn("s9"))).toBeNull();
  });
});
