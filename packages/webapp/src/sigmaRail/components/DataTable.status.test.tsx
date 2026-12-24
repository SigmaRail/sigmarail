import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ApiError } from "../api/httpErrors";
import { DataTable, type GridColumn } from "./DataTable";
import type { PanelStatus } from "./PanelState";

/** The shared table draws its own first-load states as a full-width row (#1000). */

type Row = { symbol: string };
const COLUMNS: GridColumn<Row>[] = [{ id: "symbol", label: "Symbol", accessorKey: "symbol" }];

function table(rows: Row[], status?: PanelStatus, loading = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  // The profile's saved table preferences, so the table asks the server for nothing.
  client.setQueryData(["profile-preferences", "tables"], { userId: null, preferences: {} });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <DataTable rows={rows} columns={COLUMNS} viewId="test-table" persistColumns={false} status={status} loading={loading} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("DataTable status (#1000)", () => {
  it("draws a failed load as a failure with Try again, never as the empty label", () => {
    const onRetry = jest.fn();
    table([], { kind: "failed", what: "backtests", error: new ApiError("The server took too long to answer.", 504, null), onRetry });
    expect(screen.getByRole("alert")).toHaveTextContent(/^Couldn't load backtests\. The server took too long to answer\.Try again$/);
    expect(screen.queryByText("No rows to display")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("says what a first load is loading, in the row", () => {
    table([], { kind: "loading", what: "backtests" });
    expect(screen.getByTestId("data-table-state")).toHaveTextContent(/^Loading backtests…$/);
    expect(screen.queryByText("No rows to display")).toBeNull();
  });

  it("draws its state under the table, centred on the visible width, not across a wide table", () => {
    table([], { kind: "empty", text: "No stocks matched this screen." });
    expect(screen.getByTestId("data-table-state").closest("table")).toBeNull();
    expect(screen.getByRole("columnheader", { name: /Symbol/ })).toBeInTheDocument();
  });

  it("says the empty sentence and its next step", () => {
    table([], { kind: "empty", text: "No backtests match these filters.", next: { label: "Clear filters", onClick: () => {} } });
    expect(screen.getByTestId("data-table-state")).toHaveTextContent(/^No backtests match these filters\.Clear filters$/);
  });

  it("draws the rows when ready", () => {
    table([{ symbol: "NVDA" }], { kind: "ready" });
    expect(screen.getByText("NVDA")).toBeInTheDocument();
    expect(screen.queryByTestId("data-table-state")).toBeNull();
  });

  it("says Updating… over rows already on screen while they refetch", () => {
    table([{ symbol: "NVDA" }], { kind: "ready" }, true);
    expect(screen.getByRole("status")).toHaveTextContent(/^Updating…$/);
    expect(screen.getByText("NVDA")).toBeInTheDocument();
  });
});
