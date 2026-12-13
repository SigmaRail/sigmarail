import { readFileSync } from "fs";
import { join } from "path";
import { act, render, screen, waitFor } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";

import { fetchTemplate } from "../api/screens";
import { fetchV3Authoring, validateV3Document } from "../api/strategyV3";
import SigmaRailApplication from "../App";
import type { ScreenTemplateDetail } from "../types";

// #417: reloading /screens?template=…&view=list rewrote the address to ?view=list while the
// template's definition loaded, and the shared link was lost.

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path.replace(/^\/+/, "")}` }));
jest.mock("@sb/webapp-tenants/providers/currentTenantProvider/currentTenantProvider.hook", () => ({
  useCurrentTenant: () => ({ data: { id: "tenant-1" } }),
}));
jest.mock("../lib/webmcpProvider", () => ({ initWebMCP: jest.fn() }));
jest.mock("../api/screens", () => ({
  previewIr: jest.fn(),
  previewScreen: jest.fn().mockResolvedValue({ rows: [], count: 0 }),
  fetchAsOfRange: jest.fn().mockResolvedValue(["2026-12-07"]),
  fetchScreenSparklines: jest.fn().mockResolvedValue({ series: {} }),
  fetchTemplates: jest.fn().mockResolvedValue([{ id: "high_rs", label: "High Relative Strength" }]),
  fetchTemplate: jest.fn(),
  fetchPresets: jest.fn().mockResolvedValue([]),
  fetchFields: jest.fn().mockResolvedValue([]),
  fetchSavedScreens: jest.fn().mockResolvedValue({ screens: [] }),
  fetchTurnover: jest.fn(),
  createSavedScreen: jest.fn(),
  updateSavedScreen: jest.fn(),
  deleteSavedScreen: jest.fn(),
}));
jest.mock("../api/strategyV3", () => ({
  ...jest.requireActual("../api/strategyV3"),
  fetchV3Authoring: jest.fn(),
  validateV3Document: jest.fn(),
  fetchV3UniverseMembers: jest.fn(() => new Promise(() => {})),
  fetchV3UniverseHistory: jest.fn(() => new Promise(() => {})),
}));
jest.mock("../api/universeFunnel", () => ({ fetchUniverseFunnel: jest.fn(() => new Promise(() => {})), UniverseFunnelError: class extends Error {} }));
jest.mock("../components/workbench/MembershipOverTime", () => ({ MembershipOverTime: () => null }));
jest.mock("../components/workbench/ScreenerMembershipHistory", () => ({ ScreenerMembershipHistory: () => null }));

// A built-in screen is a version 3 query (ADR 0113 rule 4).
const HIGH_RS = {
  type: "query",
  version: 3,
  from: "screener",
  fields: { ticker: { type: "ref", ns: "row", field: "ticker" } },
  where: { type: "all", items: [{ type: "gte", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 90 } }] },
  order_by: [{ expr: { type: "ref", ns: "row", field: "ticker" }, direction: "asc" }],
  limit: { type: "lit", value: 50 },
};
// The Spec's served authoring document.
const AUTHORING = JSON.parse(
  readFileSync(join(__dirname, "../../../../sigmarail-spec/tests/fixtures/editing/authoring.json"), "utf-8"),
);

beforeEach(() => {
  jest.clearAllMocks();
  (fetchV3Authoring as jest.Mock).mockResolvedValue(AUTHORING);
  (validateV3Document as jest.Mock).mockResolvedValue({ valid: true, diagnostics: [], expressions: {} });
});

const conditionCount = () => document.querySelectorAll("[data-condition-path]").length;

it("keeps ?template= in the address while the template loads, and shows it once it arrives", async () => {
  let answer: (detail: ScreenTemplateDetail) => void = () => undefined;
  (fetchTemplate as jest.Mock).mockImplementation(
    () => new Promise<ScreenTemplateDetail>((resolve) => (answer = resolve)),
  );
  window.history.replaceState(null, "", "/en/screens?template=high_rs&view=list");

  render(
    <BrowserRouter>
      <SigmaRailApplication />
    </BrowserRouter>,
  );

  // The page is up and waiting for the template.
  expect(await screen.findByTestId("screen-loading", {}, { timeout: 5_000 })).toHaveTextContent(
    "Loading High Relative Strength…",
  );
  await act(async () => new Promise((resolve) => setTimeout(resolve, 100)));
  expect(`${window.location.pathname}${window.location.search}`).toBe("/en/screens?template=high_rs&view=list");
  expect(screen.queryByTestId("screen-query")).toBeNull();
  // Studio and the Screens page share the one request for it.
  expect(fetchTemplate).toHaveBeenCalledTimes(1);

  await act(async () => answer({ id: "high_rs", label: "High Relative Strength", spec: HIGH_RS as never }));
  expect(await screen.findByTestId("screen-query")).toBeInTheDocument();
  expect(conditionCount()).toBe(1);
  expect(screen.getByTestId("screen-name")).toHaveTextContent("High Relative Strength");
  expect(`${window.location.pathname}${window.location.search}`).toBe("/en/screens?template=high_rs&view=list");
});

it("keeps an edited screen's query in the address after its template arrives (#1142)", async () => {
  (fetchTemplate as jest.Mock).mockImplementation(async (id: string) => ({ id, label: id, spec: HIGH_RS }));
  const edited = { ...HIGH_RS, where: { type: "all", items: [...HIGH_RS.where.items, HIGH_RS.where.items[0]] } };
  const shared = `/en/screens?template=high_rs&q=${encodeURIComponent(JSON.stringify(edited))}&view=list`;
  window.history.replaceState(null, "", shared);

  render(
    <BrowserRouter>
      <SigmaRailApplication />
    </BrowserRouter>,
  );

  expect(await screen.findByTestId("screen-query", {}, { timeout: 5_000 })).toBeInTheDocument();
  await act(async () => new Promise((resolve) => setTimeout(resolve, 500)));
  // The shared query is the screen, not the template's own: two conditions, marked edited.
  expect(conditionCount()).toBe(2);
  expect(screen.getByTestId("screen-edited")).toHaveTextContent("Edited from the template, not saved");
  expect(`${window.location.pathname}${window.location.search}`).toBe(shared);
});

it("keeps an edited screen when you leave Screens and come back (#1142 review)", async () => {
  (fetchTemplate as jest.Mock).mockImplementation(async (id: string) => ({ id, label: id, spec: HIGH_RS }));
  const edited = { ...HIGH_RS, where: { type: "all", items: [...HIGH_RS.where.items, HIGH_RS.where.items[0]] } };
  const shared = `/en/screens?template=high_rs&q=${encodeURIComponent(JSON.stringify(edited))}&view=list`;
  window.history.replaceState(null, "", shared);

  render(
    <BrowserRouter>
      <SigmaRailApplication />
    </BrowserRouter>,
  );
  expect(await screen.findByTestId("screen-query", {}, { timeout: 5_000 })).toBeInTheDocument();
  expect(conditionCount()).toBe(2);

  // The side rail's links go to /charts and to /screens with no address of their own.
  const go = (path: string) =>
    act(async () => {
      window.history.pushState(null, "", path);
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
  await go("/en/charts");
  await waitFor(() => expect(screen.queryByTestId("screen-query")).toBeNull());
  await go("/en/screens");

  expect(await screen.findByTestId("screen-query", {}, { timeout: 5_000 })).toBeInTheDocument();
  await act(async () => new Promise((resolve) => setTimeout(resolve, 300)));
  // The two conditions are still the screen, marked edited, and the address carries them.
  expect(conditionCount()).toBe(2);
  expect(screen.getByTestId("screen-edited")).toHaveTextContent("Edited from the template, not saved");
  expect(`${window.location.pathname}${window.location.search}`).toBe(shared);
});
