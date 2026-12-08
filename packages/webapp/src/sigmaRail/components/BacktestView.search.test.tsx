import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { fetchBacktestReport, fetchBacktestRuns } from "../api/backtests";
import { BacktestView } from "./BacktestView";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../api/backtests", () => {
  const actual = jest.requireActual("../api/backtests");
  const mocked: Record<string, unknown> = {};
  for (const k of Object.keys(actual)) {
    mocked[k] = typeof actual[k] === "function" ? jest.fn(() => new Promise(() => undefined)) : actual[k];
  }
  return mocked;
});

const ALL = [
  { run_id: "4fdebd57-a919", ir_id: "ir-1", spec_title: "RS leaders", status: "done" },
  { run_id: "82f40e7a-0000", ir_id: "ir-2", spec_title: "Other", status: "done" },
];

let releases: Array<() => void> = [];
const releaseAll = () => {
  releases.forEach((r) => r());
  releases = [];
};

beforeEach(() => {
  releases = [];
  window.matchMedia = jest.fn().mockImplementation(() => ({
    matches: true,
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
  })) as unknown as typeof window.matchMedia;
  (fetchBacktestRuns as jest.Mock).mockReset().mockImplementation(async (opts: { search?: string }) => {
    const q = opts?.search ?? "";
    // A searched request answers only when the test releases it.
    if (q) await new Promise<void>((r) => releases.push(r));
    return q ? ALL.filter((r) => r.run_id.startsWith(q) || r.spec_title.includes(q)) : ALL;
  });
});

function renderList() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/en/backtests/82f40e7a-0000/overview"]}>
        <BacktestView activeTab={"runs" as never} onTabChange={jest.fn()} savedScreens={[]} savedScreenId={null} liveSpec={null} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const searchTerms = () =>
  (fetchBacktestRuns as jest.Mock).mock.calls.map(([opts]) => (opts as { search?: string }).search).filter(Boolean);

describe("Backtests list search (#576)", () => {
  it("finds a run by id prefix with one request once typing pauses, never blanking to 0 / 0", async () => {
    renderList();
    expect(await screen.findByText("2 / 2 runs")).toBeInTheDocument();
    const box = screen.getByLabelText("Search runs");
    for (const v of ["4", "4f", "4fd", "4fde", "4fdeb", "4fdebd", "4fdebd5", "4fdebd57"]) {
      fireEvent.change(box, { target: { value: v } });
    }
    // While the search waits, the last list stays, marked as updating.
    expect(screen.getByText(/Searching…/)).toBeInTheDocument();
    expect(screen.queryByText("0 / 0 runs")).toBeNull();
    // Once the request is sent and still loading, the last list still stays.
    await waitFor(() => expect(searchTerms()).toEqual(["4fdebd57"]));
    expect(screen.getByText(/Searching…/)).toBeInTheDocument();
    expect(screen.getByText(/2 \/ 2 runs/)).toBeInTheDocument();
    expect(screen.queryByText("0 / 0 runs")).toBeNull();
    act(releaseAll);
    expect(await screen.findByText("1 / 1 runs", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.queryByText(/Searching…/)).toBeNull();
    expect(searchTerms()).toEqual(["4fdebd57"]);
  });

  it("finds a run by strategy name", async () => {
    renderList();
    expect(await screen.findByText("2 / 2 runs")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search runs"), { target: { value: "RS leaders" } });
    await waitFor(() => expect(searchTerms()).toEqual(["RS leaders"]));
    act(releaseAll);
    expect(await screen.findByText("1 / 1 runs", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(searchTerms()).toEqual(["RS leaders"]);
  });

  it("asks for a run the list still shows when a search hides the open one (#596)", async () => {
    renderList();
    expect(await screen.findByText("2 / 2 runs")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search runs"), { target: { value: "RS leaders" } });
    await waitFor(() => expect(searchTerms()).toEqual(["RS leaders"]));
    act(releaseAll);
    const hidden = await screen.findByTestId("run-hidden", {}, { timeout: 3000 });
    // The hidden run's report isn't asked for again while it is hidden.
    const reportCalls = (fetchBacktestReport as jest.Mock).mock.calls.length;
    expect(hidden).toHaveTextContent("The open run isn't in the list: your search or filters hide it.");
    expect(screen.getByRole("button", { name: "Open RS leaders" })).toBeInTheDocument();
    expect(screen.queryByText(/Unable to load/)).toBeNull();
    expect((fetchBacktestReport as jest.Mock).mock.calls.length).toBe(reportCalls);

    fireEvent.click(screen.getByRole("button", { name: "Clear search and filters" }));
    expect(await screen.findByText("2 / 2 runs", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.queryByTestId("run-hidden")).toBeNull();
  });

  it("names the search box where it can be seen (#596)", () => {
    renderList();
    expect(screen.getByText("Search runs")).toBeInTheDocument();
    const box = screen.getByRole("textbox", { name: "Search runs" });
    expect(box).toHaveAttribute("placeholder", "Run ID or strategy name");
    // The visible words name the box itself.
    expect(box.closest("label")).toHaveTextContent("Search runs");
  });

  it("opens the run the list still shows from the hidden-run prompt (#596)", async () => {
    renderList();
    expect(await screen.findByText("2 / 2 runs")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search runs"), { target: { value: "RS leaders" } });
    await waitFor(() => expect(searchTerms()).toEqual(["RS leaders"]));
    act(releaseAll);
    fireEvent.click(await screen.findByRole("button", { name: "Open RS leaders" }, { timeout: 3000 }));
    await waitFor(() => expect(fetchBacktestReport).toHaveBeenCalledWith("4fdebd57-a919"));
    expect(screen.queryByTestId("run-hidden")).toBeNull();
  });
});
