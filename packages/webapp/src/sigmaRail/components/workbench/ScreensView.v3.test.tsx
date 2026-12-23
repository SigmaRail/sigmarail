/**
 * #1142 T3: the Screener on the version 3 query. Use in strategy copies the query unchanged (#1015),
 * an empty page starts a screen, and the person's unlisted screens are named once in Load screen.
 * Only the network is mocked.
 */
import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { fetchAsOfRange, fetchSavedScreens, fetchTemplate, fetchTemplates } from "../../api/screens";
import { fetchV3Authoring, fetchV3UniverseHistory, fetchV3UniverseMembers, validateV3Document } from "../../api/strategyV3";
import { fetchUniverseFunnel } from "../../api/universeFunnel";
import { ApiError } from "../../api/httpErrors";
import type { V3Authoring, V3Query } from "../strategyV3/v3Document";
import { ScreensView } from "./ScreensView";
import { noStocksPass } from "./InlineScreenerPanel";

jest.mock("../../api/screens", () => ({
  fetchAsOfRange: jest.fn(),
  fetchTemplates: jest.fn(),
  fetchTemplate: jest.fn(),
  fetchSavedScreens: jest.fn(),
  createSavedScreen: jest.fn(),
  updateSavedScreen: jest.fn(),
  deleteSavedScreen: jest.fn(),
  fetchScreenSparklines: jest.fn().mockResolvedValue({ series: {} }),
  fetchUniverseRangeSummary: jest.fn(),
  fetchUniverseSectorRangeSummary: jest.fn(),
  fetchStockIntrospection: jest.fn(() => new Promise(() => {})),
}));
jest.mock("../../api/strategyV3", () => ({
  fetchV3UniverseMembers: jest.fn(),
  fetchV3UniverseHistory: jest.fn(),
  fetchV3Authoring: jest.fn(),
  validateV3Document: jest.fn(),
}));
jest.mock("../../api/backtests", () => ({ fetchTickerCandles: jest.fn(), fetchBacktestRuns: jest.fn().mockResolvedValue([]) }));
jest.mock("../../api/runFacts", () => ({ fetchRunFacts: jest.fn() }));
jest.mock("../../api/universeFunnel", () => ({ fetchUniverseFunnel: jest.fn(), UniverseFunnelError: class extends Error {} }));
jest.mock("./StockChartEngine", () => ({ StockChartEngine: () => null }));
jest.mock("./StockIntrospectionPanel", () => ({ StockIntrospectionPanel: () => null }));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const authoring = JSON.parse(readFileSync(join(SPEC, "tests/fixtures/editing/authoring.json"), "utf-8")) as V3Authoring;

const HIGH_RS: V3Query = {
  type: "query",
  version: 3,
  from: "screener",
  // Fields in a non-alphabetical order: the column order the strategy must keep.
  fields: {
    ticker: { type: "ref", ns: "row", field: "ticker" },
    rs_rating: { type: "ref", ns: "row", field: "rs_rating" },
    close: { type: "ref", ns: "row", field: "close" },
  },
  where: { type: "all", items: [{ type: "gte", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 90 } }] },
  order_by: [{ expr: { type: "ref", ns: "row", field: "rs_rating" }, direction: "desc" }],
  limit: { type: "lit", value: 50 },
};

function renderPage(props: Partial<Parameters<typeof ScreensView>[0]> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const tree = (more: Partial<Parameters<typeof ScreensView>[0]>) => (
    <QueryClientProvider client={client}>
      <ScreensView initialTemplateId="high_rs" userId="u1" {...props} {...more} />
    </QueryClientProvider>
  );
  const view = render(tree({}));
  return Object.assign(view, { reload: (more: Partial<Parameters<typeof ScreensView>[0]>) => view.rerender(tree(more)) });
}

beforeEach(() => {
  window.localStorage.clear();
  jest.mocked(fetchAsOfRange).mockResolvedValue(["2026-12-10", "2026-12-09"]);
  jest.mocked(fetchTemplates).mockResolvedValue([{ id: "high_rs", label: "High Relative Strength", description: "" } as never]);
  jest.mocked(fetchTemplate).mockResolvedValue({ id: "high_rs", label: "High Relative Strength", spec: HIGH_RS } as never);
  jest.mocked(fetchSavedScreens).mockResolvedValue({ screens: [], shared_catalog_available: true, unlisted: [] });
  jest.mocked(fetchV3Authoring).mockResolvedValue(authoring);
  jest.mocked(validateV3Document).mockResolvedValue({ valid: true, diagnostics: [], expressions: {} });
  jest.mocked(fetchV3UniverseMembers).mockResolvedValue({
    as_of: "2026-12-10", requested_as_of: "2026-12-10", fields: ["ticker", "rs_rating", "close"], rows: [], count: 0, sql_hash: "x", sectors: null,
  } as never);
  jest.mocked(fetchV3UniverseHistory).mockResolvedValue({ start_date: "", end_date: "", dates: [], member_counts: [], sector_counts: [], summary: { trading_days: 0, points: 0 } } as never);
  jest.mocked(fetchUniverseFunnel).mockResolvedValue({ as_of: "2026-12-10", rows_scanned: 1177, lines: [], matched: 0, limit: 50, members: 0 } as never);
});

test("Use in strategy sends the screen's query unchanged, named after the screen (#1015)", async () => {
  const send = jest.fn();
  renderPage({ onSendToStrategy: send });
  await screen.findByTestId("screen-query");
  fireEvent.click(screen.getByRole("button", { name: "Use in strategy" }));
  expect(send).toHaveBeenCalledTimes(1);
  expect(send.mock.calls[0]![0]).toBe(HIGH_RS);
  expect(Object.keys(send.mock.calls[0]![0].fields)).toEqual(["ticker", "rs_rating", "close"]);
  expect(send.mock.calls[0]![1]).toBe("High Relative Strength");
});

test("a screen that keeps no stock says which counts to read, for the page's date", async () => {
  renderPage();
  expect(await screen.findByTestId("v3-universe-no-rows", {}, { timeout: 5_000 })).toHaveTextContent(
    "No stocks pass every condition on 10 Dec 2026. The counts above show which condition removes them.",
  );
  expect(noStocksPass("2026-12-10")).toBe(
    "No stocks pass every condition on 10 Dec 2026. The counts above show which condition removes them.",
  );
  // The header no longer shows the limit as a match count.
  expect(screen.queryByText(/50 matches/)).toBeNull();
});

test("a new screen starts with the three steps, and Add a condition opens the condition editor", async () => {
  renderPage({ initialTemplateId: "" });
  const start = await screen.findByTestId("screen-start");
  expect(start).toHaveTextContent("which stocks pass, for example Close above its 50-day average");
  fireEvent.click(within(start).getByRole("button", { name: "Add a condition" }));
  expect(await screen.findByRole("dialog", { name: "New condition" })).toBeInTheDocument();
});

test("Load screen names each unlisted saved screen with why, once, and ? brings it back", async () => {
  jest.mocked(fetchSavedScreens).mockResolvedValue({
    screens: [],
    shared_catalog_available: true,
    unlisted: [
      { id: "7", name: "EPS forecast", reason: "Its condition “EPS Rating” comes from a forecast model, and a strategy can't yet say which model to use." },
      { id: "8", name: "Old breakout", reason: null },
    ],
  });
  const first = renderPage();
  await screen.findByTestId("screen-query");
  fireEvent.click(screen.getByRole("button", { name: "Load screen" }));
  const notice = await screen.findByTestId("unlisted-screens");
  expect(notice).toHaveTextContent("Some saved screens can’t be opened here.");
  expect([...notice.querySelectorAll("li")].map((li) => li.textContent)).toEqual([
    "EPS forecast: Its condition “EPS Rating” comes from a forecast model, and a strategy can't yet say which model to use.",
    "Old breakout: It hasn't been moved to the new query format yet. It will be listed again once it is moved, with the same conditions, sort and limit.",
  ]);
  fireEvent.click(within(notice).getByRole("button", { name: "Got it" }));
  expect(screen.queryByTestId("unlisted-screens")).toBeNull();
  first.unmount();

  // Next time, it stays closed; "?" beside Saved opens it again.
  renderPage();
  await screen.findByTestId("screen-query");
  fireEvent.click(screen.getByRole("button", { name: "Load screen" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Saved screens that can't be opened here" })).toBeInTheDocument());
  expect(screen.queryByTestId("unlisted-screens")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Saved screens that can't be opened here" }));
  expect(screen.getByTestId("unlisted-screens")).toBeInTheDocument();
});

const conditions = () => [...document.querySelectorAll("[data-condition-path]")].length;

test("a failed page request shows Try again that asks again (#418)", async () => {
  const timeout = () => new ApiError("Gateway Timeout", 504, null);
  jest.mocked(fetchTemplates).mockClear();
  jest.mocked(fetchSavedScreens).mockClear();
  jest.mocked(fetchTemplates).mockRejectedValueOnce(timeout());
  jest.mocked(fetchSavedScreens).mockRejectedValueOnce(timeout());
  renderPage();
  const templates = await screen.findByTestId("screens-error-templates");
  expect(templates).toHaveTextContent(/^Couldn't load the built-in screens\. The server took too long to answer\.Try again$/);
  expect(await screen.findByTestId("screens-error-saved")).toHaveTextContent(
    /^Couldn't load your saved screens\. The server took too long to answer\.Try again$/,
  );
  fireEvent.click(within(templates).getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(screen.queryByTestId("screens-error-templates")).toBeNull());
  expect(fetchTemplates).toHaveBeenCalledTimes(2);
  // The other failure stays until its own Try again.
  expect(screen.getByTestId("screens-error-saved")).toBeInTheDocument();
  expect(fetchSavedScreens).toHaveBeenCalledTimes(1);
});

test("edits stay with the screen they were made on when another screen loads (#592)", async () => {
  const OTHER: V3Query = {
    ...HIGH_RS,
    where: { type: "all", items: [HIGH_RS.where!.items[0]!, { type: "gte", left: { type: "ref", ns: "row", field: "close" }, right: { type: "lit", value: 5 } }] },
  } as V3Query;
  const changes: (V3Query | null)[] = [];
  const page = renderPage({ onQueryChange: (q) => changes.push(q) });
  await screen.findByTestId("screen-query");
  expect(conditions()).toBe(1);
  // An edit on High Relative Strength: its one condition removed.
  fireEvent.click(screen.getByRole("button", { name: "Remove condition 1" }));
  await waitFor(() => expect(conditions()).toBe(0));
  expect(screen.getByTestId("screen-edited")).toBeInTheDocument();

  // A saved screen loads from the side rail: it shows as saved, without the edit.
  page.reload({ loadedScreen: { id: 9, name: "Closes above 5", spec: OTHER as never } });
  await waitFor(() => expect(screen.getByTestId("screen-name")).toHaveTextContent("Closes above 5"));
  expect(conditions()).toBe(2);
  expect(screen.queryByTestId("screen-edited")).toBeNull();
});
