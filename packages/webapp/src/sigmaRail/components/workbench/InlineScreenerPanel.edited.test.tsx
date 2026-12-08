import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";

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
// The editor is a button that applies one edit.
jest.mock("./UniverseTreeEditor", () => ({
  ...jest.requireActual("./UniverseTreeEditor"),
  UniverseTreeEditor: ({ onChange }: { onChange: (node: unknown) => void }) => (
    <button
      type="button"
      onClick={() =>
        onChange({
          id: "g1",
          type: "all",
          items: [{ id: "f1", type: "gte", left: { type: "col", name: "eps_rating" }, right: { type: "lit", value: 90 } }],
        })
      }
    >
      Apply edit
    </button>
  ),
}));

const TEMPLATE = {
  version: 1,
  from: "daily_screener",
  where: { type: "all", items: [{ type: "gte", left: { type: "col", name: "rs_rating" }, right: { type: "lit", value: 80 } }] },
} as unknown as UniverseQueryV1;

describe("Screens says when a loaded template was edited (#548)", () => {
  it("shows nothing for the template as loaded, and says so once it is edited", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    // The page passes each edit back down, as Screens does.
    function Page() {
      const [spec, setSpec] = useState(TEMPLATE);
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
              templateSpec={TEMPLATE}
            />
          </MemoryRouter>
        </QueryClientProvider>
      );
    }
    render(<Page />);
    await screen.findByText("1 matches");
    expect(screen.queryByTestId("screen-edited")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.click(screen.getByRole("button", { name: "Apply edit" }));
    expect(await screen.findByTestId("screen-edited")).toHaveTextContent("Edited from the template, not saved");
  });
});
