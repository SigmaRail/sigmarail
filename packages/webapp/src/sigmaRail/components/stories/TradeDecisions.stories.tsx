import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import authoringJson from "../../../../../sigmarail-spec/tests/fixtures/editing/authoring.json";
import "../../index.css";
import { ApiError } from "../../api/httpErrors";
import { RunRuleNames } from "../runSlots/ruleNames";
import type { SlotRow } from "../runSlots/runSlotModel";
import { TradeDecisionsPanel, servedRuleLabels, type ExplanationView, type TradeDecisionsView } from "../workbench/TradeDecisions";
import type { DecisionRows } from "../workbench/tradeDecisionEntries";
import { alphaRow, breakout, buyOrder, closeRow, foxaTrade, noStopsRow, openRow, portfolioRow, tradeFacts, type ExplainedFacts } from "../workbench/tradeFacts.fixture";

/* Why a version 3 trade was made (#1559) and its session list (#1212), at the trade window's side-panel
   width, or the screen's on a phone. */
export default { title: "SigmaRail/Trade window decisions (#1212)" };

function Frame({ children, ruleIds = false }: { children: ReactNode; ruleIds?: boolean }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  client.setQueryData(["strategy-v3-authoring"], authoringJson);
  const panel = <div className="w-[350px] max-w-full bg-background text-ink">{children}</div>;
  return (
    <QueryClientProvider client={client}>
      {ruleIds ? (
        <RunRuleNames irId="strategy" runHash={null}>
          {panel}
        </RunRuleNames>
      ) : (
        panel
      )}
    </QueryClientProvider>
  );
}

const empty = (session: string, extra: Record<string, unknown> = {}): SlotRow => ({ session, data_through: session, skipped: null, traces: [], ...extra }) as SlotRow;

const signal = (session: string): SlotRow =>
  ({
    ...empty(session),
    traces: [
      {
        symbol: "MRNA",
        rules: [
          {
            id: "a1",
            status: "matched",
            read: { "row.breakout_signal": true },
            effects: [{ kind: "insight", direction: "up", period_days: 10, setup: "a1", symbol: "MRNA" }],
          },
        ],
      },
    ],
  }) as SlotRow;

const stop = (session: string): SlotRow =>
  ({
    ...empty(session),
    traces: [{ symbol: "MRNA", rules: [{ id: "r1", status: "matched", read: { "pos.stop": null }, effects: [{ kind: "set_stop", price: 98.0053 }] }] }],
  }) as SlotRow;

const order = (session: string, quantity: number, tag: string, price: number) => ({
  order_id: quantity > 0 ? 88 : 97,
  symbol: "MRNA",
  quantity,
  order_type: "moc",
  tag,
  setup: "a1",
  status: "filled",
  submitted_for: session,
  fill_price: price,
  fill_quantity: quantity,
  fees: 1,
  events: [{ status: "filled", time: `${session}T16:00:00`, message: "" }],
});

const entry = empty("2026-08-28", {
  intents: [{ symbol: "MRNA", quantity: 25, order_type: "moc", tag: "v3:e1", reason: { setup: "a1", target_quantity: 25 } }],
  unsized: [],
  side_changed: [],
  orders: [order("2026-08-28", 25, "v3:e1", 138.058995)],
});

const exit = empty("2026-09-15", {
  intents: [{ symbol: "MRNA", quantity: -25, order_type: "moc", tag: "v3:x1", reason: { setup: "a1", target_quantity: 0 } }],
  unsized: [],
  side_changed: [],
  orders: [order("2026-09-15", -25, "v3:x1", 121.4)],
});

const mrnaRows: DecisionRows = {
  universe: [],
  alpha: [signal("2026-08-19"), signal("2026-08-31"), signal("2026-09-02")],
  portfolio: [empty("2026-08-28", { allocation: { decisions: [{ symbol: "MRNA", status: "added", weight: 0.0348 }] } })],
  risk: [stop("2026-08-31"), stop("2026-09-01"), stop("2026-09-02")],
  execution: [entry, exit],
};

const read = (rows: DecisionRows, extra: Partial<Extract<TradeDecisionsView, { kind: "read" }>> = {}): TradeDecisionsView => ({
  kind: "read",
  start: "2026-08-19",
  entry: "2026-08-28",
  fromFirstFill: false,
  rows,
  partial: null,
  lastSession: "2026-12-04",
  failure: null,
  unreadable: [],
  ...extra,
});

const noop = () => undefined;

const explained = (facts: ExplainedFacts): ExplanationView => ({ kind: "explained", facts });
const mrnaTrade = tradeFacts({ trade: { ...foxaTrade, ticker: "MRNA", entry_session: "2026-08-28", exit_session: "2026-09-15" }, rows: [noStopsRow] });

/** The panel as the trade window holds it; the list opens and closes. */
function Panel({
  ticker = "MRNA",
  openedOn = "2026-08-28",
  end = "2026-09-15",
  explanation = explained(mrnaTrade),
  view = read(mrnaRows),
  strategyHash = "9f1c2ab47d",
  open = true,
}: {
  ticker?: string;
  openedOn?: string;
  end?: string | null;
  explanation?: ExplanationView;
  view?: TradeDecisionsView | null;
  strategyHash?: string | null;
  open?: boolean;
}) {
  const [listOpen, setListOpen] = useState(open);
  return (
    <TradeDecisionsPanel
      ticker={ticker}
      openedOn={openedOn}
      end={end}
      explanation={explanation}
      onRetryExplanation={noop}
      view={view}
      labels={servedRuleLabels(explanation.kind === "explained" ? explanation.facts : null)}
      strategyHash={strategyHash}
      onRetry={noop}
      listOpen={listOpen}
      onListOpen={setListOpen}
    />
  );
}

/** A FOXA trade's explanation with its list closed, as the window first shows it. */
const Foxa = ({ facts, openedOn = "2024-07-01" }: { facts: ExplainedFacts; openedOn?: string }) => (
  <Frame>
    <Panel ticker="FOXA" openedOn={openedOn} end={facts.trade.exit_session} explanation={explained(facts)} view={{ kind: "reading" }} open={false} />
  </Frame>
);

const full = tradeFacts();

export const Explained = () => <Foxa facts={full} />;
Explained.storyName = "Why: closed trade";

const secondTrade = tradeFacts({
  trade: { ...foxaTrade, entry_session: "2025-04-14", exit_session: "2025-05-20", trades_opened_in_session: 2 },
  rows: [
    { ...alphaRow, session: "2025-04-11" },
    { ...portfolioRow, session: "2025-04-11" },
    noStopsRow,
    { ...closeRow, session: "2025-05-20", decided_on: "2025-05-19" },
  ],
});
export const SecondTrade = () => <Foxa facts={secondTrade} openedOn="2025-04-14" />;
SecondTrade.storyName = "Why: second trade in the ticker";

export const LotAddedLater = () => <Foxa facts={full} openedOn="2024-08-05" />;
LotAddedLater.storyName = "Why: lot added later";

const stillOpen = tradeFacts({ trade: { ...foxaTrade, exit_session: null, open: true }, rows: [...full.rows.slice(0, -1), openRow] });
export const StillOpen = () => <Foxa facts={stillOpen} />;
StillOpen.storyName = "Why: trade still open";

export const NoStopSet = () => <Foxa facts={tradeFacts({ rows: full.rows.map((row) => (row.step === "stops" ? noStopsRow : row)) })} />;
NoStopSet.storyName = "Why: no stop set";

const NOT_RECORDED = { on: true, score: 1, gap: null, signals: [], signals_gap: "Not recorded" };
export const SignalsNotRecorded = () => (
  <Foxa facts={tradeFacts({ rows: full.rows.map((row) => (row.step === "alpha" || row.step === "close" ? { ...row, risk_switch: NOT_RECORDED } : row)) })} />
);
SignalsNotRecorded.storyName = "Why: market signals not recorded";

const trend = { field: "mkt.trend", title: "Trend", value: null, gap: "No value" };
const undecided = { ...breakout, id: "a2", label: "Pullback", status: "unknown", values: [trend, { field: "row.close", title: "Close", value: 34.2, gap: null }] };
const unlabelled = { slot: "risk", id: "r9", label: "r9", status: "matched", gap: "Not recorded", values: [] };
const noCosts = { ...buyOrder.fills[0]!, price: null, fee: null, slippage: null, slippage_bps: null, slippage_gap: "Not recorded" };
const checked = tradeFacts({
  rows: [
    { ...alphaRow, rules: [breakout, undecided] },
    { step: "orders", orders: [{ ...buyOrder, order_type: "limit_day", limit: 34, fills: [noCosts] }] },
    {
      step: "stops",
      changes: [
        { session: "2024-08-05", stop: 15.6, rule: unlabelled, split: true },
        { session: "2024-08-06", stop: null, rule: unlabelled, split: false },
      ],
      gap: null,
      text: null,
    },
    { ...closeRow, rule: unlabelled, rules: [unlabelled, { ...undecided, slot: "risk" }] },
  ],
});
export const RuleNotDecided = () => <Foxa facts={checked} />;
RuleNotDecided.storyName = "Why: a rule not decided, values missing";

export const NoSessionRecord = () => (
  <Frame>
    <Panel view={null} explanation={{ kind: "refused", words: "This run has no session record, so its trades can't be explained. Its report is still available." }} />
  </Frame>
);
NoSessionRecord.storyName = "Why: no session record";

export const ReadingWhy = () => (
  <Frame>
    <Panel explanation={{ kind: "reading" }} view={{ kind: "reading" }} open={false} />
  </Frame>
);
ReadingWhy.storyName = "Why: reading";

export const WhyFailed = () => (
  <Frame>
    <Panel explanation={{ kind: "failed", error: new ApiError("unavailable", 503, null) }} view={read({ ...mrnaRows, alpha: [] }, { start: "2026-08-28", fromFirstFill: true })} />
  </Frame>
);
WhyFailed.storyName = "Why: couldn't read, list read";

export const CantTellTrade = () => (
  <Frame>
    <Panel explanation={{ kind: "gap", gap: "not_loaded" }} />
  </Frame>
);
CantTellTrade.storyName = "Why: orders couldn't be loaded";

const SEVERAL: ExplanationView[] = [
  { kind: "gap", gap: "several_trades", session: "2024-08-05" },
  { kind: "gap", gap: "no_fill_times", session: "2024-08-05" },
  { kind: "gap", gap: "fill_order_unknown", session: "2024-08-05" },
  { kind: "gap", gap: "split_left_none", session: "2024-08-01" },
];
export const CantTellWhich = () => (
  <Frame>
    {SEVERAL.map((explanation, i) => (
      <Panel key={i} ticker="FOXA" explanation={explanation} view={{ kind: "reading" }} open={false} />
    ))}
  </Frame>
);
CantTellWhich.storyName = "Why: can't tell which trade";

export const Mrna = () => (
  <Frame>
    <Panel />
  </Frame>
);
Mrna.storyName = "MRNA trade";

export const Reading = () => (
  <Frame>
    <Panel view={{ kind: "reading" }} />
  </Frame>
);
Reading.storyName = "Reading";

export const CouldntRead = () => (
  <Frame>
    <Panel view={{ kind: "failed", error: new ApiError("fetch failed", 0, null) }} />
  </Frame>
);
CouldntRead.storyName = "Couldn't read the list";

export const NoRecord = () => (
  <Frame>
    <Panel view={{ kind: "no_record" }} />
  </Frame>
);
NoRecord.storyName = "No record";

const noRows: DecisionRows = { universe: [], alpha: [], portfolio: [], risk: [], execution: [] };

export const NoneForTheseDates = () => (
  <Frame>
    <Panel view={read(noRows, { start: "2026-08-28" })} />
  </Frame>
);
NoneForTheseDates.storyName = "None for these dates";

export const StoppedEarly = () => (
  <Frame>
    <Panel
     
      end={null}
      view={read({ ...mrnaRows, execution: [entry] }, { lastSession: "2026-09-09", failure: { session: "2026-09-10", error: "runtime error" } })}
     
     
    />
  </Frame>
);
StoppedEarly.storyName = "Run stopped early";

export const LaterPageFailed = () => (
  <Frame>
    <Panel
     
     
      view={read(mrnaRows, { partial: { error: new ApiError("unavailable", 503, null), lastRead: "2026-09-01" } })}
     
     
    />
  </Frame>
);
LaterPageFailed.storyName = "Later page failed";

export const SkippedSession = () => (
  <Frame>
    <Panel
     
     
      view={read({ ...mrnaRows, alpha: [signal("2026-08-19"), { ...empty("2026-08-20"), skipped: "" } as SlotRow] })}
     
     
    />
  </Frame>
);
SkippedSession.storyName = "Skipped session";

export const RuleUndecided = () => (
  <Frame>
    <Panel
     
     
      view={read({
        ...mrnaRows,
        alpha: [
          signal("2026-08-19"),
          { ...empty("2026-08-20"), traces: [{ symbol: "MRNA", rules: [{ id: "a1", status: "unknown", unknown: ["row.rs_rating"], effects: [] }] }] } as SlotRow,
        ],
      })}
     
     
    />
  </Frame>
);
RuleUndecided.storyName = "Rule could not be decided";

export const RuleNamesUnavailable = () => (
  <Frame ruleIds>
    <Panel view={read(mrnaRows)} strategyHash={null} />
  </Frame>
);
RuleNamesUnavailable.storyName = "Rule names unavailable";
