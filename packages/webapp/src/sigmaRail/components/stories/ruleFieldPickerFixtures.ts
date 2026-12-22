import type { FieldGroup, PickableField, ReadyCatalog } from "../ruleFieldPicker/fieldSearch";

/* Made-up catalogs for the rule field picker: a small part of the stored fields. */

const stored = (
  name: string,
  title: string,
  meaning?: string,
  type: PickableField["type"] = "number"
): PickableField => ({
  id: `row.${name}`,
  name,
  title,
  type,
  meaning,
});

export const RS_RATING = stored(
  "rs_rating",
  "Relative strength rating (percentile 0-100)",
  "How the stock's price performance ranks against all others. 99 is the strongest."
);
export const CLOSE = stored("close", "Closing price (price)", "The last price of the session, adjusted for splits.");
export const ADV20 = stored(
  "adv20_dollar",
  "Average daily dollar volume, 20 sessions (USD)",
  "Closing price times shares traded, averaged over 20 sessions. Shows how easily a position can be sold."
);
export const SMA50 = stored(
  "sma50d",
  "50-day simple moving average (price)",
  "The average closing price of the last 50 sessions."
);
export const ROE = stored(
  "roe",
  "Return on equity, trailing 12 months (fraction)",
  "Net income divided by shareholders' equity."
);
export const LONG_TITLE = stored(
  "cash_posture_capex",
  "Cash posture, capital spending share of operating cash flow: 0 under 20%, 1 from 20%, 2 from 50%, trailing 12 months as reported (code 0-2)",
  "How much of its operating cash flow the company spends on buildings and equipment."
);
export const NOT_COMPUTED = stored(
  "dividend_rating",
  "Dividend rating, not computed yet (score 0-100)",
  "Not computed yet, so always unknown."
);

export const COMPUTED: PickableField = {
  id: "row.pullback_depth",
  name: "pullback_depth",
  title: "pullback_depth",
  type: "number",
  computed: true,
};
/** A stored field the Universe returns under the author's own name. */
export const RENAMED: PickableField = {
  id: "row.rs",
  name: "rs",
  title: "rs",
  type: "number",
  storedTitle: RS_RATING.title,
  meaning: RS_RATING.meaning,
};

export const UNIVERSE: PickableField[] = [
  RS_RATING,
  CLOSE,
  ADV20,
  stored("sector", "Sector (name)", "The company's sector.", "string"),
];

const value = (id: string, title: string, meaning: string): PickableField => ({
  id,
  name: id.split(".")[1],
  title,
  type: "number",
  meaning,
});

export const OTHERS: FieldGroup[] = [
  {
    id: "pos",
    title: "Position",
    fields: [
      value("pos.return", "Return since entry", "Gain or loss since the position was opened, as a fraction."),
      value("pos.r", "Gain in R", "Gain divided by the risk taken at entry."),
      value("pos.days_held", "Sessions held", "Trading sessions since the position was opened."),
    ],
  },
  {
    id: "mkt",
    title: "Market",
    fields: [value("mkt.s_vix_raw", "VIX close", "The volatility index at the close.")],
  },
];

/** The longest meaning a stored field or a slot value has today. */
export const LONG_MEANING = value(
  "acct.loss_streak",
  "Losing trades in a row",
  "Closed trades in a row, across all symbols and counting back from the latest, that lost money after fees. A trade runs from the buy that opens a position to the sale that leaves it flat. One that breaks even or gains resets it to 0. After a trade whose result is unknown, because its fills don't all explain it, the streak is unknown, so a rule on it holds back, until a later trade breaks even or gains and resets it to 0; a loss in between doesn't make it known. 0 before any trade closes. Not the trades table's count, which closes a trade at every sale."
);

export const ADD: PickableField[] = [
  SMA50,
  stored("sma150d", "150-day simple moving average (price)", "The average closing price of the last 150 sessions."),
  stored("sma200d", "200-day simple moving average (price)", "The average closing price of the last 200 sessions."),
  stored(
    "ema50d",
    "50-day exponential moving average (price)",
    "An average of closing prices that weighs recent sessions more."
  ),
  stored(
    "sma50d_trend",
    "Close distance from the 50-day moving average (fraction)",
    "How far the close is above or below the average."
  ),
  stored(
    "price_vs_sma50d",
    "Close distance from the 50-day moving average (fraction)",
    "How far the close is above or below the average."
  ),
  stored(
    "sma50d_slope_20d",
    "50-day moving average change over 20 sessions (fraction)",
    "How much the average itself moved in 20 sessions."
  ),
  stored(
    "sma50d_rs_rating",
    "Relative strength rating, 50-day average (percentile 0-100)",
    "The rating averaged over 50 sessions."
  ),
  stored(
    "sma50d_above_sma150d",
    "50-day moving average above the 150-day (yes/no)",
    "Whether the shorter average is the higher one.",
    "bool"
  ),
  stored("volatility_20d", "Volatility, 20 sessions (percent, annualised)", "How widely daily returns have swung."),
  stored("industry", "Industry (name)", "The company's industry.", "string"),
  ROE,
  LONG_TITLE,
  NOT_COMPUTED,
];

export const READY: ReadyCatalog = { status: "ready", universe: UNIVERSE, others: OTHERS, add: ADD };

/** Every group, short enough that the hint shows without scrolling. */
export const SHORT: ReadyCatalog = {
  ...READY,
  universe: [RS_RATING],
  others: OTHERS.map((group) => ({ ...group, fields: group.fields.slice(0, 1) })),
};

export const WITH_COMPUTED: ReadyCatalog = {
  ...READY,
  universe: [RENAMED, COMPUTED, CLOSE, ADV20],
};

export const WITH_LONG_MEANING: ReadyCatalog = {
  ...READY,
  others: [...OTHERS, { id: "acct", title: "Account", fields: [LONG_MEANING] }],
};

/** The author's `close` holds a formula, so the stored closing price can't be added. */
export const CLOSE_TAKEN: ReadyCatalog = {
  ...READY,
  universe: [RS_RATING, { id: "row.close", name: "close", title: "close", type: "number", computed: true }, ADV20],
  add: [{ ...CLOSE, nameTaken: true }, ...ADD],
};

export const FULL: ReadyCatalog = {
  ...READY,
  universe: [
    ...UNIVERSE,
    ...Array.from({ length: 196 }, (_, i) =>
      stored(
        `change_${i + 1}d`,
        `Price change over ${i + 1} session${i ? "s" : ""} (fraction)`,
        "Today's close against an earlier one."
      )
    ),
  ],
  addBlock: "full",
};

export const NO_SCREEN: ReadyCatalog = { ...READY, universe: [], addBlock: "no-screen" };

export const LOOK_BACK_PROBLEM = `Universe can't use ${ROE.title} while it also looks back over past sessions. Remove the field, or remove what looks back: a condition, a computed column or the sort order.`;
