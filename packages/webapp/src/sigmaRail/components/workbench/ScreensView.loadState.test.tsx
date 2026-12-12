import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { fetchFields, fetchTemplate, fetchTemplates, previewIr } from "../../api/screens";
import { astToWhere } from "../../lib/screenAst";
import { screenTemplateDetailQuery } from "../../lib/screenCatalogQueries";
import type { SavedScreen, ScreenTemplateDetail, UniverseQueryV1 } from "../../types";
import { ScreensView } from "./ScreensView";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../../api/screens", () => ({
  previewIr: jest.fn(),
  previewScreen: jest.fn().mockResolvedValue({ rows: [], count: 0 }),
  fetchAsOfRange: jest.fn().mockResolvedValue(["2026-12-07"]),
  fetchScreenSparklines: jest.fn().mockResolvedValue({ series: {} }),
  fetchTemplates: jest.fn(),
  fetchTemplate: jest.fn(),
  fetchFields: jest.fn(),
  fetchSavedScreens: jest.fn().mockResolvedValue({ screens: [] }),
  createSavedScreen: jest.fn(),
  updateSavedScreen: jest.fn(),
}));
jest.mock("./FieldPickerProvider", () => ({ useFieldPicker: () => ({ openPicker: jest.fn() }) }));
// The membership history posts the whole-period query: rendered means it would have run.
jest.mock("./MembershipOverTime", () => ({ MembershipOverTime: () => <div data-testid="membership-history" /> }));
jest.mock("./ScreenerMembershipHistory", () => ({
  ScreenerMembershipHistory: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
}));

const specWith = (field: string, value: number) =>
  ({
    version: 1,
    from: "daily_screener",
    where: astToWhere({ type: "all", items: [{ type: "gte", left: { type: "col", name: field }, right: { type: "lit", value } }] }),
  }) as unknown as UniverseQueryV1;

const HIGH_RS = specWith("rs_rating", 90);
const CANSLIM = specWith("eps_rating", 80);
const MOMENTUM: SavedScreen = { id: 41, name: "My momentum", spec: specWith("close", 5) } as unknown as SavedScreen;

/** A template detail request the test answers when it chooses. */
function deferredTemplates() {
  const pending = new Map<string, (detail: ScreenTemplateDetail) => void>();
  (fetchTemplate as jest.Mock).mockImplementation(
    (id: string) => new Promise<ScreenTemplateDetail>((resolve) => pending.set(id, resolve)),
  );
  return {
    answer: async (id: string, spec: UniverseQueryV1) => {
      await waitFor(() => expect(pending.has(id)).toBe(true));
      await act(async () => pending.get(id)!({ id, label: id, spec }));
    },
  };
}

function view(client: QueryClient, props: Partial<React.ComponentProps<typeof ScreensView>> = {}) {
  return (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ScreensView
          initialTemplateId="high_rs"
          initialAsOfDate="2026-12-07"
          onNavigateToChart={jest.fn()}
          onSendToStrategy={jest.fn()}
          loadedScreen={null}
          {...props}
        />
      </MemoryRouter>
    </QueryClientProvider>
  );
}
const newClient = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });

/** Let the page's other requests (templates, fields, dates) settle. */
async function settle() {
  await waitFor(() => expect(fetchTemplates).toHaveBeenCalled());
  await act(async () => new Promise((resolve) => setTimeout(resolve, 30)));
}

const previewedFields = () =>
  (previewIr as jest.Mock).mock.calls.map(([{ spec }]) => JSON.stringify(spec.where));

beforeEach(() => {
  jest.clearAllMocks();
  (fetchTemplates as jest.Mock).mockResolvedValue([
    { id: "high_rs", label: "High Relative Strength" },
    { id: "canslim", label: "CANSLIM" },
  ]);
  (fetchFields as jest.Mock).mockResolvedValue([]);
  (previewIr as jest.Mock).mockResolvedValue({ rows: [{ ticker: "AAA", close: 10 }], count: 1 });
});

describe("Screens runs nothing until the screen's definition is known (#416)", () => {
  it("sends no preview while the template detail is pending, and says which screen is loading", async () => {
    const templates = deferredTemplates();
    render(view(newClient()));
    await settle();

    expect(previewIr).not.toHaveBeenCalled();
    expect(screen.queryByTestId("membership-history")).toBeNull();
    expect(screen.getByTestId("screen-loading")).toHaveTextContent("Loading High Relative Strength…");
    expect(screen.queryByText("All stocks match")).toBeNull();
    expect(screen.queryByText("No filter yet")).toBeNull();
    expect(screen.queryByTestId("screen-start")).toBeNull();

    await templates.answer("high_rs", HIGH_RS);
    expect(await screen.findByText("1 matches")).toBeInTheDocument();
    expect(screen.getByTestId("membership-history")).toBeInTheDocument();
    // One run, of the template's own filter.
    expect(previewedFields()).toEqual([JSON.stringify(HIGH_RS.where)]);
  });

  it("does not run the previous template while the next one loads", async () => {
    const templates = deferredTemplates();
    const client = newClient();
    const { rerender } = render(view(client));
    await templates.answer("high_rs", HIGH_RS);
    await screen.findByText("1 matches");

    rerender(view(client, { initialTemplateId: "canslim" }));
    expect(await screen.findByTestId("screen-loading")).toHaveTextContent("Loading CANSLIM…");
    await act(async () => new Promise((resolve) => setTimeout(resolve, 30)));
    expect(previewedFields()).toEqual([JSON.stringify(HIGH_RS.where)]);

    await templates.answer("canslim", CANSLIM);
    await waitFor(() => expect(previewedFields()).toEqual([JSON.stringify(HIGH_RS.where), JSON.stringify(CANSLIM.where)]));
    expect(screen.getByTestId("screen-name")).toHaveTextContent("CANSLIM");
  });

  it("shows no screen under a template's name when that template fails to load", async () => {
    (fetchTemplate as jest.Mock).mockImplementation(async (id: string) => {
      if (id === "canslim") throw new Error("Gateway Timeout");
      return { id, label: id, spec: HIGH_RS };
    });
    const client = newClient();
    const { rerender } = render(view(client));
    await screen.findByText("1 matches");

    rerender(view(client, { initialTemplateId: "canslim" }));
    expect(await screen.findByTestId("screens-error-template")).toHaveTextContent(/^Couldn't load the chosen screen\. Gateway TimeoutRetry$/);
    await act(async () => new Promise((resolve) => setTimeout(resolve, 30)));
    // The previous template is not run, nor shown, as CANSLIM.
    expect(previewedFields()).toEqual([JSON.stringify(HIGH_RS.where)]);
    expect(screen.queryByTestId("membership-history")).toBeNull();
    expect(screen.queryByText("1 matches")).toBeNull();
  });

  it("runs nothing, not even the default template, while a saved screen named by the address loads", async () => {
    const client = newClient();
    const { rerender } = render(view(client, { initialTemplateId: undefined, savedScreenPending: true }));
    await settle();
    expect(fetchTemplate).not.toHaveBeenCalled();
    expect(previewIr).not.toHaveBeenCalled();
    expect(screen.getByTestId("screen-loading")).toHaveTextContent("Loading the saved screen…");

    rerender(view(client, { initialTemplateId: undefined, savedScreenPending: false, loadedScreen: MOMENTUM }));
    expect(await screen.findByText("1 matches")).toBeInTheDocument();
    expect(previewedFields()).toEqual([JSON.stringify(MOMENTUM.spec.where)]);
    expect(fetchTemplate).not.toHaveBeenCalled();
  });

  it("asks for a template's definition once when Studio has already asked for it", async () => {
    (fetchTemplate as jest.Mock).mockResolvedValue({ id: "high_rs", label: "High Relative Strength", spec: HIGH_RS });
    const client = newClient();
    // Studio's address handling loads the template the address names through the same query.
    const studio = client.fetchQuery(screenTemplateDetailQuery("high_rs"));
    render(view(client));
    await studio;
    await screen.findByText("1 matches");
    expect(fetchTemplate).toHaveBeenCalledTimes(1);
    expect(fetchTemplates).toHaveBeenCalledTimes(1);
    expect(fetchFields).toHaveBeenCalledTimes(1);
  });
});

describe("Screens names the loaded screen (#417)", () => {
  it("shows a template's name and kind, with Save and Use in strategy beside it", async () => {
    (fetchTemplate as jest.Mock).mockResolvedValue({ id: "high_rs", label: "High Relative Strength", spec: HIGH_RS });
    render(view(newClient()));
    await screen.findByText("1 matches");
    const name = screen.getByTestId("screen-name");
    expect(name).toHaveTextContent("High Relative Strength");
    expect(screen.getByTestId("screen-kind")).toHaveTextContent("System template");
    const toolbar = name.parentElement!;
    expect(within(toolbar).getByRole("button", { name: "Save" })).toBeEnabled();
    expect(within(toolbar).getByRole("button", { name: "Use in strategy" })).toBeEnabled();
  });

  it("shows a saved screen's name and kind", async () => {
    (fetchTemplate as jest.Mock).mockResolvedValue({ id: "high_rs", label: "High Relative Strength", spec: HIGH_RS });
    render(view(newClient(), { loadedScreen: MOMENTUM }));
    await screen.findByText("1 matches");
    expect(screen.getByTestId("screen-name")).toHaveTextContent("My momentum");
    expect(screen.getByTestId("screen-kind")).toHaveTextContent("Saved screen");
  });

  it("offers no Save or Use in strategy while the screen is loading", async () => {
    deferredTemplates();
    render(view(newClient()));
    await settle();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Use in strategy" })).toBeDisabled();
  });
});
