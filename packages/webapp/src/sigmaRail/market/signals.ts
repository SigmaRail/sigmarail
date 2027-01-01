/**
 * The Market page's readings (issue 1654): each compares one stored figure with a fixed threshold
 * and says Positive, Caution or Negative. They are words for a person. No rule reads them, and there
 * is no reading of the whole market. A missing figure reads unknown.
 */

import type { SignalTone } from "../components/Signal";
import type { Zone } from "./rotation";

export type LeaderState = "below_sma50d" | "near_ema21d" | "trending" | "extended";

/** What each reading favors; an unknown one favors nothing. */
export const DIRECTION: Record<SignalTone, string | null> = {
  positive: "Favors new buys",
  caution: "Favors holding, and being selective",
  negative: "Favors selling or waiting",
  unknown: null,
};

export const READINGS_ABOUT =
  "These are general readings of the market against the thresholds shown. They don't know your positions, and no strategy acts on them.";

/** From this share of stocks up, breadth is Positive. */
export const SHARE_POSITIVE = 0.6;
/** From this share up, and under the one above, breadth is Caution; under it, Negative. */
export const SHARE_CAUTION = 0.4;

const known = (value: number | null | undefined): value is number => typeof value === "number" && Number.isFinite(value);

/** How many of two conditions hold, as a reading: both, one or neither. */
function ofTwo(first: boolean, second: boolean): SignalTone {
  if (first && second) return "positive";
  return first || second ? "caution" : "negative";
}

/** An index against its 21-day and 50-day averages. A close exactly on an average is not above it. */
export function indexSignal(close: number | null | undefined, ema21d: number | null | undefined, sma50d: number | null | undefined): SignalTone {
  if (!known(close) || !known(ema21d) || !known(sma50d)) return "unknown";
  return ofTwo(close > ema21d, close > sma50d);
}

/** A share of stocks, as a fraction: those above an average, or earlier leaders still holding theirs. */
export function shareSignal(share: number | null | undefined): SignalTone {
  if (!known(share)) return "unknown";
  if (share >= SHARE_POSITIVE) return "positive";
  return share >= SHARE_CAUTION ? "caution" : "negative";
}

export function mcclellanSignal(mco: number | null | undefined, mcsi: number | null | undefined, mcsiAverage: number | null | undefined): SignalTone {
  if (!known(mco) || !known(mcsi) || !known(mcsiAverage)) return "unknown";
  return ofTwo(mco > 0, mcsi > mcsiAverage);
}

const ZONE_SIGNAL: Record<Zone, SignalTone> = { Leading: "positive", Improving: "caution", Weakening: "caution", Lagging: "negative" };
export const zoneSignal = (zone: Zone | null): SignalTone => (zone ? ZONE_SIGNAL[zone] : "unknown");

const LEADER_SIGNAL: Record<LeaderState, SignalTone> = { trending: "positive", near_ema21d: "positive", extended: "caution", below_sma50d: "negative" };
export const leaderSignal = (state: LeaderState | null): SignalTone => (state ? LEADER_SIGNAL[state] : "unknown");

export const MCCLELLAN_ABOUT =
  "Both start from each day's advancing stocks minus declining ones, as a share of the stocks that moved. The oscillator is the 19-day exponential average of that share less the 39-day one, and the summation index is the running total of the oscillator. Charts that multiply the share by 1,000 show figures 1,000 times larger than these.";

export const ATR_ABOUT =
  "An average true range (ATR) is how far a stock usually moves in a day, here the average of its last 14 days. It counts a gap from the day before.";

/** The thresholds of each reading, in words, shown beside its figure. A zone's or a leader state's reading is in its key. */
export const THRESHOLDS = {
  index: "Above both its 21-day and 50-day averages is Positive, above one is Caution, above neither is Negative.",
  share: "60% or more is Positive, 40% to 60% is Caution, under 40% is Negative.",
  mcclellan: "An oscillator above zero and a summation index above its 10-day average are Positive together, one of the two is Caution, neither is Negative.",
} as const;
