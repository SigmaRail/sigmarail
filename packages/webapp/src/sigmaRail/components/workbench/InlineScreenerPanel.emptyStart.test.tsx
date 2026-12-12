import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { previewIr } from "../../api/screens";
import type { ScreenField, ScreenPreset, UniverseQueryV1 } from "../../types";
import { InlineScreenerPanel } from "./InlineScreenerPanel";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../../api/screens", () => ({
  previewIr: jest.fn().mockResolvedValue({ rows: [{ ticker: "AAA", close: 10 }], count: 1 }),
  previewScreen: jest.fn().mockResolvedValue({ rows: [], count: 0 }),
  fetchAsOfRange: jest.fn().mockResolvedValue(["2026-12-07"]),
  fetchScreenSparklines: jest.fn().mockResolvedValue({ series: {} }),
  fetchStockIntrospection: jest.fn().mockReturnValue(new Promise(() => undefined)),
}));
jest.mock("./FieldPickerProvider", () => ({ useFieldPicker: () => ({ openPicker: jest.fn() }) }));
jest.mock("./MembershipOverTime", () => ({ MembershipOverTime: () => <div data-testid="membership" /> }));
jest.mock("./ScreenerMembershipHistory", () => ({
  ScreenerMembershipHistory: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
}));

const EMPTY = { version: 1, from: "daily_screener", where: null } as unknown as UniverseQueryV1;
const FILTERED = {
  version: 1,
  from: "daily_screener",
  where: { type: "all", items: [{ type: "gte", left: { type: "col", name: "rs_rating" }, right: { type: "lit", value: 80 } }] },
} as unknown as UniverseQueryV1;

function renderPanel(
  spec: UniverseQueryV1,
  templateSpec: UniverseQueryV1 | null = null,
  extra: { presets?: ScreenPreset[]; onSelectPreset?: (id: string) => void; fields?: ScreenField[] } = {},
) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <InlineScreenerPanel
          spec={spec}
          activePresetId={null}
          asOf="2026-12-07"
          presets={extra.presets ?? []}
          savedScreens={[]}
          fields={extra.fields ?? []}
          onSpecChange={jest.fn()}
          onSelectPreset={extra.onSelectPreset ?? jest.fn()}
          onSelectSaved={jest.fn()}
          templateSpec={templateSpec}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => (previewIr as jest.Mock).mockClear());

describe("Screens from empty (#554)", () => {
  it("shows the first steps and runs no whole-market query until a filter exists", async () => {
    renderPanel(EMPTY);
    expect(screen.getByTestId("screen-start")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add a filter" })).toBeInTheDocument();
    expect(screen.getAllByText("Pick how to rank").length).toBeGreaterThan(0);
    expect(screen.getByText("Choose how many to keep")).toBeInTheDocument();
    expect(screen.getAllByText("No filter yet").length).toBeGreaterThan(0);
    expect(screen.queryByText("All stocks match")).toBeNull();
    expect(screen.queryByTestId("membership")).toBeNull();
    await new Promise((r) => setTimeout(r, 50));
    expect(previewIr).not.toHaveBeenCalled();
  });

  it("offers example screens that load in one click (#610)", () => {
    const onSelectPreset = jest.fn();
    const presets = [
      { id: "p1", label: "Leaders" },
      { id: "p2", label: "Near highs" },
      { id: "p3", label: "Pullbacks" },
      { id: "p4", label: "Fourth" },
    ];
    renderPanel(EMPTY, null, { presets, onSelectPreset });
    const examples = screen.getByTestId("screen-start-examples");
    expect(examples).toHaveTextContent("See results now with an example:");
    expect(examples.querySelectorAll("button")).toHaveLength(3);
    fireEvent.click(screen.getByRole("button", { name: "Near highs" }));
    expect(onSelectPreset).toHaveBeenCalledWith("p2");
  });

  it("shows no example row while there are no presets", () => {
    renderPanel(EMPTY);
    expect(screen.queryByTestId("screen-start-examples")).toBeNull();
  });

  it("runs once the screen has a filter, or when a person loaded one", async () => {
    renderPanel(FILTERED);
    expect(await screen.findByText("1 matches")).toBeInTheDocument();
    expect(screen.queryByTestId("screen-start")).toBeNull();
  });

  it("runs a loaded template even when it has no filter", async () => {
    renderPanel(EMPTY, EMPTY);
    expect(await screen.findByText("1 matches")).toBeInTheDocument();
  });

  it("says what each result control does in plain words", () => {
    renderPanel(FILTERED);
    const html = document.body.innerHTML;
    expect(html).not.toMatch(/ORDER BY|Spec sort|limit_per_day|ClickHouse/);
    expect(screen.getByTitle(/Sort by: choose the field or formula/)).toBeInTheDocument();
    expect(screen.getByTitle(/Highest first\. Click for lowest first\./)).toBeInTheDocument();
    expect(screen.getByLabelText("Keep the top N stocks each day")).toBeInTheDocument();
  });

  it("runs nothing while a template's spec has not reached the panel yet", async () => {
    renderPanel(null as unknown as UniverseQueryV1, FILTERED);
    expect(screen.getByTestId("screen-start")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 50));
    expect(previewIr).not.toHaveBeenCalled();
  });

  it("never queries an empty screen while a loaded template's tree catches up", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const tree = (spec: UniverseQueryV1 | null, templateSpec: UniverseQueryV1 | null) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <InlineScreenerPanel
            spec={spec as UniverseQueryV1}
            activePresetId={null}
            asOf="2026-12-07"
            presets={[]}
            savedScreens={[]}
            fields={[]}
            onSpecChange={jest.fn()}
            onSelectPreset={jest.fn()}
            onSelectSaved={jest.fn()}
            templateSpec={templateSpec}
          />
        </MemoryRouter>
      </QueryClientProvider>
    );
    const { rerender } = render(tree(null, null));
    rerender(tree(null, FILTERED)); // the template arrived; the panel's spec has not
    rerender(tree(FILTERED, FILTERED)); // the spec arrived; the tree re-syncs a render later
    expect(await screen.findByText("1 matches")).toBeInTheDocument();
    for (const [args] of (previewIr as jest.Mock).mock.calls) {
      expect(JSON.stringify(args.spec.where)).toContain("rs_rating");
    }
  });
});

describe("Sort by names the field by its served title (#1004)", () => {
  const sorted = (field: string) => ({ ...FILTERED, order_by: [{ field, direction: "desc" }] }) as unknown as UniverseQueryV1;
  const FIELDS: ScreenField[] = [
    { name: "oneil_score", label: "O'Neil CAN SLIM score (score 0-100)", category: "growth" },
    { name: "build_id", label: "build_id", category: "other" },
  ];

  it("reads a loaded screen's sort by the field's title, with the exact name on hover", () => {
    renderPanel(sorted("oneil_score"), null, { fields: FIELDS });
    const label = screen.getByText("O'Neil CAN SLIM score (score 0-100)");
    expect(label).toHaveAttribute("title", "Exact name: oneil_score");
    expect(screen.queryByText("oneil_score")).toBeNull();
  });

  it("marks a sort field the list sends without a title", () => {
    renderPanel(sorted("build_id"), null, { fields: FIELDS });
    expect(screen.getByText("build_id (no plain name yet)")).toBeInTheDocument();
  });
});
