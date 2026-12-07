import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { astToWhere, type AstNode } from "../../lib/screenAst";
import type { UniverseQueryV1 } from "../../types";
import { InlineScreenerPanel, screenLinkOrigin } from "./InlineScreenerPanel";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../../api/screens", () => ({
  previewIr: jest.fn().mockResolvedValue({ rows: [{ ticker: "NTSK", close: 10 }], count: 1 }),
  previewScreen: jest.fn().mockResolvedValue({ rows: [], count: 0 }),
  fetchAsOfRange: jest.fn().mockResolvedValue(["2026-12-07", "2026-12-04"]),
  fetchScreenSparklines: jest.fn().mockResolvedValue({ series: {} }),
}));
jest.mock("./FieldPickerProvider", () => ({ useFieldPicker: () => ({ openPicker: jest.fn() }) }));
jest.mock("./MembershipOverTime", () => ({ MembershipOverTime: () => null }));
jest.mock("./ScreenerMembershipHistory", () => ({ ScreenerMembershipHistory: () => null }));

const rsAtLeast = (value: number): AstNode => ({
  type: "all",
  items: [{ type: "gte", left: { type: "col", name: "rs_rating" }, right: { type: "lit", value } }],
});
/** A saved screen as it is stored: no sort, no projection, no limit (the panel fills those in). */
const STORED = { version: 1, from: "daily_screener", where: astToWhere(rsAtLeast(80)) } as unknown as UniverseQueryV1;
const SCREEN = { id: "a24b4986", spec: STORED };

function renderPanel(spec: UniverseQueryV1) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <InlineScreenerPanel
          spec={spec}
          activePresetId={null}
          asOf="2026-12-07"
          presets={[]}
          savedScreens={[]}
          fields={[]}
          onSpecChange={jest.fn()}
          onSelectPreset={jest.fn()}
          onSelectSaved={jest.fn()}
          onOpenTicker={jest.fn()}
          originScreen={SCREEN}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("screen ticker links name the saved screen (#514)", () => {
  it("a loaded saved screen's ticker links carry from=screen and the date", async () => {
    renderPanel(STORED);
    const link = await screen.findByRole("link", { name: "NTSK" });
    const href = new URL(link.getAttribute("href") ?? "", "http://x");
    expect(href.pathname).toBe("/en/stock/NTSK/chart");
    expect(href.searchParams.get("from")).toBe("screen:a24b4986");
    expect(href.searchParams.get("as_of")).toBe("2026-12-07");
  });

  it("an edited screen's links name no origin", async () => {
    const edited = { ...STORED, where: astToWhere(rsAtLeast(90)) } as UniverseQueryV1;
    renderPanel(edited);
    const link = await screen.findByRole("link", { name: "NTSK" });
    expect(new URL(link.getAttribute("href") ?? "", "http://x").searchParams.get("from")).toBeNull();
  });
});

describe("screenLinkOrigin", () => {
  it("matches the query the panel runs for a stored screen, not the stored form", async () => {
    const onSpecChange = jest.fn();
    // The panel's own query for the stored screen, as it reports it up when edited and undone.
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <InlineScreenerPanel
            spec={STORED}
            activePresetId={null}
            asOf="2026-12-07"
            presets={[]}
            savedScreens={[]}
            fields={[]}
            onSpecChange={onSpecChange}
            onSelectPreset={jest.fn()}
            onSelectSaved={jest.fn()}
            initialWhere={STORED.where}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(onSpecChange).toHaveBeenCalled();
    const query = onSpecChange.mock.calls.at(-1)![0] as UniverseQueryV1;
    expect(JSON.stringify(query)).not.toBe(JSON.stringify(STORED));
    expect(screenLinkOrigin(query, SCREEN)).toEqual({ kind: "screen", id: "a24b4986" });
    expect(screenLinkOrigin(STORED, null)).toBeNull();
  });
});
