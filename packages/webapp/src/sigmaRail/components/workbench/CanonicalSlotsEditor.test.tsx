import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { rest } from "msw";
import { server } from "@sb/webapp-api-client/tests/mocks/server";
import { CanonicalSlotsEditor, emptyCanonicalStrategy } from "./CanonicalSlotsEditor";
import type { CanonicalStrategyDocument } from "./CanonicalSlotsEditor";
import type { UniverseQueryV1 } from "../../types";
import { migrateLegacyUniverseToCanonical } from "./legacyUniverseMigration";
import { FieldPickerProvider } from "./FieldPickerProvider";
import { irToFilterTrees, screenTreesForWhere } from "../../lib/filterTreeChips";

function Harness({ onDocument, initial, activeSlot }: {
  onDocument?: (document: CanonicalStrategyDocument) => void;
  initial?: CanonicalStrategyDocument;
  activeSlot?: "universe" | "alpha" | "portfolio" | "risk" | "execution";
}) {
  const [document, setDocument] = useState(() => initial ?? emptyCanonicalStrategy("Test strategy"));
  return <CanonicalSlotsEditor document={document} onChange={(next) => { setDocument(next); onDocument?.(next); }} activeSlot={activeSlot} />;
}

describe("canonical five-slot rule composition", () => {
  beforeEach(() => {
    server.use(
      rest.get("*/api/screens/fields", (_request, response, context) => response(context.json({ fields: [] }))),
      rest.get("*/api/screens/as-of-range", (_request, response, context) => response(context.json(["2026-11-27"]))),
      rest.post("*/api/screens/preview-ir", async (request, response, context) => {
        const body = await request.json() as { spec: UniverseQueryV1 };
        return response(context.json({
          as_of: "2026-11-27",
          count: 1,
          rows: [{ ticker: "SPY", close: 728.32 }],
          limit: body.spec.limit_per_day ?? 500,
          spec: body.spec,
        }));
      }),
    );
  });

  it("authors SPY membership from a typed expression and a catalog action", () => {
    let saved: CanonicalStrategyDocument | undefined;
    render(<Harness onDocument={(document) => { saved = document; }} />);
    fireEvent.click(screen.getByRole("button", { name: "+ Add rule" }));

    expect(screen.getByRole("heading", { name: "Compose universe rule" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Apply rule" })).toBeDisabled();

    fireEvent.change(screen.getByRole("textbox", { name: "Rule name" }), { target: { value: "SPY membership" } });
    fireEvent.click(screen.getByRole("button", { name: "+ condition" }));
    expect(screen.getByRole("button", { name: "Apply rule" })).toBeDisabled();
    fireEvent.click(screen.getByRole("combobox", { name: "Condition kind" }));
    fireEvent.click(screen.getByRole("option", { name: "ticker is in list" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Ticker list" }), { target: { value: "SPY" } });
    fireEvent.click(screen.getByRole("combobox", { name: "Add expression action" }));
    fireEvent.click(screen.getByRole("option", { name: /Include candidate/ }));
    fireEvent.click(screen.getByRole("button", { name: "Apply rule" }));

    expect(screen.getByText("SPY membership")).toBeVisible();
    expect(screen.getByText(/when ticker in \{SPY\}/)).toBeVisible();
    expect(screen.getByText(/include candidate/)).toBeVisible();
    expect(saved?.slots.universe.rules[0]?.when).toEqual({ type: "in_tickers", tickers: ["SPY"] });
  });

  it("starts with all slots empty and no implicit risk selection", () => {
    const document: CanonicalStrategyDocument = emptyCanonicalStrategy("Empty");
    expect(Object.values(document.slots).every((slot) => slot.rules.length === 0)).toBe(true);
    expect(document.slots.risk.mode).toBeNull();
  });

  it("opens the slot requested by the strategy URL", () => {
    render(<Harness activeSlot="portfolio" />);
    expect(screen.getByRole("heading", { name: "Portfolio" })).toBeVisible();
    expect(screen.getByText(/No rules configured/)).toBeVisible();
  });

  it("adds a minimal screener query and binds its outputs and row cap to the saved query", async () => {
    let saved: CanonicalStrategyDocument | undefined;
    server.use(rest.get("*/api/screens/fields", (_request, response, context) => response(context.json({
      fields: [{ name: "close", label: "Close", category: "price", type: "number" }],
    }))));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><FieldPickerProvider><Harness onDocument={(document) => { saved = document; }} /></FieldPickerProvider></QueryClientProvider>);

    expect(screen.getByRole("heading", { name: "Screener query" })).toBeVisible();
    expect(screen.getByText(/No screener query is configured/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Add screener query" }));

    expect(saved?.universe_query).toMatchObject({
      version: 1,
      from: "screener",
      select: ["ticker"],
      where: { type: "all", items: [] },
      order_by: [],
      limit_per_day: 5000,
    });
    expect(saved?.universe_query?.where).toEqual({ type: "all", items: [] });
    expect(saved?.slots.universe.rules).toEqual([]);
    expect(screen.getByText(/Source: screener/)).toBeVisible();
    fireEvent.click(screen.getByRole("combobox", { name: "Add output field" }));
    fireEvent.click(await screen.findByRole("option", { name: "Close · close" }));
    fireEvent.change(screen.getByRole("spinbutton", { name: "Rows per day" }), { target: { value: "250" } });
    expect(saved?.universe_query?.select).toEqual(["ticker", "close"]);
    expect(saved?.universe_query?.limit_per_day).toBe(250);
  });

  it("loads and runs the authored screener expression from the saved Universe query", async () => {
    let executedQuery: UniverseQueryV1 | undefined;
    server.use(rest.post("*/api/screens/preview-ir", async (request, response, context) => {
      const body = await request.json() as { spec: UniverseQueryV1 };
      executedQuery = body.spec;
      return response(context.json({
        as_of: "2026-11-27",
        count: 1,
        rows: [{ ticker: "SPY", close: 728.32 }],
        limit: 100,
        spec: body.spec,
      }));
    }));
    const document = emptyCanonicalStrategy("Screened strategy");
    const query = {
      version: 1,
      from: "screener",
      select: ["ticker", "close", "overall_score"],
      where: {
        type: "gte",
        left: { type: "col", name: "close" },
        right: { type: "lit", value: 10 },
      },
      order_by: [{ field: "overall_score", direction: "desc" }],
      limit_per_day: 100,
    } satisfies UniverseQueryV1;
    expect(irToFilterTrees(query.where)).toHaveLength(1);
    expect(screenTreesForWhere(query.where)).not.toBeNull();
    document.universe_query = query;
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><FieldPickerProvider><Harness initial={document} /></FieldPickerProvider></QueryClientProvider>);

    expect(screen.getByText(/Fields: ticker, close, overall_score/)).toBeVisible();
    expect(screen.getAllByRole("button", { name: /close.*10/ })[0]).toBeVisible();
    expect(await screen.findByTestId("canonical-universe-preview-table")).toBeVisible();
    expect(screen.getByText("SPY")).toBeVisible();
    await waitFor(() => expect(executedQuery?.where).toEqual(query.where));
    expect(executedQuery?.select).toEqual(query.select);
  });

  it("carries the legacy SPY screener AST into the canonical editor and executes the same AST", async () => {
    let executedQuery: UniverseQueryV1 | undefined;
    server.use(rest.post("*/api/screens/preview-ir", async (request, response, context) => {
      const body = await request.json() as { spec: UniverseQueryV1 };
      executedQuery = body.spec;
      return response(context.json({
        as_of: "2026-11-27",
        count: 1,
        rows: [{ ticker: "SPY", close: 728.32 }],
        limit: body.spec.limit_per_day ?? 500,
        spec: body.spec,
      }));
    }));
    const legacy = {
      strategy_name: "SPY Buy and Hold",
      stages: [],
      universe: {
        source: "screener",
        screen: [{ op: "eq", left: "ticker", right: "SPY" }],
        select: ["ticker", "close"],
        limit_per_day: 100,
      },
    } as never;
    const savedQuery = {
      version: 2,
      spine: "screener_price_tech_daily",
      select: ["ticker", "close", "overall_score"],
      where: { type: "eq", left: { type: "col", name: "ticker" }, right: { type: "lit", value: "SPY" } },
      order_by: [{ field: "overall_score", direction: "desc" }],
      limit_per_day: 100,
    } satisfies UniverseQueryV1;
    const migration = migrateLegacyUniverseToCanonical(legacy, "migrated-spy-universe", savedQuery);
    expect(migration).not.toBeNull();
    const expectedWhere = migration!.document.universe_query?.where;
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><FieldPickerProvider><Harness initial={migration!.document} /></FieldPickerProvider></QueryClientProvider>);

    expect(await screen.findByTestId("canonical-universe-preview-table")).toBeVisible();
    expect(screen.getByText("SPY")).toBeVisible();
    expect(screen.getByRole("button", { name: /^ticker = "SPY"/ })).toBeVisible();
    expect(screen.getByText(/Sort: overall_score desc/)).toBeVisible();
    await waitFor(() => expect(executedQuery).toEqual(savedQuery));
    expect(executedQuery?.where).toEqual(expectedWhere);
  });

  it("preserves the exact compiled query during migration, including a non-default rank order", () => {
    const legacy = {
      strategy_name: "SPY Buy and Hold",
      stages: [],
      universe: {
        source: "screener",
        screen: [{ op: "eq", left: "ticker", right: "SPY" }],
        select: ["ticker", "close"],
        limit_per_day: 1,
      },
    } as never;
    const savedQuery = {
      version: 2,
      spine: "screener_price_tech_daily",
      select: ["ticker", "close", "overall_score"],
      where: { type: "eq", left: { type: "col", name: "ticker" }, right: { type: "lit", value: "SPY" } },
      order_by: [{ field: "overall_score", direction: "desc" }],
      limit_per_day: 1,
      computed: [{ alias: "score_copy", kind: "number", expr: { type: "col", name: "overall_score" } }],
    } satisfies UniverseQueryV1;

    const migration = migrateLegacyUniverseToCanonical(legacy, "migrated-spy", savedQuery);
    expect(migration?.document.universe_query).toEqual(savedQuery);
    expect(migration?.report.join(" ")).toContain("exact saved executable query was retained");
  });

  it("loads the SPY screener expression and supported behavior into the five canonical slot editors", async () => {
    const legacy = {
      strategy_name: "SPY Buy and Hold — ClickHouse Universe",
      stages: [],
      universe: {
        source: "screener",
        screen: [{ op: "eq", left: "ticker", right: "SPY" }],
        select: ["ticker", "close", "closeadj", "atr_14_pct"],
        limit_per_day: 1,
      },
      alpha: { mode: "always_long", insight_period_days: 730 },
      sizing: { policy: "equal_weight", max_weight: 1, max_positions: 1, target_exposure: 1 },
      execution: { type: "market_order", fill_session: "moo" },
    } as never;
    const savedQuery = {
      version: 2,
      spine: "screener_price_tech_daily",
      select: ["ticker", "close", "overall_score"],
      where: { type: "eq", left: { type: "col", name: "ticker" }, right: { type: "lit", value: "SPY" } },
      order_by: [{ field: "overall_score", direction: "desc" }],
      limit_per_day: 1,
    } satisfies UniverseQueryV1;
    const migration = migrateLegacyUniverseToCanonical(legacy, "migrated-spy", savedQuery);
    expect(migration).not.toBeNull();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><FieldPickerProvider><Harness initial={migration!.document} /></FieldPickerProvider></QueryClientProvider>);

    expect(await screen.findByTestId("canonical-universe-preview-table")).toBeVisible();
    expect(screen.getByRole("button", { name: /^ticker = "SPY"/ })).toBeVisible();
    expect(screen.getByText("Include screener results")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Alpha" }));
    expect(screen.getByText("Emit long insight")).toBeVisible();
    expect(screen.getByText(/emit up insight \(730d\)/)).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Portfolio" }));
    expect(screen.getByText("Allocate full exposure")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Risk" }));
    expect(screen.getByLabelText("Explicitly select no risk rules")).not.toBeChecked();
    expect(screen.getByText(/No rules configured/)).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Execution" }));
    expect(screen.getByText("Submit market-on-open orders")).toBeVisible();
  });

  it("shows and previews a saved SQL screener predicate without claiming the filter is empty", async () => {
    let executedQuery: UniverseQueryV1 | undefined;
    server.use(rest.post("*/api/screens/preview-ir", async (request, response, context) => {
      const body = await request.json() as { spec: UniverseQueryV1 };
      executedQuery = body.spec;
      return response(context.json({
        as_of: "2026-11-27",
        count: 1,
        rows: [{ ticker: "SPY" }],
        limit: 1,
        spec: body.spec,
      }));
    }));
    const document = emptyCanonicalStrategy("SQL screener expression");
    document.universe_query = {
      version: 2,
      from: "screener",
      select: ["ticker"],
      where: undefined as never,
      where_sql: "ticker = 'SPY'",
      order_by: [],
      limit_per_day: 1,
    };
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><FieldPickerProvider><Harness initial={document} /></FieldPickerProvider></QueryClientProvider>);

    expect(screen.getByText("ticker = 'SPY'")).toBeVisible();
    expect(screen.getByText(/Saved screener expression \(read-only\)/)).toBeVisible();
    expect(screen.queryByText(/No screener filters are active/)).not.toBeInTheDocument();
    expect(await screen.findByTestId("canonical-universe-preview-table")).toBeVisible();
    await waitFor(() => expect(executedQuery?.where_sql).toBe("ticker = 'SPY'"));
  });

  it("shows the query-level empty filter sentinel as no active screener filters", async () => {
    let executedQuery: UniverseQueryV1 | undefined;
    server.use(rest.post("*/api/screens/preview-ir", async (request, response, context) => {
      const body = await request.json() as { spec: UniverseQueryV1 };
      executedQuery = body.spec;
      return response(context.json({
        as_of: "2026-11-27",
        count: 1,
        rows: [{ ticker: "SPY", close: 728.32 }],
        limit: body.spec.limit_per_day ?? 500,
        spec: body.spec,
      }));
    }));
    const document = emptyCanonicalStrategy("Unfiltered screener");
    document.universe_query = {
      version: 1,
      from: "screener",
      select: ["ticker", "close"],
      where: { type: "all", items: [] },
      order_by: [{ field: "ticker", direction: "asc" }],
      limit_per_day: 100,
    };
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><FieldPickerProvider><Harness initial={document} /></FieldPickerProvider></QueryClientProvider>);

    expect(screen.getByText(/No screener filters are active/)).toBeVisible();
    expect(await screen.findByTestId("canonical-universe-preview-table")).toBeVisible();
    await waitFor(() => expect(executedQuery).toBeDefined());
    expect(executedQuery?.where).toEqual({ type: "all", items: [] });
  });

  it("removing the last screener filter saves the query-level empty all sentinel", async () => {
    let saved: CanonicalStrategyDocument | undefined;
    const document = emptyCanonicalStrategy("Remove last screener filter");
    document.universe_query = {
      version: 1,
      from: "screener",
      select: ["ticker", "close"],
      where: { type: "gte", left: { type: "col", name: "close" }, right: { type: "lit", value: 10 } },
      order_by: [{ field: "ticker", direction: "asc" }],
      limit_per_day: 100,
    };
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><FieldPickerProvider><Harness initial={document} onDocument={(next) => { saved = next; }} /></FieldPickerProvider></QueryClientProvider>);

    expect(await screen.findByTestId("canonical-universe-preview-table")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: /Remove filter/ }));
    await waitFor(() => expect(saved?.universe_query?.where).toEqual({ type: "all", items: [] }));
  });

  it("shows a loading state while market dates are still being fetched", async () => {
    server.use(rest.get("*/api/screens/as-of-range", (_request, response, context) =>
      response(context.delay(100), context.json(["2026-11-27"])),
    ));
    const document = emptyCanonicalStrategy("Slow screener dates");
    document.universe_query = {
      version: 1,
      from: "screener",
      select: ["ticker", "close"],
      where: { type: "eq", left: { type: "col", name: "ticker" }, right: { type: "lit", value: "SPY" } },
      order_by: [{ field: "ticker", direction: "asc" }],
      limit_per_day: 10,
    };
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><FieldPickerProvider><Harness initial={document} /></FieldPickerProvider></QueryClientProvider>);

    expect(await screen.findByText("Finding the latest available market session…")).toBeVisible();
    expect(screen.queryByText("No market dates are available for the screener preview.")).not.toBeInTheDocument();
    expect(await screen.findByTestId("canonical-universe-preview-table")).toBeVisible();
    expect(screen.getByText("SPY")).toBeVisible();
  });

  it("offers only canonical portfolio actions with explicit target sizing", () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Portfolio" }));
    fireEvent.click(screen.getByRole("button", { name: "+ Add rule" }));
    fireEvent.click(screen.getByRole("combobox", { name: "Add expression action" }));
    expect(screen.getByRole("option", { name: /Set target weight/ })).toBeVisible();
    expect(screen.queryByRole("option", { name: /Enter position/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Add to position/ })).not.toBeInTheDocument();
  });

  it("limits expression units to those declared for the active slot", () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "+ Add rule" }));
    fireEvent.click(screen.getByRole("button", { name: "+ condition" }));
    fireEvent.click(screen.getByRole("combobox", { name: "Condition kind" }));

    expect(screen.getByRole("option", { name: "comparison" })).toBeVisible();
    expect(screen.queryByRole("option", { name: "between" })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "col_gte" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("option", { name: "comparison" }));
    fireEvent.click(screen.getAllByRole("combobox", { name: "Operand kind" })[0]);

    expect(screen.getByRole("option", { name: "col" })).toBeVisible();
    expect(screen.queryByRole("option", { name: "pos" })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "ref" })).not.toBeInTheDocument();
  });
});
