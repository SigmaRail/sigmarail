import { ApiError } from "../api/httpErrors";
import { COULD_NOT_CHECK, NONE_APPROVED, gateAnswer, readinessFrom } from "./paperReadiness";

const refused = (code: string) => ({ kind: "refused", code }) as const;

describe("paper readiness (#923)", () => {
  it("is closed only when every latest run is refused", () => {
    expect(readinessFrom([refused("validator_accept_missing"), refused("validator_accept_missing")])).toEqual({ kind: "closed", text: NONE_APPROVED });
    expect(readinessFrom([refused("validator_accept_missing"), refused("validator_rejected")])).toEqual({ kind: "closed", text: NONE_APPROVED });
    expect(readinessFrom([refused("validator_accept_missing"), { kind: "ok" }])).toEqual({ kind: "open" });
  });

  it("waits for every answer; no runs leave it open", () => {
    expect(readinessFrom([refused("not_promoted"), undefined])).toEqual({ kind: "checking" });
    expect(readinessFrom([])).toEqual({ kind: "open" });
  });

  it("a gate check that fails says it couldn't check, never open (#923 review)", () => {
    expect(readinessFrom([{ kind: "failed" }, refused("not_promoted")])).toEqual({ kind: "unknown", text: COULD_NOT_CHECK });
    expect(gateAnswer(undefined, new ApiError("Unauthorized", 401, null), false)).toEqual({ kind: "failed" });
    expect(gateAnswer(undefined, new ApiError("Forbidden", 403, { code: "validator_accept_missing" }), false)).toEqual(refused("validator_accept_missing"));
    expect(gateAnswer({ ok: false, code: "something_new" }, null, false)).toEqual(refused("something_new"));
    expect(gateAnswer(undefined, null, true)).toBeUndefined();
    // Since #904, not_promoted means the approval records couldn't be read: nothing was checked.
    expect(gateAnswer({ ok: false, code: "not_promoted" }, null, false)).toEqual({ kind: "failed" });
    expect(gateAnswer(undefined, new ApiError("Forbidden", 403, { code: "not_promoted" }), false)).toEqual({ kind: "failed" });
  });
});
