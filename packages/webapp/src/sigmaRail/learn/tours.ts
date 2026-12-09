import { topicHasText } from "./Learnable";
import { findTopic } from "./specContent";
import type { LearnContent, LearnTour } from "./types";

/** Where each screen of the example walk lives; the app and Storybook each map these. */
export type ExampleWalkRoutes = {
  home: string;
  strategy: (tab: "universe" | "alpha" | "portfolio" | "risk" | "execution" | "settings") => string;
  /** A run of the example strategy: its results and its trades. Without one the walk ends at Execution. */
  results?: string;
  trades?: string;
};

export const EXAMPLE_WALK_ID = "example-walk";
export const EXAMPLE_WALK_STRATEGY = "trend-template-breakout";

/**
 * The first tour (#684, #715): the Spec example `trend-template-breakout` from its name to a
 * trade's Why?, in the learning designer's 26-step order. Every term comes before the step that
 * reads it: sizing before limits, the stop before the condition that compares with it, R before
 * once, the decision before results. A step names only a target, a topic and a route; every
 * word the sidecar shows comes from the topic.
 */
export function exampleWalkTour(routes: ExampleWalkRoutes): LearnTour {
  const s = routes.strategy;
  const steps: LearnTour["steps"] = [
    { route: routes.home, target: `strategy:${EXAMPLE_WALK_STRATEGY}`, topic: "glossary:strategy" },
    { route: s("universe"), target: "pipeline", topic: "glossary:slot" },
    { route: s("universe"), target: "slot:universe", topic: "slot:universe" },
    { route: s("universe"), target: "query", topic: "namespace:row" },
    { route: s("alpha"), target: "slot:alpha", topic: "slot:alpha" },
    { route: s("alpha"), target: "rule:a1", topic: "glossary:rule" },
    { route: s("alpha"), target: "rule:a1.when", topic: "glossary:condition" },
    { route: s("alpha"), target: "rule:a1.then", topic: "glossary:action" },
    { route: s("alpha"), target: "rule:a1.then[0]", topic: "action:insight" },
    { route: s("portfolio"), target: "slot:portfolio", topic: "slot:portfolio" },
    { route: s("portfolio"), target: "rule:p1.then[0]", topic: "action:target_quantity" },
    { route: s("portfolio"), target: "model:allocation.max_positions", topic: "model:allocation.max_positions" },
    { route: s("risk"), target: "slot:risk", topic: "slot:risk" },
    { route: s("risk"), target: "rule:r0.when", topic: "glossary:stop" },
    { route: s("risk"), target: "risk.rules[id=r0].when.items[0]", topic: "glossary:unknown" },
    { route: s("risk"), target: "rule:r1.then[0]", topic: "action:set_stop" },
    { route: s("risk"), target: "rule:r0.priority", topic: "glossary:priority" },
    { route: s("risk"), target: "rule:r2.when", topic: "glossary:r" },
    { route: s("risk"), target: "rule:r2.once", topic: "glossary:once" },
    { route: s("execution"), target: "slot:execution", topic: "slot:execution" },
    { route: s("execution"), target: "rule:e1", topic: "glossary:decision" },
  ];
  if (routes.results && routes.trades) {
    steps.push(
      { route: routes.results, target: "model:run.costs", topic: "model:run.costs" },
      { route: routes.results, target: "glossary:total_return", topic: "glossary:total_return" },
      { route: routes.results, target: "glossary:max_drawdown", topic: "glossary:max_drawdown" },
      { route: routes.trades, target: "trade:RBRK", topic: "glossary:trade" },
      { route: routes.trades, target: "trade:RBRK", topic: "glossary:why" },
    );
  }
  return { id: EXAMPLE_WALK_ID, steps };
}

/** A tour keeps only the steps whose topic has served text: a step with nothing to read is skipped. */
export function toursWithText(tours: LearnTour[], content: LearnContent): LearnTour[] {
  return tours
    .map((tour) => ({ ...tour, steps: tour.steps.filter((step) => topicHasText(findTopic(content, step.topic))) }))
    .filter((tour) => tour.steps.length > 0);
}

/**
 * The example walk as Studio offers it (#848): built only once its text and its run lookup have
 * settled, so it has the same steps and count on every page, and a resumed step opens the same
 * topic everywhere. While any of them is still loading there is no tour yet, rather than a
 * shorter one that grows as the text arrives.
 */
export function exampleWalkTours(routes: ExampleWalkRoutes, content: LearnContent, settled: boolean): LearnTour[] {
  return settled ? toursWithText([exampleWalkTour(routes)], content) : [];
}
