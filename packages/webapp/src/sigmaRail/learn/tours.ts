import type { LearnTour } from "./types";

/** Where each screen of the example walk lives; the app and Storybook each map these. */
export type ExampleWalkRoutes = {
  home: string;
  strategy: (tab: "universe" | "alpha" | "portfolio" | "risk" | "execution" | "settings") => string;
  results: string;
  trades: string;
};

export const EXAMPLE_WALK_ID = "example-walk";

/**
 * The first tour (#684): the Spec example `trend-template-breakout` from the Strategies home to
 * a trade's Why?, in the guided walk's order (docs/mockups/guided-walk/). A step names only a
 * target, a topic and a route; every word the sidecar shows comes from the topic.
 */
export function exampleWalkTour(routes: ExampleWalkRoutes): LearnTour {
  const s = routes.strategy;
  return {
    id: EXAMPLE_WALK_ID,
    steps: [
      { route: routes.home, target: "strategy:trend-template-breakout", topic: "glossary:strategy" },
      { route: s("universe"), target: "pipeline", topic: "glossary:slot" },
      { route: s("universe"), target: "slot:universe", topic: "slot:universe" },
      { route: s("alpha"), target: "slot:alpha", topic: "slot:alpha" },
      { route: s("alpha"), target: "rule:a1.then[0]", topic: "action:insight" },
      { route: s("portfolio"), target: "slot:portfolio", topic: "slot:portfolio" },
      { route: s("portfolio"), target: "model:allocation.max_positions", topic: "model:allocation.max_positions" },
      { route: s("risk"), target: "slot:risk", topic: "slot:risk" },
      { route: s("risk"), target: "rule:r0", topic: "glossary:rule" },
      { route: s("risk"), target: "rule:r0.when", topic: "glossary:condition" },
      { route: s("risk"), target: "rule:r0.then", topic: "glossary:action" },
      { route: s("risk"), target: "rule:r0.priority", topic: "glossary:priority" },
      { route: s("risk"), target: "rule:r2.once", topic: "glossary:once" },
      { route: s("execution"), target: "slot:execution", topic: "slot:execution" },
      { route: routes.results, target: "model:run.costs", topic: "model:run.costs" },
      { route: routes.results, target: "glossary:total_return", topic: "glossary:total_return" },
      { route: routes.results, target: "glossary:max_drawdown", topic: "glossary:max_drawdown" },
      { route: routes.trades, target: "trade:RBRK", topic: "glossary:trade" },
      { route: routes.trades, target: "trade:RBRK", topic: "glossary:why" },
    ],
  };
}
