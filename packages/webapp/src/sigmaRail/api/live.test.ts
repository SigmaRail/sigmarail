import { authenticatedFetch } from "./authenticatedFetch";
import { ApiError } from "./httpErrors";
import { fetchPromotionGate } from "./live";

jest.mock("./authenticatedFetch");

const respond = (status: number, body: unknown) =>
  jest.mocked(authenticatedFetch).mockResolvedValue(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));

describe("the promotion gate's answer (#923 review)", () => {
  it("returns a coded 403 refusal as an answer, so it is kept like a pass", async () => {
    respond(403, { ok: false, code: "validator_rejected", error: "x", message: "Not approved for paper: the Validator review rejected this version." });
    await expect(fetchPromotionGate("s1", "r1")).resolves.toEqual({
      ok: false,
      code: "validator_rejected",
      error: "x",
      message: "Not approved for paper: the Validator review rejected this version.",
      checks: [],
    });
    // The gate's served checks come with the refusal (ADR 0103 rule 3).
    const checks = [{ area: "costs", title: "Trading costs", passed: true, code: null, message: "This run's trading costs are stated.", next: null, actor: null, recorded: null }];
    respond(403, { ok: false, code: "validator_rejected", message: "m", checks });
    await expect(fetchPromotionGate("s1", "r1")).resolves.toMatchObject({ checks });
  });

  it("keeps a 403 without a code, and a 401, as errors: Studio couldn't check", async () => {
    respond(403, { detail: "forbidden" });
    await expect(fetchPromotionGate("s1", "r1")).rejects.toBeInstanceOf(ApiError);
    respond(401, { detail: "no login" });
    await expect(fetchPromotionGate("s1", "r1")).rejects.toBeInstanceOf(ApiError);
  });
});
