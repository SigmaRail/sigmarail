/**
 * Storybook fixtures for Learn mode (#684). Example data only: the Spec example
 * `trend-template-breakout` and its run 4e0c5bef-135c-58a1-9425-6c791310a93c (2025-06-02 to
 * 2025-06-30), as the guided-walk mockup shows them.
 *
 * The teaching text below stands in for what the Spec will serve (ADR 0081 slot `fixed`, ADR
 * 0082 field and action text, ADR 0083 glossary) and has exactly those shapes. It lives only
 * here, in a Storybook fixture (principle 8): the app shows nothing it doesn't get from the Spec.
 * Field meanings and action docs already served today come from the Spec's authoring fixture.
 */
import type { BacktestReport, ClosedTradeItem } from "../../types";
import type { SpecTeaching } from "../specContent";

export const RUN_ID = "4e0c5bef-135c-58a1-9425-6c791310a93c";

export const WALK_TEACHING: SpecTeaching = {
  slots: [
    {
      slot: "universe",
      title: "1 Universe",
      question: "Which stocks should this strategy consider at all?",
      fixed: [
        { id: "exclude-wins", text: "A row any matching rule excludes is left out, even if another includes it. A query row left out reads row.in_universe false in later slots.", records: ["0081", "0006"] },
      ],
      see_also: ["glossary:slot", "slot:alpha"],
    },
    {
      slot: "alpha",
      title: "2 Alpha",
      question: "Which of them show the setup you trade, today?",
      fixed: [
        { id: "insight-life", text: "An insight lives period_days decisions, rounded half to even (2.5 gives 2), at least one, counting the one that made it; it carries over until then. When it ends, or the symbol leaves the universe, nothing is sold.", records: ["0081", "0040"] },
      ],
      see_also: ["glossary:insight", "slot:portfolio"],
    },
    {
      slot: "portfolio",
      title: "3 Portfolio",
      question: "How much of each should you hold?",
      fixed: [
        { id: "unknown-sorts-last", text: "A candidate whose sort value is unknown goes after every known one.", records: ["0081", "0013"] },
      ],
      see_also: ["model:allocation.max_positions", "slot:risk"],
    },
    {
      slot: "risk",
      title: "4 Risk",
      question: "Which positions should you cut or protect?",
      fixed: [
        { id: "fraction-scales", text: "exit_fraction f multiplies the Portfolio's new target weight by 1 − f. With no new weight, with a share target or without a price, it sells floor(shares × f) of the share target or the position. A full Portfolio exit stays full. Several fractions apply in rule order.", records: ["0081"] },
        { id: "stop-rerun", text: "When set_stop changes a stop, the Risk rules not yet matched run again on it; a rule matches at most once per decision.", records: ["0081"] },
        { id: "pause", text: "A pause applies from the decision that sets it: new entries are dropped and a raise is held at the current weight.", records: ["0081", "0033"] },
      ],
      see_also: ["glossary:stop", "glossary:cooldown", "glossary:priority"],
    },
    {
      slot: "execution",
      title: "5 Execution",
      question: "How should each change reach the market?",
      fixed: [
        { id: "whole-shares", text: "A weight target becomes whole shares, rounded down: weight × equity ÷ the data date's close.", records: ["0081"] },
        { id: "pending", text: "A symbol with a pending order gets no new order.", records: ["0081"] },
      ],
      see_also: ["glossary:decision"],
    },
  ],
  glossary: [
    { id: "strategy", term: "Strategy", definition: "A document with five fixed slots, in order: Universe, Alpha, Portfolio, Risk and Execution. Each slot asks one question and answers it with rules.", records: ["0009", "0025"], see_also: ["slot", "rule"], example: "Trend template breakout with a risk ladder: 10 rules across the five slots." },
    { id: "slot", term: "Slot", definition: "One of the five steps every decision passes through, always in the same order. Each slot reads what the one before it handed on and allows only its own actions.", records: ["0009", "0054"], see_also: ["rule", "action"], example: "A stock reaches Risk only if Universe kept it, Alpha gave it an insight and Portfolio set a target." },
    { id: "document", term: "Strategy settings", definition: "What every slot shares: the strategy's name, when it decides, its parameters and its definitions.", records: ["0009"], see_also: ["param", "def", "decision"] },
    { id: "rule", term: "Rule", definition: "A condition (when) and the actions it takes (then). Rules in a slot run highest priority first.", records: ["0005", "0006"], see_also: ["condition", "action", "priority", "once"], example: "r0: when a stop is set and the last close is below it, sell all the shares and start a 10-session cooldown." },
    { id: "condition", term: "Condition (when)", definition: "The true-or-false question a rule asks. The rule acts only when the answer is exactly true: false and unknown both mean it does nothing.", records: ["0003", "0005"], see_also: ["check", "unknown", "action"], example: "r0 asks: is a stop known, and is the last close below it?" },
    { id: "check", term: "Check", definition: "One part of a condition. With all, every check must be true; with any, one is enough.", records: ["0005"], see_also: ["condition", "unknown"] },
    { id: "action", term: "Action (then)", definition: "What a rule does when its condition is true. Each slot allows its own actions; Check refuses any other.", records: ["0005", "0054"], see_also: ["terminal", "rule"], example: "r0 has two: exit_fraction 1 (sell all) and cooldown 10." },
    { id: "terminal", term: "Terminal action", definition: "An action that ends the slot's rules for that stock in that session: lower rules are skipped. An insight, an exit, and selling a fraction of 1 are terminal; setting a stop, a cooldown, a target or selling part are not.", records: ["0040"], see_also: ["priority", "action"] },
    { id: "priority", term: "Priority", definition: "Rules run highest priority first. A terminal action stops the lower rules for that stock in that session.", records: ["0006"], see_also: ["terminal", "once"], example: "Risk: r0 40, r1 30, r2 20, r3 10, r4 0. On 06-11 r0 sold RBRK, so r1 to r4 were skipped." },
    { id: "once", term: "Once per position", definition: "A rule that fires at most once in the life of each position. Later sessions skip it.", records: ["0012"], see_also: ["priority", "rule"], example: "r2 moves the stop to breakeven once; r3 sells a third once." },
    { id: "no_match", term: "When no rule matches", definition: "What a slot does for a stock no rule matched. Execution is the exception: every target must match an order rule, or the run stops.", records: ["0006", "0054"], see_also: ["rule"] },
    { id: "param", term: "Parameter", definition: "A named number declared once for the strategy, with a range a test may try. Rules read it as param.name; it is never unknown.", records: ["0009"], see_also: ["def"] },
    { id: "def", term: "Definition", definition: "A named expression written once and used by any rule as def.name. Check pastes it in where it is used, so it means the same in every rule.", records: ["0009"], see_also: ["param"] },
    { id: "field", term: "Field", definition: "A value a rule reads, named namespace.field: row for the stock's data, pos for the open position, acct for the account.", records: ["0021", "0082"], see_also: ["unknown"] },
    { id: "unknown", term: "Unknown", definition: "A value the data doesn't have. A condition that reads it is neither true nor false, and the rule doesn't fire.", records: ["0003"], see_also: ["condition"] },
    { id: "insight", term: "Insight", definition: "Alpha's note that a stock shows a setup: a direction, how many sessions it lives, and an optional confidence and weight. It buys nothing itself, and when it expires nothing is sold.", records: ["0040"], see_also: ["slot"], example: "a1 gives an up insight for 5 sessions when the stock makes a breakout." },
    { id: "stop", term: "Stop", definition: "A price stored for a position. Here it is a note, not an order at the broker: a Risk rule compares the previous close with it, and the sale fills at the next open, often below the stop.", records: ["0015", "0078"], see_also: ["r", "cooldown"], example: "RBRK's stop was $92.82; it closed at $87.55 on 06-10 and sold at $87.51 on 06-11." },
    { id: "r", term: "R (R-multiple)", definition: "A trade's gain in units of its first risk: (last close − entry price) ÷ (entry price − first stop).", records: ["0012"], see_also: ["stop"] },
    { id: "cooldown", term: "Cooldown", definition: "A count of sessions stored for a stock after an exit. It blocks nothing by itself; only rules that read sym.cooldown_active change.", records: ["0012"], see_also: ["stop"] },
    { id: "decision", term: "Decision time", definition: "SigmaRail decides before each session's open, on data through the previous session's close. Orders placed then fill at that session's open.", records: ["0015"], see_also: ["document"], example: "RBRK was chosen on the 06-02 close and bought at the 06-03 open." },
    { id: "total_return", term: "Total return", definition: "How much the account grew over the run, after costs, next to the benchmark over the same sessions.", records: ["0042"], see_also: ["max_drawdown", "revision"], example: "$100,000 became $113,585 (+13.58%), against +4.55% for SPY. 20 sessions is too short to judge." },
    { id: "max_drawdown", term: "Worst drawdown", definition: "The largest fall of the account from a previous high, as a share of that high.", records: ["0042"], see_also: ["total_return"] },
    { id: "win_rate", term: "Win rate", definition: "The share of closed trades that made money, before fees. Open positions don't count.", records: ["0042"], see_also: ["trade"] },
    { id: "revision", term: "Strategy revision", definition: "The fingerprint of the strategy as it ran. Two runs compare only when their revisions and settings match.", records: ["0042"], see_also: ["total_return"] },
    { id: "trade", term: "Trade", definition: "One purchase and the sales that closed it. A partial sale closes part of a trade; the rest stays open.", records: ["0042"], see_also: ["why", "win_rate"] },
    { id: "why", term: "Why?", definition: "A trade walked back through the five slots: the rule that bought, the rule that sold, the values each compared and the setting each came from.", records: ["0042", "0061"], see_also: ["trade", "stop", "priority"], example: "RBRK: p1 bought 134 shares at the 06-03 open; r0 sold them at the 06-11 open, $87.51, below the $92.82 stop, because the close on 06-10 was under it." },
  ],
  namespaces: [
    { ns: "row", title: "Universe fields", meaning: "The fields the Universe query returns for a stock on the data date." },
    { ns: "pos", title: "Position", meaning: "The open holding of this stock: its shares, entry price, stop and gain." },
    { ns: "acct", title: "Account", meaning: "The whole account: equity, cash and how much is invested." },
    { ns: "cand", title: "Candidate", meaning: "The insight that put this stock in front of Portfolio." },
    { ns: "param", title: "Parameters", meaning: "The strategy's named numbers." },
    { ns: "def", title: "Definitions", meaning: "The strategy's named expressions." },
    { ns: "mkt", title: "Market", meaning: "Market-wide values on the data date." },
    { ns: "regime", title: "Regime", meaning: "The market regime on the data date." },
    { ns: "order", title: "Orders", meaning: "Orders for this stock still working." },
    { ns: "sym", title: "Symbol state", meaning: "What the strategy stored for this stock, such as a cooldown." },
    { ns: "grp", title: "Group", meaning: "Totals for the stock's group, such as its sector." },
  ],
  models: [
    { model: "allocation", name: "order_by", title: "Candidate order", meaning: "The order new candidates are taken in while the limits allow. Holdings come first.", records: ["0013"] },
    { model: "allocation", name: "max_positions", title: "Most positions", unit: "count", meaning: "The most stocks held at once. A candidate that would go past it is skipped.", records: ["0013"], see_also: ["model:allocation.overflow"] },
    { model: "allocation", name: "max_weight", title: "Most in one stock", unit: "fraction", meaning: "The largest share of equity one stock may take.", records: ["0013"] },
    { model: "allocation", name: "max_exposure", title: "Most invested", unit: "fraction", meaning: "The largest share of equity invested at once.", records: ["0013"] },
    { model: "allocation", name: "cash_buffer", title: "Cash kept", unit: "fraction", meaning: "The share of equity always left in cash.", records: ["0013"] },
    { model: "allocation", name: "overflow", title: "Overflow", meaning: "What allocation does when new targets add up to more than the room. scale shrinks all new targets to fit; skip drops the first that doesn't fit and every candidate after it.", records: ["0013"] },
    { model: "schedule", name: "minutes", title: "Decision time", unit: "minutes", meaning: "How many minutes before the open the strategy decides, on the previous session's data.", records: ["0015"], see_also: ["glossary:decision"] },
    { model: "run", name: "period", title: "Run period", meaning: "The first and last session the run covers.", records: ["0042"] },
    { model: "run", name: "start_equity", title: "Starting equity", unit: "dollars", meaning: "The account's value on the first session.", records: ["0042"] },
    { model: "run", name: "costs", title: "Costs", meaning: "The commission and slippage charged on every fill. A run setting, not part of the strategy: compare runs only when they match.", records: ["0042"], see_also: ["glossary:total_return"] },
    { model: "run", name: "benchmark", title: "Benchmark", meaning: "The fund the run is compared with over the same sessions.", records: ["0042"] },
  ],
  actions: [
    { type: "insight", title: "Insight", meaning: "Gives the stock an insight: a direction and how many sessions it lives. Terminal: lower Alpha rules don't run for it.", records: ["0040"], see_also: ["glossary:insight", "glossary:terminal"] },
  ],
};

export const RUN_REPORT: BacktestReport = {
  run_id: RUN_ID,
  ir_id: "trend-template-breakout",
  period: { start: "2025-06-02", end: "2025-06-30" },
  status: "completed",
  metrics: {
    total_return: 0.1358,
    benchmark_return: 0.0455,
    relative_return: 0.0903,
    max_drawdown: -0.03,
    win_rate: 0.5,
    start_equity: 100000,
  },
  costs: { stated: true, commission_per_share: 0.005, commission_minimum: 1, slippage_bps: 5, totals: { commission: 16.81 } },
  metric_metadata: { benchmark: { ticker: "SPY", status: "ok" } },
  provenance: { ir_content_hash: "e44ba8b1c0de4f3a9b2d" },
} as BacktestReport;

const trade = (t: Partial<ClosedTradeItem> & Pick<ClosedTradeItem, "id" | "symbol" | "entry_time" | "entry_price" | "quantity" | "profit_loss" | "return_pct">): ClosedTradeItem => ({
  direction: "Long",
  is_win: t.profit_loss >= 0,
  status: t.exit_time ? "CLOSED" : "OPEN",
  ...t,
});

export const CLOSED_TRADES: ClosedTradeItem[] = [
  trade({ id: "rbrk-1", symbol: "RBRK", entry_time: "2025-06-03T13:30:00Z", exit_time: "2025-06-11T13:30:00Z", entry_price: 99.85, exit_price: 87.51, quantity: 134, profit_loss: -1654, return_pct: -0.124, duration: "8" }),
  trade({ id: "rgc-1", symbol: "RGC", entry_time: "2025-06-03T13:30:00Z", exit_time: "2025-06-30T13:30:00Z", entry_price: 19.69, exit_price: 16.66, quantity: 113, profit_loss: 1781, return_pct: 0.79, duration: "27" }),
];

export const OPEN_TRADES: ClosedTradeItem[] = [
  trade({ id: "hood-1", symbol: "HOOD", entry_time: "2025-06-03T13:30:00Z", entry_price: 69.93, current_price: 93.62, quantity: 160, profit_loss: 3791, return_pct: 0.339 }),
  trade({ id: "aeva-1", symbol: "AEVA", entry_time: "2025-06-12T13:30:00Z", entry_price: 22.95, current_price: 37.79, quantity: 192, profit_loss: 2850, return_pct: 0.647 }),
  trade({ id: "nage-1", symbol: "NAGE", entry_time: "2025-06-03T13:30:00Z", entry_price: 11.82, current_price: 14.41, quantity: 912, profit_loss: 2366, return_pct: 0.219 }),
  trade({ id: "rblx-1", symbol: "RBLX", entry_time: "2025-06-03T13:30:00Z", entry_price: 90.25, current_price: 105.21, quantity: 137, profit_loss: 2049, return_pct: 0.166 }),
  trade({ id: "grpn-1", symbol: "GRPN", entry_time: "2025-06-03T13:30:00Z", entry_price: 32.35, current_price: 33.45, quantity: 360, profit_loss: 395, return_pct: 0.034 }),
];
