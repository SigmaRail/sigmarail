import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";

import { previewIr } from "../../api/screens";
import type { UniverseQueryV1 } from "../../types";
import { InlineScreenerPanel } from "./InlineScreenerPanel";

/** A screen that reruns keeps what a person is reading until the new results replace it (#1000). */

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../../api/screens", () => ({
  previewIr: jest.fn(),
  previewScreen: jest.fn().mockResolvedValue({ rows: [], count: 0 }),
  fetchAsOfRange: jest.fn().mockResolvedValue(["2026-12-07"]),
  fetchScreenSparklines: jest.fn().mockResolvedValue({ series: {} }),
  fetchStockIntrospection: jest.fn().mockReturnValue(new Promise(() => undefined)),
}));
jest.mock("./FieldPickerProvider", () => ({ useFieldPicker: () => ({ openPicker: jest.fn() }) }));
jest.mock("./ScreenerMembershipHistory", () => ({ ScreenerMembershipHistory: () => null }));
// The filter editor is a button that applies one edit to the loaded screen.
jest.mock("./UniverseTreeEditor", () => ({
  ...jest.requireActual("./UniverseTreeEditor"),
  UniverseTreeEditor: ({ onChange }: { onChange: (node: unknown) => void }) => (
    <button
      type="button"
      onClick={() =>
        onChange({ id: "g1", type: "all", items: [{ id: "f1", type: "gte", left: { type: "col", name: "eps_rating" }, right: { type: "lit", value: 90 } }] })
      }
    >
      Apply edit
    </button>
  ),
}));

const LEADERS = {
  version: 1,
  from: "daily_screener",
  where: { type: "all", items: [{ type: "gte", left: { type: "col", name: "rs_rating" }, right: { type: "lit", value: 80 } }] },
} as unknown as UniverseQueryV1;
const LAGGARDS = {
  version: 1,
  from: "daily_screener",
  where: { type: "all", items: [{ type: "lte", left: { type: "col", name: "rs_rating" }, right: { type: "lit", value: 20 } }] },
} as unknown as UniverseQueryV1;

const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });
let loadScreen: (spec: UniverseQueryV1) => void = () => {};

function Page({ queryClient }: { queryClient: QueryClient }) {
  const [template, setTemplate] = useState(LEADERS);
  const [spec, setSpec] = useState(LEADERS);
  loadScreen = (next) => {
    setTemplate(next);
    setSpec(next);
  };
  return (
    <QueryClientProvider client={queryClient}>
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
          templateSpec={template}
        />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  jest.clearAllMocks();
  (previewIr as jest.Mock).mockResolvedValueOnce({ rows: [{ ticker: "AAA", close: 10 }, { ticker: "BBB", close: 20 }], count: 2 });
});

describe("Screener reruns (#1000, designer on 94cbbc56)", () => {
  it("keeps the old rows and count, and says Updating…, while an edited screen reruns", async () => {
    (previewIr as jest.Mock).mockReturnValueOnce(new Promise(() => undefined));
    render(<Page queryClient={client()} />);
    await screen.findByText("2 matches");
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.click(screen.getByRole("button", { name: "Apply edit" }));
    // The edit reaches the server after the panel's short pause.
    await act(async () => new Promise((resolve) => setTimeout(resolve, 600)));
    expect(previewIr).toHaveBeenCalledTimes(2);
    expect(screen.getByText("2 matches")).toBeInTheDocument();
    expect(screen.getByText("AAA")).toBeInTheDocument();
    expect(screen.getByText("BBB")).toBeInTheDocument();
    // (The filter dialog is still open, so the page behind it is read by text.)
    expect(screen.getByText("Updating…").closest("[role=status]")).toHaveTextContent(/^Updating…$/);
    expect(screen.queryByText("Loading this screen's results…")).toBeNull();
  });

  it("never shows one screen's rows under another screen's name", async () => {
    (previewIr as jest.Mock).mockReturnValueOnce(new Promise(() => undefined));
    render(<Page queryClient={client()} />);
    await screen.findByText("AAA");
    act(() => loadScreen(LAGGARDS));
    expect(await screen.findByText("Loading this screen's results…")).toBeInTheDocument();
    expect(screen.queryByText("AAA")).toBeNull();
    expect(screen.queryByText("2 matches")).toBeNull();
  });
});
