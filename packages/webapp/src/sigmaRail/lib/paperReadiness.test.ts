import { NOT_APPROVED_WORDS } from "../api/paperDeployments";
import { NONE_APPROVED, readinessFrom } from "./paperReadiness";

describe("paper readiness (#923)", () => {
  it("is closed only when every latest run is refused, with the gate's own sentence for not_promoted", () => {
    expect(readinessFrom(["not_promoted", "not_promoted"])).toEqual({ kind: "closed", text: NOT_APPROVED_WORDS.not_promoted });
    expect(readinessFrom(["risk_sign_off_missing", "validator_rejected"])).toEqual({ kind: "closed", text: NONE_APPROVED });
    expect(readinessFrom(["risk_sign_off_missing", null])).toEqual({ kind: "open" });
  });

  it("waits for every answer, and an unreadable gate or no runs don't close it", () => {
    expect(readinessFrom(["not_promoted", undefined])).toEqual({ kind: "checking" });
    expect(readinessFrom(["", "not_promoted"])).toEqual({ kind: "open" });
    expect(readinessFrom([])).toEqual({ kind: "open" });
  });
});
