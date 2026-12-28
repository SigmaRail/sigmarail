import { fireEvent, render, screen } from "@testing-library/react";
import { LearnProvider, useLearn } from "../learn/LearnProvider";
import { learnContentFromSpec } from "../learn/specContent";
import type { PromotionCheck } from "../types";
import { ReviewCheck } from "./ReviewCheck";

const MISSING: PromotionCheck = {
  area: "validator", title: "Validator review", passed: false, code: "validator_accept_missing", message: "This version has no Validator review yet.",
  next: "Have someone try to prove this version's backtest wrong.", actor: "validator_review", recorded: null,
};
const RISK: PromotionCheck = { ...MISSING, area: "risk", title: "Risk review", code: "risk_sign_off_missing", message: "None recorded.", actor: "risk_review" };

const LEARN = learnContentFromSpec({
  glossary: [{ id: "validator_review", term: "Validator review", definition: "An attempt to prove a version's result wrong.", records: [] }],
});

function OpenTopic() {
  return <output data-testid="open-topic">{useLearn()?.entry?.topic ?? "none"}</output>;
}

describe("one served check's words (#999, ADR 0103 rule 7)", () => {
  it("the Validator review's title opens its glossary entry; the Risk review has none, so no link", () => {
    render(
      <LearnProvider content={LEARN} storage={null}>
        <ReviewCheck check={MISSING} />
        <ReviewCheck check={RISK} />
        <OpenTopic />
      </LearnProvider>,
    );
    expect(screen.getByTestId("open-topic").textContent).toBe("none");
    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["Validator review"]);
    fireEvent.click(screen.getByRole("button", { name: "Validator review" }));
    expect(screen.getByTestId("open-topic").textContent).toBe("glossary:validator_review");
  });

  it("the title is plain text while the glossary doesn't serve the entry", () => {
    render(
      <LearnProvider content={{ topics: {} }} storage={null}>
        <ReviewCheck check={MISSING} />
      </LearnProvider>,
    );
    expect(screen.getByText("Validator review")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it.each([
    ["a missing Validator review", MISSING, "Nothing is recorded yet."],
    ["a review on record", { ...MISSING, code: "validator_rejected", recorded: { at: "2026-12-10T15:00:00Z", by: "Pat's review" } }, "Recorded 10 Dec 2026 by Pat's review"],
    ["records that couldn't be read", { ...MISSING, code: "not_promoted" }, undefined],
    ["a missing Risk review", RISK, undefined],
  ] as const)("says what is on record for %s", (_case, check, record) => {
    render(<ReviewCheck check={check} />);
    expect(screen.queryByTestId("check-record")?.textContent).toBe(record);
  });
});
