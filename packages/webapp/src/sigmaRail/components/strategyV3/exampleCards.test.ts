import { EXAMPLE_FACTS, inStudioOrder } from "./exampleCards";

const served = (ids: string[]) => ids.map((id) => ({ id }));

describe("the example cards (#671)", () => {
  it("puts the served examples in Studio's own order", () => {
    const out = inStudioOrder(
      served(["spy-buy-and-hold", "etf-momentum-rotation", "liquid-rs-leaders", "pullback-in-uptrend", "trend-template-breakout"]),
    );
    expect(out.map((e) => e.id)).toEqual([
      "etf-momentum-rotation",
      "liquid-rs-leaders",
      "pullback-in-uptrend",
      "trend-template-breakout",
      "spy-buy-and-hold",
    ]);
  });

  it("puts an example Studio doesn't know last, in the served order", () => {
    const out = inStudioOrder(served(["later-b", "spy-buy-and-hold", "later-a", "etf-momentum-rotation"]));
    expect(out.map((e) => e.id)).toEqual(["etf-momentum-rotation", "spy-buy-and-hold", "later-b", "later-a"]);
  });

  it("has the three agreed facts for each example", () => {
    expect(EXAMPLE_FACTS).toEqual({
      "etf-momentum-rotation": {
        buysFirst: "Highest 3-month return",
        sellsWhen: "It has left the 20 heavily traded ETFs with the highest 3-month return, or is no longer above its 200-day average",
        trades: "At the close",
      },
      "liquid-rs-leaders": {
        buysFirst: "Highest RS rating",
        sellsWhen: "It is rated below 70, is priced below $10, or is no longer heavily traded",
        trades: "At the close",
      },
      "pullback-in-uptrend": {
        buysFirst: "Biggest 5-day fall",
        sellsWhen: "5 sessions have passed, it is back at its 20-day average, or it is down 8%",
        trades: "At the close",
      },
      "trend-template-breakout": {
        buysFirst: "Highest RS rating",
        sellsWhen: "It closes below its stop or its 50-day average; about a third is sold once, at a gain of 3 times the first risk",
        trades: "At the open",
      },
      "spy-buy-and-hold": { buysFirst: "Only SPY", sellsWhen: "It has no rule that sells", trades: "At the close" },
    });
  });
});
