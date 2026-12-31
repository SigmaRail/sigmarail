import { limitWords, reasonWords, statusWords, weightPct } from "./portfolioWords";
import { orderTypeWords } from "./runSlotModel";

describe("Portfolio decisions in words (#536)", () => {
  it.each([
    ["fits all limits", "fits within every limit"],
    ["max_positions 5 reached", "the strategy already holds its limit of 5 positions"],
    ["needs 0.25, room 0.1 (overflow=skip)", "needed 25% with only 10% of room left, so it and every later candidate were skipped"],
    ["an earlier candidate overflowed (overflow=skip)", "an earlier candidate did not fit, so later candidates were skipped"],
    ["capped to max_weight 0.2", "capped at the 20% limit per position"],
    ["scaled by 0.8 to fit room 0.98", "scaled to 80% of its target so the new entries fit the 98% of room left"],
    [
      "increase from 0.1 to 0.2 reduced to the room left 0.05 under max_exposure and cash_buffer",
      "increase from 10% to 20% cut to the 5% left under the exposure limit and cash buffer",
    ],
    ["sector 'Technology' holds 2 of max_positions 2", "sector Technology already holds 2 of the 2 positions it allows"],
    [
      "needs 0.2, room 0.05 in sector 'Energy' under its max_weight 0.3 (overflow=skip)",
      "needed 20% with only 5% left in sector Energy, which allows 30% in all",
    ],
    [
      "clipped to the room left 0.05 in sector 'Energy' under its max_weight 0.3 (overflow=clip)",
      "cut to the 5% left in sector Energy, which allows 30% in all",
    ],
    // Sentences the allocator records whole are reasons, not names with no plain word (#1559).
    ["a Portfolio rule exited the holding", "a Portfolio rule exited the holding"],
    ["a Portfolio rule set a new target", "a Portfolio rule set a new target"],
    [
      "a Portfolio rule raised the target to 0.3; held at 0.25, already at or above max_weight 0.2, so it keeps its weight",
      "a Portfolio rule raised the target to 30%; held at 25%, already at or above the 20% limit per position, so it keeps its weight",
    ],
    ["some_future_reason here", "some_future_reason here (no plain name yet)"], // never spaces for underscores (#1004)
  ])("%s", (recorded, words) => {
    expect(reasonWords(recorded)).toBe(words);
  });

  it("states the limits with units and percentages", () => {
    expect(
      limitWords({
        max_positions: 5,
        max_weight: 0.2,
        max_exposure: 1,
        cash_buffer: 0.02,
        room: 0.98,
        groups: [{ by: "sector", max_positions: 2, max_weight: 0.4, overflow: "skip" }],
      }),
    ).toEqual([
      "at most 5 positions",
      "at most 20% in one position",
      "invested at most 100%",
      "cash kept back 2%",
      "so at most 98% can be invested",
      "at most 2 positions and 40% per sector",
    ]);
  });

  it("words weights, statuses and order types", () => {
    expect(weightPct(0.125)).toBe("12.5%");
    expect(weightPct(1)).toBe("100%");
    // Close to a limit, the difference still shows.
    expect(reasonWords("needs 0.2004, room 0.2 (overflow=skip)")).toBe(
      "needed 20.04% with only 20% of room left, so it and every later candidate were skipped",
    );
    expect(weightPct(1e-5)).toBe("0%");
    expect(weightPct(0.0004)).toBe("0.04%");
    expect(statusWords("capped_room")).toBe("cut to the room left");
    expect(orderTypeWords("moo")).toBe("Market on open");
    expect(orderTypeWords("stop_limit_day")).toBe("Stop limit, for the day");
    expect(orderTypeWords("trailing_stop")).toBe("Trailing stop");
  });
});
