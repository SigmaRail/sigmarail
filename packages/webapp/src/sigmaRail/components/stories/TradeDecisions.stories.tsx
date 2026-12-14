import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";

import authoringJson from "../../../../../sigmarail-spec/tests/fixtures/editing/authoring.json";
import "../../index.css";
import { ApiError } from "../../api/httpErrors";
import { RunRuleNames } from "../runSlots/ruleNames";
import type { SlotRow } from "../runSlots/runSlotModel";
import { TradeDecisionsPanel, type TradeDecisionsView } from "../workbench/TradeDecisions";
import type { DecisionRows } from "../workbench/tradeDecisionEntries";

/* A version 3 trade's decisions in the trade window (#1212), at the trade window's side-panel width. */
export default { title: "SigmaRail/Trade window decisions (#1212)" };

function Frame({ children, ruleIds = false }: { children: ReactNode; ruleIds?: boolean }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  client.setQueryData(["strategy-v3-authoring"], authoringJson);
  const panel = <div className="w-[350px] bg-background text-ink">{children}</div>;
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
  rows,
  partial: null,
  lastSession: "2026-12-04",
  failure: null,
  unreadable: [],
  ...extra,
});

const noop = () => undefined;

export const Mrna = () => (
  <Frame>
    <TradeDecisionsPanel ticker="MRNA" end="2026-09-15" view={read(mrnaRows)} strategyHash="9f1c2ab47d" onRetry={noop} />
  </Frame>
);
Mrna.storyName = "MRNA trade";

export const Reading = () => (
  <Frame>
    <TradeDecisionsPanel ticker="MRNA" end="2026-09-15" view={{ kind: "reading" }} strategyHash="9f1c2ab47d" onRetry={noop} />
  </Frame>
);
Reading.storyName = "Reading";

export const CouldntRead = () => (
  <Frame>
    <TradeDecisionsPanel ticker="MRNA" end="2026-09-15" view={{ kind: "failed", error: new ApiError("fetch failed", 0, null) }} strategyHash="9f1c2ab47d" onRetry={noop} />
  </Frame>
);
CouldntRead.storyName = "Couldn't read";

export const NoRecord = () => (
  <Frame>
    <TradeDecisionsPanel ticker="MRNA" end="2026-09-15" view={{ kind: "no_record" }} strategyHash="9f1c2ab47d" onRetry={noop} />
  </Frame>
);
NoRecord.storyName = "No record";

const noRows: DecisionRows = { universe: [], alpha: [], portfolio: [], risk: [], execution: [] };

export const NoneForTheseDates = () => (
  <Frame>
    <TradeDecisionsPanel ticker="MRNA" end="2026-09-15" view={read(noRows, { start: "2026-08-28" })} strategyHash="9f1c2ab47d" onRetry={noop} />
  </Frame>
);
NoneForTheseDates.storyName = "None for these dates";

export const StoppedEarly = () => (
  <Frame>
    <TradeDecisionsPanel
      ticker="MRNA"
      end={null}
      view={read({ ...mrnaRows, execution: [entry] }, { lastSession: "2026-09-09", failure: { session: "2026-09-10", error: "runtime error" } })}
      strategyHash="9f1c2ab47d"
      onRetry={noop}
    />
  </Frame>
);
StoppedEarly.storyName = "Run stopped early";

export const LaterPageFailed = () => (
  <Frame>
    <TradeDecisionsPanel
      ticker="MRNA"
      end="2026-09-15"
      view={read(mrnaRows, { partial: { error: new ApiError("unavailable", 503, null), lastRead: "2026-09-01" } })}
      strategyHash="9f1c2ab47d"
      onRetry={noop}
    />
  </Frame>
);
LaterPageFailed.storyName = "Later page failed";

export const SkippedSession = () => (
  <Frame>
    <TradeDecisionsPanel
      ticker="MRNA"
      end="2026-09-15"
      view={read({ ...mrnaRows, alpha: [signal("2026-08-19"), { ...empty("2026-08-20"), skipped: "" } as SlotRow] })}
      strategyHash="9f1c2ab47d"
      onRetry={noop}
    />
  </Frame>
);
SkippedSession.storyName = "Skipped session";

export const RuleUndecided = () => (
  <Frame>
    <TradeDecisionsPanel
      ticker="MRNA"
      end="2026-09-15"
      view={read({
        ...mrnaRows,
        alpha: [
          signal("2026-08-19"),
          { ...empty("2026-08-20"), traces: [{ symbol: "MRNA", rules: [{ id: "a1", status: "unknown", unknown: ["row.rs_rating"], effects: [] }] }] } as SlotRow,
        ],
      })}
      strategyHash="9f1c2ab47d"
      onRetry={noop}
    />
  </Frame>
);
RuleUndecided.storyName = "Rule could not be decided";

export const RuleNamesUnavailable = () => (
  <Frame ruleIds>
    <TradeDecisionsPanel ticker="MRNA" end="2026-09-15" view={read(mrnaRows)} strategyHash={null} onRetry={noop} />
  </Frame>
);
RuleNamesUnavailable.storyName = "Rule names unavailable";
