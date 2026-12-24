import { act, render, waitFor } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";

import { fetchAsOfRange } from "../api/screens";
import { fetchStockSummary } from "../api/stockSummary";
import SigmaRailApplication from "../App";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path.replace(/^\/+/, "")}` }));
jest.mock("@sb/webapp-tenants/providers/currentTenantProvider/currentTenantProvider.hook", () => ({
  useCurrentTenant: () => ({ data: { id: "tenant-1" } }),
}));
jest.mock("../lib/webmcpProvider", () => ({ initWebMCP: jest.fn() }));
jest.mock("../api/screens", () => ({
  fetchAsOfRange: jest.fn(),
  fetchTemplates: jest.fn().mockResolvedValue([]),
  fetchPresets: jest.fn().mockResolvedValue([]),
  fetchFields: jest.fn().mockResolvedValue([]),
  fetchSavedScreens: jest.fn().mockResolvedValue({ screens: [] }),
}));
jest.mock("../api/strategyV3", () => ({
  ...jest.requireActual("../api/strategyV3"),
  fetchV3Authoring: jest.fn(() => new Promise(() => {})),
}));
jest.mock("../api/stockSummary", () => ({
  fetchStockSummary: jest.fn(() => new Promise(() => {})),
  fetchWholeHistory: jest.fn(),
}));

const asked = () => jest.mocked(fetchStockSummary).mock.calls.map(([{ ticker, asOfDate }]) => [ticker, asOfDate]);
const go = (address: string) =>
  act(async () => {
    window.history.pushState(null, "", address);
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
const open = (address: string) => {
  window.history.replaceState(null, "", address);
  render(
    <BrowserRouter>
      <SigmaRailApplication />
    </BrowserRouter>,
  );
};

beforeEach(() => jest.clearAllMocks());

it("opens a stock on its own latest session, before and after the list of sessions arrives", async () => {
  let arrive: (dates: string[]) => void = () => undefined;
  jest.mocked(fetchAsOfRange).mockImplementation(() => new Promise((resolve) => (arrive = resolve)));
  open("/en/stock/AAPL/chart");

  await waitFor(() => expect(asked()).toEqual([["AAPL", null]]), { timeout: 5_000 });
  await act(async () => arrive(["2026-12-21", "2026-12-18"]));
  await act(async () => new Promise((resolve) => setTimeout(resolve, 100)));
  expect(asked()).toEqual([["AAPL", null]]);

  await go("/en/stock/RIVN/chart");
  await waitFor(() => expect(asked()).toEqual([["AAPL", null], ["RIVN", null]]));
});

it("asks for the date its address names", async () => {
  jest.mocked(fetchAsOfRange).mockResolvedValue(["2026-12-21", "2026-12-18"]);
  open("/en/stock/AAPL/chart?as_of=2026-12-18");

  await waitFor(() => expect(asked()).toEqual([["AAPL", "2026-12-18"]]), { timeout: 5_000 });
  await act(async () => new Promise((resolve) => setTimeout(resolve, 100)));
  expect(asked()).toEqual([["AAPL", "2026-12-18"]]);
  expect(`${window.location.pathname}${window.location.search}`).toBe("/en/stock/AAPL/chart?as_of=2026-12-18");
});
