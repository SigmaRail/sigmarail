/**
 * runFacts: the one reader of a version 3 run's results (ADR 0061 rule 4). Studio sends the same
 * query document as the SigmaRail MCP tool GetSigmaRailRunFacts
 * (packages/mcp-server/operations/get-sigmarail-run-facts.graphql), so both show the same numbers.
 */

import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";

export const RUN_FACTS_QUERY = `query GetSigmaRailRunFacts($tenantId: ID!, $run: String!, $view: String!, $from: String, $to: String, $tickers: [String!], $cursor: String, $entrySession: String) {
  runFacts(tenantId: $tenantId, run: $run, view: $view, from: $from, to: $to, tickers: $tickers, cursor: $cursor, entrySession: $entrySession)
}`;

export const RUN_FACTS_VIEWS = ["overview", "universe", "alpha", "portfolio", "risk", "execution"] as const;
/** The paged views. The one-trade view, "trade", has its own request and answer below. */
export type RunFactsView = (typeof RUN_FACTS_VIEWS)[number];

export type RunFactsRequest = {
  run: string;
  view: RunFactsView;
  /** First session to read, YYYY-MM-DD. */
  from?: string;
  /** Last session to read, YYYY-MM-DD. */
  to?: string;
  /** Slot views only: keep these tickers' rows. */
  tickers?: string[];
  /** The previous page's `next_cursor`. */
  cursor?: string;
};

/** One page of a run view. Rows follow the view; see sigmarail.features.run_facts. */
export type RunFacts = {
  run_id: string;
  view: RunFactsView;
  source: string;
  sessions_total: number;
  first_session: string | null;
  last_session: string | null;
  from: string | null;
  to: string | null;
  next_cursor: string | null;
  page_limit: number;
  tickers: string[] | null;
  rows: Array<Record<string, unknown>>;
  evidence?: { status: string; sign_off_id: string | null; note?: string } | null;
  run_spec?: Record<string, unknown> | null;
  failure?: Record<string, unknown>;
  /** Paper runs: sessions whose record exists but can't be trusted, left out of `rows`. */
  unreadable?: RunFactsUnreadable[];
};

/** A value the run recorded, or the words for why there is none ("Not recorded", "No value"). */
export type TradeValue = { field: string; title: string | null; value: unknown; gap: string | null };

/** A rule named by a trade's step. Only a traced rule carries a status, its values and effects. */
export type TradeRule = {
  /** Null for a stop whose rule the run doesn't place in a slot. */
  slot: string | null;
  id: string;
  /** The rule's label in the strategy version the run used; its ID when it has none. */
  label: string;
  status?: string | null;
  gap?: string | null;
  values?: TradeValue[];
};

export type TradeRiskSwitch = {
  on: boolean | null;
  score: number | null;
  gap: string | null;
  signals: TradeValue[] | null;
  signals_gap: string | null;
};

export type TradeScreenRow = {
  step: "screen";
  session: string | null;
  row_gap: string | null;
  included: boolean | null;
  rules: TradeRule[];
};

export type TradeAlphaRow = {
  step: "alpha";
  /** The signal's session; null when the run doesn't record one for this trade. */
  session: string | null;
  setup: string | null;
  setup_source: string;
  rule: TradeRule | null;
  gap: string | null;
  rules: TradeRule[];
  risk_switch: TradeRiskSwitch | null;
};

export type TradePortfolioRow = {
  step: "portfolio";
  session: string | null;
  requested_weight: number | null;
  requested_quantity: number | null;
  requested_gap: string | null;
  target_weight: number | null;
  target_quantity: number | null;
  gap: string | null;
  limited_by: Array<Record<string, unknown>> | null;
  limited_by_gap: string | null;
  limits: Record<string, unknown> | null;
  rules: TradeRule[];
  risk_switch: TradeRiskSwitch | null;
};

export type TradeFill = {
  time: string;
  quantity: number | null;
  price: number | null;
  fee: number | null;
  slippage: number | null;
  slippage_bps: number | null;
  slippage_gap: string | null;
};

export type TradeOrder = {
  order_id: number | string | null;
  session: string;
  order_type: string | null;
  status: string | null;
  quantity: number;
  limit: number | null;
  stop: number | null;
  target_weight: number | null;
  target_quantity: number | null;
  decided_by: TradeRule | null;
  decided_by_gap: string | null;
  traced_rules: TradeRule[];
  rule: TradeRule | null;
  fills: TradeFill[];
};

export type TradeOrdersRow = { step: "orders"; orders: TradeOrder[] };

export type TradeStopChange = { session: string; stop: number | null; rule: TradeRule | null; split: boolean };

export type TradeStopsRow = { step: "stops"; changes: TradeStopChange[]; gap: string | null; text: string | null };

export type TradeCloseRow = {
  step: "close";
  session: string | null;
  decided_on: string | null;
  how: "open" | "delisted" | "stop" | "rule" | null;
  stop: number | null;
  rule: TradeRule | null;
  rules: TradeRule[];
  risk_switch: TradeRiskSwitch | null;
  gap: string | null;
  text: string | null;
};

export type TradeStep = TradeScreenRow | TradeAlphaRow | TradePortfolioRow | TradeOrdersRow | TradeStopsRow | TradeCloseRow;

export type TradeSummary = {
  ticker: string;
  entry_session: string;
  exit_session: string | null;
  open: boolean;
  setup: string | null;
  trades_opened_in_session: number;
  trade_shown: number;
  strategy_copy: boolean;
  note: string | null;
};

/** The `trade` view: why the run opened and closed one trade (ADR 0147). It isn't paged. */
export type TradeFacts = {
  run_id: string;
  view: "trade";
  source: string;
  /** Null when the run has no session record. */
  sessions_total: number | null;
  last_session: string | null;
  /** Why there is no trade to explain, in words to show as they are. */
  reason: string | null;
  trade: TradeSummary | null;
  /** The trade's steps, in order. */
  rows: TradeStep[];
  failure?: { session?: string; error?: string };
};

export type TradeFactsRequest = {
  run: string;
  view: "trade";
  tickers: [string];
  /** The session of the trade's first fill, YYYY-MM-DD. */
  entrySession: string;
};

/** The reader's own refusal: `message` is its sentence, to show as it is. */
export class RunFactsRefusal extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "RunFactsRefusal";
  }
}

/** The refusal's code, or null for a read that failed. */
export function refusalCode(error: unknown): string | null {
  return error instanceof RunFactsRefusal ? error.code : null;
}

export type RunFactsUnreadable = { session?: string; line?: number; reason: string };

type GraphQLResponse = { data?: { runFacts?: unknown }; errors?: Array<{ message?: string }> };

export function runFactsVariables(tenantId: string, request: RunFactsRequest | TradeFactsRequest): Record<string, unknown> {
  if (request.view === "trade") {
    return {
      tenantId,
      run: request.run,
      view: request.view,
      from: null,
      to: null,
      tickers: request.tickers,
      cursor: null,
      entrySession: request.entrySession,
    };
  }
  return {
    tenantId,
    run: request.run,
    view: request.view,
    from: request.from ?? null,
    to: request.to ?? null,
    tickers: request.tickers?.length ? request.tickers : null,
    cursor: request.cursor ?? null,
  };
}

export async function fetchRunFacts(request: RunFactsRequest): Promise<RunFacts>;
export async function fetchRunFacts(request: TradeFactsRequest): Promise<TradeFacts>;
export async function fetchRunFacts(request: RunFactsRequest | TradeFactsRequest): Promise<RunFacts | TradeFacts> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ query: RUN_FACTS_QUERY, variables: runFactsVariables(tenantId, request) }),
  });
  const payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) {
    throw new Error(payload.errors.map((error) => error.message || "GraphQL request failed").join("; "));
  }
  const facts = payload?.data?.runFacts as ((RunFacts | TradeFacts) & { error?: string; code?: string }) | undefined;
  if (!facts) throw new Error("The GraphQL server returned no run facts");
  if (facts.code) throw new RunFactsRefusal(facts.code, facts.error || facts.code);
  return facts;
}
