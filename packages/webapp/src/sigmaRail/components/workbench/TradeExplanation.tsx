/**
 * Why the run made one trade (#1559): the run-facts `trade` view's steps, drawn from an answer
 * passed in. It works nothing out: the server decides what is recorded, and a gap, a note and a
 * rule's label read as served.
 */

import type { ReactNode } from "react";

import type {
  TradeAlphaRow,
  TradeCloseRow,
  TradeFacts,
  TradeFill,
  TradeOrder,
  TradeOrdersRow,
  TradePortfolioRow,
  TradeRiskSwitch,
  TradeRule,
  TradeScreenRow,
  TradeStep,
  TradeStopsRow,
  TradeSummary,
  TradeValue,
} from "../../api/runFacts";
import { formatDate, formatDateRange, formatMoney } from "../../lib/format";
import { sharesWords } from "../../lib/splitWords";
import { OUTCOME_WORDS, limitWords, reasonWords, statusWords, weightPct } from "../runSlots/portfolioWords";
import { decisionOutcome, orderTypeWords } from "../runSlots/runSlotModel";
import type { DecisionSlot, DecisionWords } from "./tradeDecisionEntries";

type Words = Pick<DecisionWords, "rule" | "valueRead">;

const SLOT_RULE: Record<string, string> = {
  universe: "Universe rule",
  alpha: "Alpha rule",
  portfolio: "Portfolio rule",
  risk: "Risk rule",
  execution: "Execution rule",
};

const money = (v: number | null | undefined) => formatMoney(v, { digits: 2 });
const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
const known = <T,>(value: T | null | undefined): value is T => value != null;

/** The view's label; for a rule it has none for, the strategy's own when it can be read, else the id. */
function ruleLabel(rule: TradeRule, words: Words): string {
  if (rule.label !== rule.id || !rule.slot) return rule.label;
  const said = words.rule(rule.slot as DecisionSlot, rule.id);
  return said === `rule ${rule.id}` ? rule.id : said;
}

function valueText(value: TradeValue, words: Words): string {
  const read = words.valueRead(value.field, value.value);
  return `${value.title ?? read.label}: ${value.gap ?? read.value}`;
}

function Line({ children }: { children: ReactNode }) {
  return <p className="break-words">{children}</p>;
}

/** The values a rule read, or why they, or the rule itself, have none. */
function RuleValues({ rule, words }: { rule: TradeRule; words: Words }) {
  const values = rule.values ?? [];
  return (
    <>
      {rule.gap ? <Line>{rule.status === "skipped" ? rule.gap : `Values it read: ${rule.gap}`}</Line> : null}
      {values.length ? <Line>{values.map((value) => valueText(value, words)).join(" · ")}</Line> : null}
    </>
  );
}

function RuleLines({ rule, result, words }: { rule: TradeRule; result?: string; words: Words }) {
  return (
    <div>
      <Line>
        {(rule.slot && SLOT_RULE[rule.slot]) || "Rule"}: <span className="font-semibold text-ink">{ruleLabel(rule, words)}</span>
        {result ? ` (${result})` : null}
      </Line>
      <RuleValues rule={rule} words={words} />
    </div>
  );
}

/** A checked rule's result; one passed over has its recorded reason instead. */
const CHECKED: Record<string, string | undefined> = { matched: "matched", unknown: "could not be decided", skipped: undefined };

/** The checked rules, but for those whose condition was simply false. */
function TracedRules({ rules, words }: { rules: TradeRule[]; words: Words }) {
  return (
    <>
      {rules
        .filter((rule) => rule.status != null && rule.status in CHECKED)
        .map((rule) => (
          <RuleLines key={`${rule.slot}-${rule.id}`} rule={rule} result={CHECKED[rule.status!]} words={words} />
        ))}
    </>
  );
}

function scoreText(score: number): string {
  const text = String(Math.round(score * 100) / 100);
  return text.includes(".") ? text : `${text}.0`;
}

/**
 * The one gap every market signal carries, when none of them has a value. The switch's own score
 * is on the line above, so a lone "Risk-off score: Not recorded" under "score 1.0" reads as if it
 * denied it; the gap is said once, of the signals.
 */
function sharedGap(signals: TradeValue[] | null): string | null {
  const gap = signals?.[0]?.gap ?? null;
  return gap != null && signals!.every((signal) => signal.gap === gap) ? gap : null;
}

function RiskSwitchLines({ state, words }: { state: TradeRiskSwitch | null; words: Words }) {
  if (!state) return null;
  const on = state.on == null ? "Not recorded" : state.on ? "on" : "off";
  const signalsGap = state.signals_gap ?? sharedGap(state.signals);
  return (
    <>
      <Line>
        {state.score != null ? `Risk switch: ${on} (score ${scoreText(state.score)})` : `Risk switch: ${on}. Score: ${state.gap ?? "No value"}`}
      </Line>
      {signalsGap ? (
        <Line>Market signals: {signalsGap}</Line>
      ) : state.signals?.length ? (
        <Line>Market signals: {state.signals.map((signal) => valueText(signal, words)).join(" · ")}</Line>
      ) : null}
    </>
  );
}

function Step({ title, session, children }: { title: string; session?: string | null; children: ReactNode }) {
  return (
    <section className="rounded border border-line/70 px-2.5 py-2 text-[10px] text-ink-muted" data-testid="trade-step">
      <div className="flex flex-wrap items-baseline justify-between gap-x-2">
        <h3 className="text-xs font-semibold text-heading">{title}</h3>
        {session ? <time className="text-[9px]" dateTime={session}>{formatDate(session)}</time> : null}
      </div>
      <div className="mt-1 min-w-0 space-y-1">{children}</div>
    </section>
  );
}

function Part({ title, session, children }: { title: string; session: string | null; children: ReactNode }) {
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-baseline justify-between gap-x-2">
        <h4 className="text-xs font-semibold text-heading">{title}</h4>
        {session ? <time className="text-[9px]" dateTime={session}>{formatDate(session)}</time> : null}
      </div>
      {children}
    </div>
  );
}

function Picked({ screen, alpha, words }: { screen?: TradeScreenRow; alpha?: TradeAlphaRow; words: Words }) {
  return (
    <Step title="Why it was picked">
      {screen ? (
        <Part title="Universe" session={screen.session}>
          <Line>In the Universe: {screen.included == null ? "Not recorded" : screen.included ? "yes" : "no"}</Line>
          {screen.row_gap ? <Line>Screen values: {screen.row_gap}</Line> : null}
          <TracedRules rules={screen.rules} words={words} />
        </Part>
      ) : null}
      {alpha ? (
        <Part title="Alpha" session={alpha.session}>
          <Line>Setup: {alpha.setup ?? "Not recorded"}</Line>
          {alpha.gap ? <Line>Rule: {alpha.gap}</Line> : null}
          <TracedRules rules={alpha.rules} words={words} />
          <RiskSwitchLines state={alpha.risk_switch} words={words} />
        </Part>
      ) : null}
    </Step>
  );
}

/** "20% of equity", "100 shares"; null when neither is recorded. */
function sizeText(weight: number | null | undefined, quantity: number | null | undefined): string | null {
  const parts = [weight != null ? `${weightPct(weight)} of equity` : null, quantity != null ? sharesWords(Math.abs(quantity)) : null];
  return parts.filter(known).join(", ") || null;
}

function limitDecisionText(decision: Record<string, unknown>): string {
  const status = String(decision.status ?? "");
  const weight = typeof decision.weight === "number" ? decision.weight : null;
  const outcome = decisionOutcome(status, weight);
  const said = outcome ? OUTCOME_WORDS[outcome] : capital(statusWords(status));
  const reason = typeof decision.reason === "string" && decision.reason ? ` ${capital(reasonWords(decision.reason))}.` : "";
  const weighted = weight != null && outcome !== "skipped" && outcome !== "exited";
  return `${said}${weighted ? ` at ${weightPct(weight)} of equity` : ""}.${reason}`;
}

function HowMuch({ row, words }: { row: TradePortfolioRow; words: Words }) {
  const limits = limitWords(row.limits);
  return (
    <Step title="How much to buy" session={row.session}>
      <Line>Size the rule asked for: {sizeText(row.requested_weight, row.requested_quantity) ?? row.requested_gap ?? "No value"}</Line>
      <Line>Target: {sizeText(row.target_weight, row.target_quantity) ?? row.gap ?? "No value"}</Line>
      {row.limited_by == null ? (
        <Line>Limits: {row.limited_by_gap ?? "Not recorded"}</Line>
      ) : row.limited_by.length === 0 ? (
        <Line>No limit cut this target.</Line>
      ) : (
        <>
          {row.limited_by.map((decision, i) => (
            <Line key={i}>{limitDecisionText(decision)}</Line>
          ))}
          {limits.length ? <Line>Limits: {limits.join("; ")}.</Line> : null}
        </>
      )}
      <TracedRules rules={row.rules} words={words} />
      <RiskSwitchLines state={row.risk_switch} words={words} />
    </Step>
  );
}

/** The dollars and the basis points, each as recorded; when only one is, the other says it isn't. */
function slippageText({ slippage, slippage_bps, slippage_gap }: TradeFill): string {
  const bps = slippage_bps == null ? null : `${slippage_bps.toFixed(1)} bps`;
  if (slippage == null) return bps ? `Slippage ${bps}. Dollar amount: Not recorded.` : `Slippage: ${slippage_gap ?? "Not recorded"}.`;
  return bps ? `Slippage ${money(slippage)} (${bps}).` : `Slippage ${money(slippage)}. Basis points: Not recorded.`;
}

/** "Filled 100 shares at $34.50 on 1 Jul 2024; fees $1.00."; a value the run lacks follows it by name. */
function fillText(fill: TradeFill): string {
  const shares = fill.quantity == null ? "" : ` ${sharesWords(Math.abs(fill.quantity))}`;
  const price = fill.price == null ? "" : ` at ${money(fill.price)}`;
  const fees = fill.fee == null ? "" : `; fees ${money(fill.fee)}`;
  return [
    `Filled${shares}${price} on ${formatDate(fill.time.slice(0, 10))}${fees}.`,
    fill.quantity == null ? "Shares: Not recorded." : null,
    fill.price == null ? "Price: Not recorded." : null,
    fill.fee == null ? "Fees: Not recorded." : null,
    slippageText(fill),
  ]
    .filter(known)
    .join(" ");
}

function OrderLines({ order, words }: { order: TradeOrder; words: Words }) {
  const type = order.order_type ? orderTypeWords(order.order_type) : null;
  const target = sizeText(order.target_weight, order.target_quantity);
  return (
    <li className="space-y-1" data-testid="trade-order">
      <Line>
        <span className="font-semibold text-ink">
          {order.quantity < 0 ? "Sell" : "Buy"} {sharesWords(Math.abs(order.quantity))}
        </span>
        {type ? `, ${type.charAt(0).toLowerCase()}${type.slice(1)}` : ""}.
        {order.limit != null ? ` Limit price: ${money(order.limit)}.` : ""}
        {order.stop != null ? ` Stop price: ${money(order.stop)}.` : ""}
      </Line>
      {target ? <Line>Target after this order: {target}</Line> : null}
      {order.traced_rules.length > 1 ? (
        <Line>More than one rule could have led to this order, and the run doesn't record which.</Line>
      ) : order.decided_by_gap ? (
        <Line>Rule: {order.decided_by_gap}</Line>
      ) : null}
      {(order.decided_by ? [order.decided_by] : order.traced_rules).map((rule) => (
        <RuleLines key={`${rule.slot}-${rule.id}`} rule={rule} words={words} />
      ))}
      {order.rule ? <RuleLines rule={order.rule} words={words} /> : null}
      {order.fills.map((fill, i) => (
        <Line key={i}>{fillText(fill)}</Line>
      ))}
    </li>
  );
}

function Stops({ row, words }: { row: TradeStopsRow; words: Words }) {
  return (
    <Step title="Stops">
      {row.text ? <Line>{row.text}</Line> : null}
      {row.changes.map((change, i) => (
        <div key={i}>
          <Line>
            {formatDate(change.session)}: {change.stop == null ? "no stop in force" : `stop in force ${money(change.stop)}`}
            {change.split ? ", after a split" : ""}
          </Line>
          {change.rule ? <RuleLines rule={change.rule} words={words} /> : change.stop != null ? <Line>Rule: Not recorded</Line> : null}
        </div>
      ))}
      {row.gap ? <Line>Stops: {row.gap}</Line> : null}
    </Step>
  );
}

function Close({ row, failedOn, words }: { row: TradeCloseRow; failedOn: string | null; words: Words }) {
  const several = row.rule == null && row.rules.length > 1;
  const namedRule = row.how === "rule" ? row.rule : null;
  const others = row.rules.filter((rule) => rule.id !== row.rule?.id || rule.slot !== row.rule?.slot);
  return (
    <Step title="What closed the trade" session={row.session}>
      {row.text ? <Line>{row.text}</Line> : null}
      {row.how === "open" && failedOn ? <Line>The run stopped with an error on {formatDate(failedOn)}.</Line> : null}
      {row.how === "stop" && row.stop != null ? <Line>Its stop, set at {money(row.stop)}, sold it.</Line> : null}
      {namedRule ? (
        <Line>
          Sold by the rule “{ruleLabel(namedRule, words)}”, decided on {formatDate(row.decided_on)}.
        </Line>
      ) : null}
      {several ? <Line>More than one rule could have closed this trade, and the run doesn't record which.</Line> : null}
      {row.gap && !several ? <Line>Rule: {row.gap}</Line> : null}
      {namedRule ? <RuleValues rule={namedRule} words={words} /> : row.rule ? <RuleLines rule={row.rule} words={words} /> : null}
      <TracedRules rules={others} words={words} />
      <RiskSwitchLines state={row.risk_switch} words={words} />
    </Step>
  );
}

/** The trade's days, which of several it is, and any served note. */
function TradeLines({ trade, openedOn }: { trade: TradeSummary; openedOn: string }) {
  const entered = formatDate(trade.entry_session);
  return (
    <div className="mt-1 space-y-1 text-[10px] text-ink-muted">
      <p className="text-ink">{trade.exit_session ? formatDateRange(trade.entry_session, trade.exit_session) : `${entered}, still open`}</p>
      {openedOn > trade.entry_session ? (
        <p>
          This lot was bought on {formatDate(openedOn)}, in a trade that opened on {entered}. The whole trade is explained here.
        </p>
      ) : null}
      {trade.trades_opened_in_session > 1 ? (
        <p>
          {trade.trades_opened_in_session} trades in {trade.ticker} opened on {entered}. This explains the first, which may not be the row you opened.
        </p>
      ) : null}
      {trade.note ? <p>{trade.note}</p> : null}
    </div>
  );
}

/** One trade's explanation. `openedOn` is the day the opened row's own shares were bought. */
export function TradeExplanation({
  facts,
  openedOn,
  words,
}: {
  facts: TradeFacts & { trade: TradeSummary };
  openedOn: string;
  words: Words;
}) {
  const step = <K extends TradeStep["step"]>(name: K) =>
    facts.rows.find((row): row is Extract<TradeStep, { step: K }> => row.step === name);
  const screen = step("screen");
  const alpha = step("alpha");
  const portfolio = step("portfolio");
  const orders: TradeOrdersRow | undefined = step("orders");
  const stops = step("stops");
  const close = step("close");
  return (
    <div data-testid="trade-explanation">
      <TradeLines trade={facts.trade} openedOn={openedOn} />
      <div className="mt-2 space-y-2">
        {screen || alpha ? <Picked screen={screen} alpha={alpha} words={words} /> : null}
        {portfolio ? <HowMuch row={portfolio} words={words} /> : null}
        {orders ? (
          <Step title="Orders and fills">
            <ol className="space-y-2">
              {orders.orders.map((order, i) => (
                <OrderLines key={`${order.order_id}-${i}`} order={order} words={words} />
              ))}
            </ol>
          </Step>
        ) : null}
        {stops ? <Stops row={stops} words={words} /> : null}
        {close ? <Close row={close} failedOn={facts.failure?.session ?? null} words={words} /> : null}
      </div>
    </div>
  );
}
