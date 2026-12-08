import { useEffect, useMemo, useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import authoringJson from "../../../../../sigmarail-spec/tests/fixtures/editing/authoring.json";
import describeExpressions from "../../../../../sigmarail-spec/tests/fixtures/editing/describe-expressions.json";
import describeRules from "../../../../../sigmarail-spec/tests/fixtures/editing/describe-rules.json";
import exampleJson from "../../../../../sigmarail-spec/examples/v3/trend-template-breakout.json";
import { ClosedTradesTable } from "../../components/ClosedTradesTable";
import { RunVerdict } from "../../components/RunVerdict";
import { V3StrategyEditor } from "../../components/strategyV3/V3StrategyEditor";
import { documentForEditing, type V3Authoring, type V3Document } from "../../components/strategyV3/v3Document";
import "../../index.css";
import { Learnable } from "../Learnable";
import { LearnProvider, useLearn } from "../LearnProvider";
import { LearnSurface } from "../LearnSurface";
import { LearnToolbar } from "../LearnToolbar";
import { learnContentFromSpec, mergeLearnContent, specTeachingFromAuthoring } from "../specContent";
import { EXAMPLE_WALK_ID, exampleWalkTour } from "../tours";
import { CLOSED_TRADES, OPEN_TRADES, RUN_ID, RUN_REPORT, WALK_TEACHING } from "./walk.fixtures";

/*
 * The guided walk on the real Studio components (#684): the editor's slot pages, Results and
 * Trades, with the Spec example trend-template-breakout and its run 4e0c5bef. Learn mode and the
 * tour are the product's own; only the page frame, the Strategies list and the teaching text are
 * fixtures (example data only).
 */

const authoring = authoringJson as unknown as V3Authoring;
const EXAMPLE = documentForEditing(exampleJson as unknown as V3Document);
const RULE_TEXT = (describeRules as Record<string, Record<string, string>>)["trend-template-breakout"] ?? {};
const EXPR_TEXT = (describeExpressions as Record<string, Record<string, string>>)["trend-template-breakout"] ?? {};

const CONTENT = mergeLearnContent(
  learnContentFromSpec(specTeachingFromAuthoring(authoring)),
  learnContentFromSpec(WALK_TEACHING),
);

const ROUTES = {
  home: "strategies",
  strategy: (tab: string) => `strategies/trend-template-breakout/${tab}`,
  results: `backtests/${RUN_ID}/results`,
  trades: `backtests/${RUN_ID}/trades`,
};
const TOUR = exampleWalkTour(ROUTES);

function Nav({ route, go }: { route: string; go: (route: string) => void }) {
  const link = (label: string, to: string, current: boolean) => (
    <button
      type="button"
      onClick={() => go(to)}
      aria-current={current ? "page" : undefined}
      className={
        current
          ? "rounded-md bg-ink px-3 py-1 text-xs font-semibold text-white"
          : "rounded-md px-3 py-1 text-xs font-semibold text-ink-muted hover:bg-surface-sunk hover:text-ink"
      }
    >
      {label}
    </button>
  );
  return (
    <header className="flex flex-wrap items-center gap-3 border-b border-line bg-surface-raised px-4 py-2">
      <strong className="text-[14px] text-ink">SigmaRail Studio</strong>
      <nav aria-label="Studio pages" className="flex gap-1">
        {link("Strategies", ROUTES.home, route.startsWith("strategies"))}
        {link("Backtests", ROUTES.results, route.startsWith("backtests"))}
      </nav>
      <span className="flex-1" />
      <LearnToolbar tourId={EXAMPLE_WALK_ID} />
    </header>
  );
}

function StrategiesHome({ go }: { go: (route: string) => void }) {
  return (
    <div className="space-y-3 p-4">
      <h2 className="text-[15px] font-semibold text-ink">Strategies</h2>
      <Learnable topic="glossary:strategy" id="strategy:trend-template-breakout" value={EXAMPLE.name}>
        <Card className="flex max-w-xl items-center justify-between gap-3 p-3">
          <div>
            <p className="text-[13px] font-semibold text-ink">{EXAMPLE.name}</p>
            <p className="text-[11px] text-ink-muted">Example · version 3 · last run {RUN_ID.slice(0, 8)}</p>
          </div>
          <Button type="button" size="sm" data-learn-pass="" onClick={() => go(ROUTES.strategy("universe"))}>
            Open
          </Button>
        </Card>
      </Learnable>
    </div>
  );
}

function StrategyPage({ tab, go }: { tab: string; go: (route: string) => void }) {
  const [doc, setDoc] = useState<V3Document>(EXAMPLE);
  return (
    <div className="space-y-3 p-4">
      <div className="flex items-center gap-3">
        <h2 className="flex-1 text-[15px] font-semibold text-ink">{doc.name}</h2>
        <Button type="button" size="sm" variant="outline" onClick={() => go(ROUTES.results)}>
          Run results →
        </Button>
      </div>
      <V3StrategyEditor
        doc={doc}
        onChange={setDoc}
        authoring={authoring}
        diagnostics={[]}
        activeTab={tab}
        onTabChange={(next) => go(ROUTES.strategy(next))}
        ruleDescriptions={RULE_TEXT}
        expressionDescriptions={EXPR_TEXT}
      />
    </div>
  );
}

function RunPage({ view, go }: { view: "results" | "trades"; go: (route: string) => void }) {
  return (
    <div className="space-y-3 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-[15px] font-semibold text-ink">Run {RUN_ID.slice(0, 8)}</h2>
        <span className="text-[12px] text-ink-muted">{EXAMPLE.name}</span>
        <span className="flex-1" />
        <Button type="button" size="sm" variant={view === "results" ? "default" : "outline"} onClick={() => go(ROUTES.results)}>
          Results
        </Button>
        <Button type="button" size="sm" variant={view === "trades" ? "default" : "outline"} onClick={() => go(ROUTES.trades)}>
          Trades
        </Button>
      </div>
      {view === "results" ? (
        <RunVerdict report={RUN_REPORT} trades={CLOSED_TRADES.length} />
      ) : (
        <ClosedTradesTable trades={CLOSED_TRADES} openTrades={OPEN_TRADES} total={CLOSED_TRADES.length} openTotal={OPEN_TRADES.length} />
      )}
    </div>
  );
}

function Screen({ route, go }: { route: string; go: (route: string) => void }) {
  const [, section, , , part] = route.match(/^(strategies|backtests)(\/([^/]+)\/([^/]+))?$/) ?? [];
  if (section === "backtests") return <RunPage view={part === "trades" ? "trades" : "results"} go={go} />;
  if (section === "strategies" && part) return <StrategyPage tab={part} go={go} />;
  return <StrategiesHome go={go} />;
}

/** Starts the tour once, for the story that opens on it. */
function AutoTour({ step }: { step: number }) {
  const learn = useLearn();
  useEffect(() => {
    learn?.startTour(EXAMPLE_WALK_ID, step);
    // Once, on first render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return null;
}

type WalkArgs = { learnOn?: boolean; tourStep?: number; user: string };

function Walk({ learnOn, tourStep, user }: WalkArgs) {
  const [route, setRoute] = useState(ROUTES.home);
  const tours = useMemo(() => [TOUR], []);
  return (
    <MemoryRouter>
      <LearnProvider content={CONTENT} tours={tours} userId={user} route={route} navigate={setRoute} initialEnabled={learnOn}>
        {tourStep != null ? <AutoTour step={tourStep} /> : null}
        <div className="flex h-screen flex-col bg-surface text-ink">
          <Nav route={route} go={setRoute} />
          <LearnSurface mainClassName="min-h-0 min-w-0 flex-1 overflow-auto">
            <Screen route={route} go={setRoute} />
          </LearnSurface>
        </div>
      </LearnProvider>
    </MemoryRouter>
  );
}

export default {
  title: "Studio/Learn mode",
  component: Walk,
  parameters: { layout: "fullscreen" },
};

/** Start here: Learn is off until you switch it on; "Take the tour" walks the example. Progress is remembered. */
export const GuidedWalk = { args: { user: "storybook-walk" } };

/** Learn on: click any slot tab, rule part, field or result row to read it on the right. */
export const LearnOn = { args: { user: "storybook-learn-on", learnOn: true } };

/** The tour, open at the Risk slot's rule r0. */
export const TourAtRiskRule = { args: { user: "storybook-tour", learnOn: true, tourStep: 8 } };

/** An expert's view: Learn off, the normal UI. */
export const LearnOff = { args: { user: "storybook-expert", learnOn: false } };
