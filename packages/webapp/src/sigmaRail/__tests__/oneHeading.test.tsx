import { act, cleanup, render } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";

import SigmaRailApplication from "../App";

// Every Studio page has exactly one first heading, whichever part of the page supplies it (#1654).

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path.replace(/^\/+/, "")}` }));
jest.mock("@sb/webapp-tenants/providers/currentTenantProvider/currentTenantProvider.hook", () => ({
  useCurrentTenant: () => ({ data: { id: "tenant-1" } }),
}));
jest.mock("../lib/webmcpProvider", () => ({ initWebMCP: jest.fn() }));
// No request is answered: each page is counted as it stands while it waits.
jest.mock("../api/authenticatedFetch", () => ({
  ...jest.requireActual("../api/authenticatedFetch"),
  authenticatedFetch: jest.fn(() => new Promise(() => undefined)),
}));

const PAGES: [string, string][] = [
  ["Dashboard", "/en/dashboard"],
  ["Accounts", "/en/accounts"],
  ["Market", "/en/market"],
  ["Screens", "/en/screens"],
  ["Watchlists", "/en/watchlists"],
  ["Charts, with a stock open", "/en/stock/AAA/chart"],
  ["Build, choosing how to begin", "/en/strategies?new=choose"],
  ["Build, with a new strategy open", "/en/strategies?new=blank"],
  ["Build, with a saved strategy open", "/en/strategies/ir-1"],
  ["Backtests", "/en/backtests"],
  ["Optimize", "/en/optimize"],
  ["Deploy", "/en/deploy"],
];

beforeAll(() => {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
  })) as unknown as typeof window.matchMedia;
});

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});

it.each(PAGES)("%s has exactly one first heading", async (_name, path) => {
  window.history.replaceState(null, "", path);
  render(
    <BrowserRouter>
      <SigmaRailApplication />
    </BrowserRouter>,
  );
  // The pages are loaded lazily: give each its turn to arrive.
  await act(async () => new Promise((resolve) => setTimeout(resolve, 1500)));
  expect([...document.querySelectorAll("h1")].map((h) => h.textContent)).toHaveLength(1);
}, 20_000);
