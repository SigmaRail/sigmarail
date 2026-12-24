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
    { id: "condition", term: "Condition (when)", definition: "The true-or-false question a rule asks. The rule acts only when the answer is exactly true: false and unknown both mean it does nothing.", records: ["0003", "0005"], see_also: ["test", "unknown", "action"], example: "r0 asks: is a stop known, and is the last close below it?" },
    { id: "test", term: "Test", definition: "One part of a condition. With all, every test must be true; with any, one is enough.", records: ["0005"], see_also: ["condition", "unknown"] },
    { id: "action", term: "Action (then)", definition: "What a rule does when its condition is true. Each slot allows its own actions; Check refuses any other.", records: ["0005", "0054"], see_also: ["terminal", "rule"], example: "r0 has two: exit_fraction 1 (sell all) and cooldown 10." },
    { id: "terminal", term: "Terminal action", definition: "An action that ends the slot's rules for that stock in that session: lower rules are skipped. An insight, a Portfolio target or exit, and selling a fraction of 1 are terminal; setting a stop, a cooldown or selling part are not.", records: ["0040", "0094"], see_also: ["priority", "action"] },
    { id: "priority", term: "Priority", definition: "Rules run highest priority first. A terminal action stops the lower rules for that stock in that session.", records: ["0006"], see_also: ["terminal", "once"], example: "Risk: r0 40, r1 30, r2 20, r3 10, r4 0. On 06-11 r0 sold RBRK, so r1 to r4 were skipped." },
    { id: "once", term: "Once", definition: "How often a rule may fire: once per symbol, once per position, once per strategy, or with none, whenever it matches. A rule that has fired is skipped later.", records: ["0012"], see_also: ["priority", "rule"], example: "r2 moves the stop to breakeven once per position; r3 sells a third once per position; r0 has none." },
    { id: "no_match", term: "When no rule matches", definition: "What a slot does for a stock no rule matched. Execution is the exception: every target must match an order rule, or the run stops.", records: ["0006", "0054"], see_also: ["rule"] },
    { id: "param", term: "Parameter", definition: "A named number declared once for the strategy, with a range a test may try. Rules read it as param.name; it is never unknown.", records: ["0009"], see_also: ["def"] },
    { id: "def", term: "Definition", definition: "A named expression written once and used by any rule as def.name. Check pastes it in where it is used, so it means the same in every rule.", records: ["0009"], see_also: ["param"] },
    { id: "field", term: "Field", definition: "A value a rule reads, named namespace.field: row for the stock's data, pos for the open position, acct for the account.", records: ["0021", "0082"], see_also: ["unknown"] },
    { id: "unknown", term: "Unknown", definition: "A value the data doesn't have. A condition that reads it is neither true nor false, and the rule doesn't fire.", records: ["0003"], see_also: ["condition"] },
    { id: "insight", term: "Insight", definition: "Alpha's note that a stock shows a setup: a direction, how many sessions it lives, and an optional confidence and weight. It buys nothing itself, and when it expires nothing is sold.", records: ["0040"], see_also: ["slot"], example: "a1 gives an up insight for 5 sessions when the stock makes a breakout." },
    { id: "stop", term: "Stop", definition: "A price stored for a position. Here it is a note, not an order at the broker. Under Trade at the open, a Risk rule compares the previous close with it, and the sale fills at the next open, often below the stop. Under Trade at the close, the rule compares the day's close, and a market order at the close sells at that close.", records: ["0015", "0078"], see_also: ["r", "cooldown"], example: "RBRK's stop was $92.82; it closed at $87.55 on 06-10 and sold at $87.51 on 06-11." },
    { id: "r", term: "R (R-multiple)", definition: "A trade's gain in units of its first risk: (last close − entry price) ÷ (entry price − first stop).", records: ["0012"], see_also: ["stop"] },
    { id: "cooldown", term: "Cooldown", definition: "A count of sessions stored for a stock after an exit. It blocks nothing by itself; only rules that read sym.cooldown_active change.", records: ["0012"], see_also: ["stop"] },
    { id: "decision", term: "Decision time", definition: "When a strategy decides, set by When it trades. Trade at the close decides at each session's close, on data through that close, and a market order at the close fills at that close. Trade at the open decides before each session's open, on data through the previous close: a market order fills at that open, and a day order works through that session.", records: ["0015", "0096"], see_also: ["document"], example: "This example trades at the open: RBRK was chosen on the 06-02 close and bought at the 06-03 open." },
    { id: "total_return", term: "Total return", definition: "The run's return after commissions, fees and slippage: ending equity ÷ starting cash − 1, as a fraction (0.12 = +12%). Cash dividends are included.", records: ["0042"], see_also: ["max_drawdown", "revision"] },
    { id: "max_drawdown", term: "Worst drawdown", definition: "The largest fall of the account's daily equity from a previous high over the whole run, as a share of that high. Stored as a positive fraction (0.083 = an 8.3% fall) and never reset. Not acct.drawdown, which rules read only at decisions and which restarts after an entry pause.", records: ["0042"], see_also: ["total_return"], example: "From $120,000 down to $108,000 is a drawdown of 0.10." },
    { id: "win_rate", term: "Win rate", definition: "The share of closing sales that made money after fees, as LEAN counts them: each sale that reduces a position is one record, with its profit less twice that sale's fee; $0 counts as a loss. A position sold in three parts counts three times, and open positions don't count. A sale that sells from several purchases is one record here but several trades in the trades table.", records: ["0042"], see_also: ["trade"] },
    { id: "revision", term: "Strategy revision", definition: "The fingerprint of the strategy as it ran. Two runs compare only when their revisions and settings match.", records: ["0042"], see_also: ["total_return"] },
    { id: "trade", term: "Trade", definition: "A closed trade, as the trades table and the Trades count show it, is LEAN's: each sale that reduces a position closes one trade for each purchase it sells from, oldest purchase first. A partial sale closes a trade, and the shares left stay open. A trade's profit is before commission (slippage is already in its prices); the run's commission total is shown separately. The by-setup win rates count setup trades instead.", records: ["0042"], see_also: ["why", "win_rate"], example: "RGC: one buy, made before a 38-for-1 split, sold in two parts, 37 shares then 76: two trades, both entered at the split-adjusted $19.69." },
    { id: "setup_trade", term: "Setup trade", definition: "SigmaRail's own trade, which the by-setup win rates count: it runs from the first buy until the position is flat, at average cost, so a partial sale doesn't close one. A run can have fewer setup trades than closed trades.", records: ["0089"], see_also: ["trade", "setup", "win_rate"], example: "RGC, bought once and sold in two parts, is two trades but one setup trade." },
    { id: "why", term: "Why?", definition: "A trade walked back through the decision that bought it: the order's Execution rule and each slot's trace for that session.", records: ["0042", "0061"], see_also: ["trade", "stop", "priority"], example: "RBRK: a1 gave an up insight, p1 sized it at 134 shares, e1 bought them at the next open, and r0 later sold them at the next open after a close below the stop." },
  ],
  // ADR 0082 field text for every field the example's rules read.
  fields: [
    { ns: "row", name: "ticker", title: "Ticker", unit: "text", meaning: "The stock's trading symbol on the data date.", records: ["0021"] },
    { ns: "row", name: "rs_rating", title: "RS rating", unit: "count", meaning: "Relative strength: a 0 to 99 percentile of the stock's price momentum over the past year, ranked against all stocks and ETFs. 99 is the strongest.", records: ["0021"] },
    { ns: "row", name: "atr_14_pct", title: "ATR %", unit: "ratio", meaning: "The average daily price range over 14 sessions, gaps included, as a percent of the close.", records: ["0021"] },
    { ns: "row", name: "closeunadj", title: "Close (raw)", unit: "price", meaning: "The session's closing price as traded, not adjusted for later splits.", records: ["0015", "0021"] },
    { ns: "row", name: "adv20_dollar", title: "Average dollar volume", unit: "dollars", meaning: "The average value traded per session over the last 20 sessions.", records: ["0021"] },
    { ns: "row", name: "breakout_signal", title: "Breakout", unit: "bool", meaning: "True when the close makes a new high above its recent range.", records: ["0021"] },
    { ns: "row", name: "price_above_sma50d", title: "Above 50-day average", unit: "bool", meaning: "True when the close is above its 50-session average.", records: ["0021", "0003"] },
    { ns: "row", name: "price_within_25pct_52w_high", title: "Near the 52-week high", unit: "bool", meaning: "True when the close is within 25% of its highest close of the past year.", records: ["0021"] },
    { ns: "row", name: "minervini_tt_all_conditions_full", title: "Trend template", unit: "bool", meaning: "True when every condition of the trend template holds: the price above its rising long averages, the averages in order, and the price well off its yearly low and near its high.", records: ["0021"] },
    { ns: "pos", name: "is_open", title: "Holding", unit: "bool", meaning: "True when the strategy holds shares of this stock.", records: ["0012"] },
    { ns: "pos", name: "entry_price", title: "Entry price", unit: "price", meaning: "The price the position was bought at, adjusted on a split day.", records: ["0012", "0015"] },
    { ns: "pos", name: "last_price", title: "Last close", unit: "price", meaning: "The position's close on the data date, the previous session.", records: ["0015"] },
    { ns: "pos", name: "stop", title: "Stop", unit: "price", meaning: "The stop price a Risk rule stored for the position, or unknown before one is set.", records: ["0012", "0015"], see_also: ["glossary:stop"] },
    { ns: "pos", name: "r", title: "Gain in R", unit: "ratio", meaning: "The gain since entry in units of the first risk: (last close − entry price) ÷ (entry price − first stop). Unknown until a first stop is set.", records: ["0012"], see_also: ["glossary:r"] },
    { ns: "acct", name: "equity", title: "Equity", unit: "dollars", meaning: "Cash plus holdings valued at the previous close.", records: ["0015"] },
    { ns: "order", name: "is_pending", title: "Order working", unit: "bool", meaning: "True when an order for this stock is still working.", records: ["0081"] },
    { ns: "sym", name: "cooldown_active", title: "Cooling down", unit: "bool", meaning: "True while a cooldown a Risk rule stored for this stock still runs.", records: ["0012"], see_also: ["glossary:cooldown"] },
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
    { model: "schedule_decide", name: "before_open", title: "Trade at the open", meaning: "Decides before the session opens, on data through the previous session's close. A market order at the open fills at that open.", records: ["0015", "0096"], see_also: ["glossary:decision"] },
    { model: "schedule_decide", name: "at_close", title: "Trade at the close", meaning: "Decides at the session's close, on data through that close. A market order at the close fills at that close; an order at the open fills at the next session's open.", records: ["0096"], see_also: ["glossary:decision"] },
    { model: "schedule", name: "minutes", title: "Minutes before the open", unit: "count", meaning: "Only under Trade at the open: how many minutes before the open the strategy decides. It changes no price or fill.", records: ["0015", "0096"], see_also: ["model:schedule_decide.before_open"] },
    { model: "run", name: "period", title: "Run period", meaning: "The first and last session the run covers.", records: ["0042"] },
    { model: "run", name: "start_equity", title: "Starting equity", unit: "dollars", meaning: "The account's value on the first session.", records: ["0042"] },
    { model: "run", name: "costs", title: "Costs", meaning: "The commission and slippage charged on every fill. A run setting, not part of the strategy: compare runs only when they match.", records: ["0042"], see_also: ["glossary:total_return"] },
    { model: "run", name: "benchmark", title: "Benchmark", meaning: "The fund the run is compared with over the same sessions.", records: ["0042"] },
  ],
  actions: [
    {
      type: "insight", title: "Insight", meaning: "Gives the stock an insight: a direction and how many sessions it lives. Terminal: lower Alpha rules don't run for it.", records: ["0040"], see_also: ["glossary:insight", "glossary:terminal"],
      fields: [
        { name: "direction", title: "Direction", unit: "text", meaning: "up, down or flat: which way the setup points.", records: ["0040"] },
        { name: "period_days", title: "Lifetime", unit: "sessions", meaning: "How many decisions the insight lives, counting the one that made it.", records: ["0081", "0040"] },
        { name: "confidence", title: "Confidence", unit: "fraction", meaning: "An optional score from 0 to 1 that Portfolio rules can read as cand.confidence.", records: ["0040"] },
        { name: "weight", title: "Weight", unit: "fraction", meaning: "An optional suggested weight that Portfolio rules can read as cand.weight.", records: ["0040"] },
        { name: "setup", title: "Setup", unit: "text", meaning: "The name of the pattern. Left empty, the rule's id is the setup.", records: ["0040"] },
      ],
    },
    { type: "include", title: "Include", meaning: "Keeps the row in the universe for this session.", records: ["0006"] },
    { type: "exclude", title: "Exclude", meaning: "Leaves the row out of the universe for this session, even if another rule includes it.", records: ["0081", "0006"] },
    { type: "exit", title: "Exit", meaning: "Targets no position in the stock. Terminal.", records: ["0013"] },
    { type: "target_quantity", title: "Target shares", meaning: "Asks allocation to hold this many shares.", records: ["0013"], fields: [{ name: "quantity", title: "Shares", unit: "shares", meaning: "The number of shares wanted; allocation may scale it to the limits.", records: ["0013"] }] },
    { type: "target_weight", title: "Target weight", meaning: "Asks allocation to hold this share of equity.", records: ["0013"], fields: [{ name: "weight", title: "Weight", unit: "fraction", meaning: "The share of equity wanted; allocation may scale it to the limits.", records: ["0013"] }] },
    { type: "exit_fraction", title: "Sell a fraction", meaning: "Sells part of the position. A fraction of 1 sells everything and is terminal.", records: ["0081"], fields: [{ name: "fraction", title: "Fraction", unit: "fraction", meaning: "The part of the shares to sell, from 0 to 1, rounded down to whole shares.", records: ["0081"] }] },
    { type: "cooldown", title: "Cooldown", meaning: "Stores a count of sessions for the stock; only rules that read sym.cooldown_active change.", records: ["0012"], fields: [{ name: "sessions", title: "Sessions", unit: "sessions", meaning: "How many sessions the cooldown lasts.", records: ["0012"] }] },
    { type: "set_stop", title: "Set stop", meaning: "Stores a stop price for the position. Risk rules compare the previous close with it.", records: ["0015"], fields: [{ name: "price", title: "Stop price", unit: "price", meaning: "A raw traded price.", records: ["0015"] }] },
    { type: "pause_entries", title: "Pause entries", meaning: "Stops new buys and adds for a number of calendar days. Exits still run.", records: ["0033"], fields: [{ name: "days", title: "Days", unit: "calendar_days", meaning: "How many calendar days the pause lasts.", records: ["0033"] }] },
    {
      type: "order", title: "Order", meaning: "How a target reaches the market.", records: ["0028"],
      fields: [
        { name: "order_type", title: "Order type", unit: "text", meaning: "market, limit, stop or stop_limit.", records: ["0028"] },
        { name: "session", title: "When", unit: "text", meaning: "Which part of the session the order is for: open, close or day.", records: ["0028"] },
        { name: "limit", title: "Limit price", unit: "price", meaning: "The worst price a limit order accepts.", records: ["0028"] },
        { name: "tif", title: "Time in force", unit: "text", meaning: "How long the order stays working.", records: ["0028"] },
        { name: "stop", title: "Stop price", unit: "price", meaning: "The price that triggers a stop order.", records: ["0028"] },
        { name: "attach_stop", title: "Attached stop", unit: "price", meaning: "A stop order placed with the entry, which can fill during the day.", records: ["0078"] },
      ],
    },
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
  // 3 shares at $748.36 became 113 after a 38-for-1 split; 37 sold at $74.59, 76 at $16.66.
  trade({ id: "rgc-1", symbol: "RGC", entry_time: "2025-06-03T13:30:00Z", exit_time: "2025-06-30T13:30:00Z", entry_price: 19.87, exit_price: 35.63, quantity: 113, profit_loss: 1781, return_pct: 0.79, duration: "27" }),
];

export const OPEN_TRADES: ClosedTradeItem[] = [
  trade({ id: "hood-1", symbol: "HOOD", entry_time: "2025-06-03T13:30:00Z", entry_price: 69.93, current_price: 93.62, quantity: 160, profit_loss: 3791, return_pct: 0.339 }),
  trade({ id: "aeva-1", symbol: "AEVA", entry_time: "2025-06-12T13:30:00Z", entry_price: 22.95, current_price: 37.79, quantity: 192, profit_loss: 2850, return_pct: 0.647 }),
  trade({ id: "nage-1", symbol: "NAGE", entry_time: "2025-06-03T13:30:00Z", entry_price: 11.82, current_price: 14.41, quantity: 912, profit_loss: 2366, return_pct: 0.219 }),
  trade({ id: "rblx-1", symbol: "RBLX", entry_time: "2025-06-03T13:30:00Z", entry_price: 90.25, current_price: 105.21, quantity: 137, profit_loss: 2049, return_pct: 0.166 }),
  trade({ id: "grpn-1", symbol: "GRPN", entry_time: "2025-06-03T13:30:00Z", entry_price: 32.35, current_price: 33.45, quantity: 360, profit_loss: 395, return_pct: 0.034 }),
];
