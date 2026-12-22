/** lightweight-charts drawn on nothing: jsdom has no canvas. Use it as
 * `jest.mock("lightweight-charts", () => jest.requireActual("<path to this file>"))`. */

type Point = { time: string; value: number };

/** Every series added since the test emptied it, with the data it was last given. */
export const mockSeries: { title?: string; data: Point[] }[] = [];

/** The options each chart was made with, newest last. */
export const mockChartOptions: { timeScale?: { minBarSpacing?: number } }[] = [];

export const mockTimeScale = {
  fitContent: jest.fn(),
  setVisibleRange: jest.fn(),
  setVisibleLogicalRange: jest.fn(),
  subscribeVisibleLogicalRangeChange: jest.fn(),
  subscribeVisibleTimeRangeChange: jest.fn(),
};

const pane = { setStretchFactor: jest.fn(), getHeight: () => 100, getStretchFactor: () => 1, getHTMLElement: () => null };

const chart = {
  addSeries: (_type: unknown, options: { title?: string }) => {
    const series: (typeof mockSeries)[number] = { title: options.title, data: [] };
    mockSeries.push(series);
    return { setData: (data: Point[]) => (series.data = data), createPriceLine: jest.fn() };
  },
  addPane: jest.fn(),
  panes: () => [pane, pane, pane, pane],
  priceScale: () => ({ applyOptions: jest.fn() }),
  timeScale: () => mockTimeScale,
  subscribeCrosshairMove: jest.fn(),
  subscribeClick: jest.fn(),
  applyOptions: jest.fn(),
  remove: jest.fn(),
};
export const createChart = (_container: unknown, options: (typeof mockChartOptions)[number]) => {
  mockChartOptions.push(options);
  return chart;
};
export const createSeriesMarkers = jest.fn();
export const ColorType = {};
export const CrosshairMode = {};
export const PriceScaleMode = {};
