import { act, render, screen, waitFor } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";

import { fetchTemplate, previewIr } from "../api/screens";
import SigmaRailApplication from "../App";
import { astToWhere } from "../lib/screenAst";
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
jest.mock("../components/workbench/MembershipOverTime", () => ({ MembershipOverTime: () => null }));
jest.mock("../components/workbench/ScreenerMembershipHistory", () => ({ ScreenerMembershipHistory: () => null }));

const HIGH_RS = {
  version: 1,
  from: "daily_screener",
  where: astToWhere({ type: "all", items: [{ type: "gte", left: { type: "col", name: "rs_rating" }, right: { type: "lit", value: 90 } }] }),
};

beforeEach(() => jest.clearAllMocks());

it("keeps ?template= in the address while the template loads, and runs it once it arrives", async () => {
  let answer: (detail: ScreenTemplateDetail) => void = () => undefined;
  (fetchTemplate as jest.Mock).mockImplementation(
    () => new Promise<ScreenTemplateDetail>((resolve) => (answer = resolve)),
  );
  (previewIr as jest.Mock).mockResolvedValue({ rows: [{ ticker: "AAA", close: 10 }], count: 1 });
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
  expect(previewIr).not.toHaveBeenCalled();
  // Studio and the Screens page share the one request for it.
  expect(fetchTemplate).toHaveBeenCalledTimes(1);

  await act(async () => answer({ id: "high_rs", label: "High Relative Strength", spec: HIGH_RS as never }));
  expect(await screen.findByText("1 matches")).toBeInTheDocument();
  expect(screen.getByTestId("screen-name")).toHaveTextContent("High Relative Strength");
  await waitFor(() => expect(previewIr).toHaveBeenCalledTimes(1));
  expect(`${window.location.pathname}${window.location.search}`).toBe("/en/screens?template=high_rs&view=list");
});

it("keeps an altered screen's tree in the address after its template arrives", async () => {
  (fetchTemplate as jest.Mock).mockImplementation(async (id: string) => ({ id, label: id, spec: HIGH_RS }));
  (previewIr as jest.Mock).mockResolvedValue({ rows: [{ ticker: "AAA", close: 10 }], count: 1 });
  const shared = "/en/screens?template=leaders&g=all&f.0=close>=5&view=list";
  window.history.replaceState(null, "", shared);

  render(
    <BrowserRouter>
      <SigmaRailApplication />
    </BrowserRouter>,
  );

  expect(await screen.findByText("1 matches", {}, { timeout: 5_000 })).toBeInTheDocument();
  await act(async () => new Promise((resolve) => setTimeout(resolve, 500)));
  // The shared tree is the screen, not the template's own filter.
  expect(decodeURIComponent(`${window.location.pathname}${window.location.search}`)).toBe(shared);
  const runs = (previewIr as jest.Mock).mock.calls.map(([{ spec }]) => JSON.stringify(spec.where));
  expect(runs.every((where) => where.includes('"close"') && !where.includes("rs_rating"))).toBe(true);
});
