import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { DataTable, type GridColumn } from "./DataTable";

/** The shared table's built-in formats write values as every Studio page does (#1003 step 6). */

type Row = Record<string, unknown>;
const COLUMNS: GridColumn<Row>[] = [
  { id: "eps", label: "EPS", accessorKey: "eps", format: "num" },
  { id: "count", label: "Count", accessorKey: "count", format: "int" },
  { id: "close", label: "Close", accessorKey: "close", format: "price" },
  { id: "change", label: "Change", accessorKey: "change", format: "pct" },
  { id: "volume", label: "Volume", accessorKey: "volume", format: "vol" },
];

function renderRow(row: Row) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["profile-preferences", "tables"], { userId: null, preferences: {} });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <DataTable rows={[row]} columns={COLUMNS} viewId="format-table" persistColumns={false} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return within(screen.getAllByRole("row")[1]!).getAllByRole("cell").map((c) => c.textContent);
}

describe("DataTable's built-in formats (#1003 step 6)", () => {
  it("writes numbers with separators, prices in dollars, percents with a true minus and volume in short form", () => {
    expect(renderRow({ eps: -1234.56, count: 12500, close: 1234.5, change: -3.456, volume: 2_450_000 })).toEqual([
      "−1,234.6",
      "12,500",
      "$1,234.50",
      "−3.5%",
      "2.5M",
    ]);
  });

  it("writes a missing or unreadable value as the missing mark", () => {
    expect(renderRow({ eps: null, count: "x", close: undefined, change: "", volume: null })).toEqual(["—", "—", "—", "—", "—"]);
  });
});
