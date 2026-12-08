import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";

import { previewIr } from "../../api/screens";
import type { UniverseQueryV1 } from "../../types";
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
// The editor is a button that applies one edit: a filter on a field no loaded screen uses.
jest.mock("./UniverseTreeEditor", () => ({
  ...jest.requireActual("./UniverseTreeEditor"),
  UniverseTreeEditor: ({ onChange }: { onChange: (node: unknown) => void }) => {
    const apply = (value: number) =>
      onChange({
        id: "g1",
        type: "all",
        items: [{ id: "f1", type: "gte", left: { type: "col", name: "edited_field" }, right: { type: "lit", value } }],
      });
    return (
      <>
        <button type="button" onClick={() => apply(1)}>
          Apply edit
        </button>
        <button type="button" onClick={() => apply(2)}>
          Apply second edit
        </button>
      </>
    );
  },
}));

const where = (name: string) => ({
  type: "all",
  items: [{ type: "gte", left: { type: "col", name }, right: { type: "lit", value: 80 } }],
});
const SCREEN_A = { version: 1, from: "daily_screener", where: where("rs_rating") } as unknown as UniverseQueryV1;
const SCREEN_B = { version: 1, from: "daily_screener", where: where("eps_rating") } as unknown as UniverseQueryV1;
// Another template whose filter is the same as A's: only the daily limit differs.
const SCREEN_C = { ...SCREEN_A, limit_per_day: 7 } as unknown as UniverseQueryV1;

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onSpecChange = jest.fn();
  // The parent doesn't echo edits back, as when a load lands before the edit's report.
  const tree = (spec: UniverseQueryV1) => (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <InlineScreenerPanel
          spec={spec}
          activePresetId={null}
          asOf="2026-12-07"
          presets={[]}
          savedScreens={[]}
          fields={[]}
          onSpecChange={onSpecChange}
          onSelectPreset={jest.fn()}
          onSelectSaved={jest.fn()}
          templateSpec={spec}
        />
      </MemoryRouter>
    </QueryClientProvider>
  );
  const view = render(tree(SCREEN_A));
  return { onSpecChange, load: (spec: UniverseQueryV1) => view.rerender(tree(spec)) };
}

function edit() {
  if (!screen.queryByRole("button", { name: "Apply edit" })) fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  fireEvent.click(screen.getByRole("button", { name: "Apply edit" }));
}
const calls = () => (previewIr as jest.Mock).mock.calls.map(([args]) => JSON.stringify(args.spec));
const settle = () => new Promise((r) => setTimeout(r, 450));

beforeEach(() => (previewIr as jest.Mock).mockClear());

describe("Loading a screen after editing another (#592)", () => {
  it("runs the edits on the screen they were made on", async () => {
    setup();
    await screen.findByText("1 matches");
    edit();
    await settle();
    expect(calls().some((c) => c.includes("edited_field"))).toBe(true);
  });

  it("runs no preview of the old edits on a newly loaded screen, and doesn't report them onto it", async () => {
    const { onSpecChange, load } = setup();
    await screen.findByText("1 matches");
    edit();
    const before = calls().length;
    onSpecChange.mockClear();
    load(SCREEN_B);
    await settle();
    const after = calls().slice(before);
    expect(after.some((c) => c.includes("eps_rating"))).toBe(true);
    expect(after.filter((c) => c.includes("edited_field"))).toEqual([]);
    for (const [reported] of onSpecChange.mock.calls) expect(JSON.stringify(reported)).not.toContain("edited_field");
  });

  it("drops the old edits even when the new screen's filter is the one they started from", async () => {
    const { load } = setup();
    await screen.findByText("1 matches");
    edit();
    const before = calls().length;
    load(SCREEN_C);
    await settle();
    const after = calls().slice(before);
    expect(after.some((c) => c.includes('"limit_per_day":7') && c.includes("rs_rating"))).toBe(true);
    expect(after.filter((c) => c.includes("edited_field"))).toEqual([]);
  });

  it("keeps previewing normal edits when the parent echoes them back", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    function Echoing() {
      const [spec, setSpec] = useState(SCREEN_A);
      return (
        <QueryClientProvider client={client}>
          <MemoryRouter>
            <InlineScreenerPanel
              spec={spec}
              activePresetId={null}
              asOf="2026-12-07"
              presets={[]}
              savedScreens={[]}
              fields={[]}
              onSpecChange={setSpec}
              onSelectPreset={jest.fn()}
              onSelectSaved={jest.fn()}
              templateSpec={SCREEN_A}
            />
          </MemoryRouter>
        </QueryClientProvider>
      );
    }
    render(<Echoing />);
    await screen.findByText("1 matches");
    edit();
    await settle();
    expect(calls().some((c) => c.includes("edited_field"))).toBe(true);
    // The echo came back and the latest preview still runs the edits, not the old filter.
    const last = calls()[calls().length - 1]!;
    expect(last).toContain("edited_field");
  });

  it("still reports a newer edit when the echo of an earlier one arrives late", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const reported: string[] = [];
    function SlowEcho() {
      const [spec, setSpec] = useState(SCREEN_A);
      return (
        <QueryClientProvider client={client}>
          <MemoryRouter>
            <InlineScreenerPanel
              spec={spec}
              activePresetId={null}
              asOf="2026-12-07"
              presets={[]}
              savedScreens={[]}
              fields={[]}
              onSpecChange={(next) => {
                reported.push(JSON.stringify(next.where));
                setTimeout(() => setSpec(next), 200);
              }}
              onSelectPreset={jest.fn()}
              onSelectSaved={jest.fn()}
              templateSpec={SCREEN_A}
            />
          </MemoryRouter>
        </QueryClientProvider>
      );
    }
    render(<SlowEcho />);
    await screen.findByText("1 matches");
    edit(); // reported at 350 ms, echoed at 550 ms
    await new Promise((r) => setTimeout(r, 400));
    fireEvent.click(screen.getByRole("button", { name: "Apply second edit" })); // pending until ~750 ms
    await new Promise((r) => setTimeout(r, 700));
    expect(reported.some((w) => w.includes('"value":2'))).toBe(true);
  });
});
