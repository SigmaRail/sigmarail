import { formatNumber } from "./format";

/**
 * LEAN's portfolio expectancy with its unit (#866): its unit is the average losing closing fill,
 * so +0.026 means each closing fill earned, on average, 0.026 times what an average losing fill
 * lost, after fees. The sign comes from the value: never a fixed "+" ("+-0.050").
 */
export function expectancyWords(value: number): string {
  return `${formatNumber(value, { digits: 2, sign: "always" })} × average loss`;
}

/** The expectancy figure's label and explanation (#866, the Architect's words). */
export const EXPECTANCY_LABEL = "Expectancy per closing fill";
export function expectancyDefinition(value: number): string {
  return `On average, each closing fill earned ${formatNumber(value, { digits: 2 })} times what an average losing fill lost, after fees.`;
}
