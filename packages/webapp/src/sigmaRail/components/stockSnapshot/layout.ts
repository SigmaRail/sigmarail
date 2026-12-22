/** Wide from this width of the content area, whatever the window's width. */
export const WIDE_FROM = 1000;
/** From this width the ticker and date boxes fit on one line with the price. */
export const BOXES_BESIDE_FROM = 640;
/** From this width the name can share that line, when it is short enough. A tablet held upright is narrower. */
export const NAME_BESIDE_FROM = 800;

/** Under this width, a phone's, paired panels stack, the header stacks and the chart's controls tighten. */
export const NARROW_BELOW = 480;

const CHART_MIN = 320;
const CHART_MAX = 480;
/** The chart's one row of controls, with its padding and borders. */
export const CHART_TOOLBAR = 65;
/** The controls themselves, which the medium form takes out of the half window. */
const CONTROLS = 44;

const clamp = (value: number) => Math.round(Math.min(CHART_MAX, Math.max(CHART_MIN, value)));

/**
 * The height of the chart itself, about half the window. In the medium form that half includes the
 * controls, so the header and the whole chart are on the first screen. In the wide form the chart
 * also fills the height of the column beside it, up to the maximum.
 */
export function chartHeight({ wide, windowHeight, besideHeight }: { wide: boolean; windowHeight: number; besideHeight: number }): number {
  if (!wide) return Math.max(CHART_MIN, clamp(windowHeight / 2) - CONTROLS);
  return clamp(Math.max(windowHeight / 2, besideHeight - CHART_TOOLBAR));
}
