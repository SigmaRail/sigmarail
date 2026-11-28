import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { rest } from "msw";
import { server } from "@sb/webapp-api-client/tests/mocks/server";
import { AlgorithmStudioView } from "./AlgorithmStudioView";
import { FieldPickerProvider } from "./FieldPickerProvider";

jest.mock("../../api/strategy", () => ({
  decompilePipeline: jest.fn().mockRejectedValue(new Error("fixture cannot be decompiled")),
  validatePipeline: jest.fn().mockResolvedValue({ valid: true, warnings: [], diagnostics: [] }),
}));

jest.mock("./UniverseSlotCard", () => ({ UniverseSlotCard: () => null }));
jest.mock("../strategy/StrategyEditorView", () => ({ StrategyEditorView: () => null }));

jest.mock("./ScreenerQueryPreview", () => ({
  ScreenerQueryPreview: ({ query }: { query: unknown }) => <pre data-testid="saved-query-preview">{JSON.stringify(query)}</pre>,
}));

describe("AlgorithmStudioView compiled-only Universe recovery", () => {
  beforeEach(() => {
    server.use(rest.get("*/api/screens/fields", (_request, response, context) => response(context.json({ fields: [] }))));
  });

  it("offers the exact saved screener expression and carries it into a canonical draft", async () => {
    const onForkStrategy = jest.fn().mockResolvedValue(undefined);
    let authoredDocument: Record<string, unknown> | null = null;
    const query = {
      version: 2,
      spine: "screener_price_tech_daily",
      select: ["ticker", "close", "overall_score"],
      where: {
        type: "gte",
        left: { type: "col", name: "close" },
        right: { type: "lit", value: 10 },
      },
      order_by: [{ field: "overall_score", direction: "desc" }],
      limit_per_day: 100,
    };

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={queryClient}><FieldPickerProvider><MemoryRouter initialEntries={["/en/strategies/compiled-only?slot=universe"]}>
      <AlgorithmStudioView
        loadedSpec={{
          ir_id: "compiled-only",
          title: "Compiled strategy",
          spec: { Framework: { UniverseSelection: { Parameters: { query } } } },
        } as never}
        onSelectUniverseChoice={jest.fn()}
        onChangeFramework={jest.fn()}
        onChangeAuthoredPipeline={(document) => { authoredDocument = document as unknown as Record<string, unknown>; }}
        onChangeIrId={jest.fn()}
        onChangeTitle={jest.fn()}
        onForkStrategy={onForkStrategy}
      />
    </MemoryRouter></FieldPickerProvider></QueryClientProvider>);

    expect(await screen.findByRole("heading", { name: "The saved strategy has no recoverable authored document" })).toBeVisible();
    expect(screen.getByRole("heading", { name: "Create an editable copy of this strategy" })).toBeVisible();
    expect(screen.getByTestId("saved-query-preview")).toHaveTextContent(JSON.stringify(query));
    expect(screen.queryByText("No screener query is configured")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Create editable copy with migrated rules" }));

    await waitFor(() => expect(onForkStrategy).toHaveBeenCalledTimes(1));
    expect(authoredDocument?.universe_query).toEqual(query);
    expect(screen.getByRole("heading", { name: "Screener query" })).toBeVisible();
    expect(screen.getAllByRole("button", { name: /close.*10/i })[0]).toBeVisible();
    expect((authoredDocument?.slots as Record<string, { rules: unknown[] }>).alpha.rules).toEqual([]);
    expect((authoredDocument?.slots as Record<string, { rules: unknown[] }>).portfolio.rules).toEqual([]);
  });
});
