/**
 * What Studio adds to the served examples (#671): the order of their cards, and three facts on
 * each. The facts are words agreed for these five examples; an example Studio doesn't know has
 * none, and its card shows only the served name and description.
 */

export type ExampleFacts = { buysFirst: string; sellsWhen: string; trades: string };

export const EXAMPLE_FACTS: Record<string, ExampleFacts> = {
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
};

/** The order is the object's own: the five examples as the page lists them. */
const STUDIO_ORDER = Object.keys(EXAMPLE_FACTS);

/** Studio's order; an example Studio doesn't know comes last, in the served order. */
export function inStudioOrder<T extends { id: string }>(examples: T[]): T[] {
  const place = (id: string) => {
    const at = STUDIO_ORDER.indexOf(id);
    return at === -1 ? STUDIO_ORDER.length : at;
  };
  return examples
    .map((example, served) => ({ example, served }))
    .sort((a, b) => place(a.example.id) - place(b.example.id) || a.served - b.served)
    .map(({ example }) => example);
}
