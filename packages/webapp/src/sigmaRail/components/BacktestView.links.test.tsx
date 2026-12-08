import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";

import { fetchBacktestRuns } from "../api/backtests";
import { isPlainClick } from "../lib/plainClick";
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

const RUNS = [
  { run_id: "run-aaa-111", ir_id: "ir-1", spec_title: "RS leaders", status: "done" },
  { run_id: "run-bbb-222", ir_id: "ir-2", spec_title: "Other", status: "done" },
];

function Where() {
  return <output data-testid="where">{useLocation().pathname}</output>;
}

beforeEach(() => {
  window.matchMedia = jest.fn().mockImplementation(() => ({
    matches: true,
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
  })) as unknown as typeof window.matchMedia;
  (fetchBacktestRuns as jest.Mock).mockReset().mockResolvedValue(RUNS);
});

function renderList() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/en/backtests/run-bbb-222/overview"]}>
        <BacktestView activeTab={"runs" as never} onTabChange={jest.fn()} savedScreens={[]} savedScreenId={null} liveSpec={null} />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const rowFor = async (name: string) =>
  (await screen.findAllByTestId("run-list-item")).find((row) => within(row).queryByText(name))!;

describe("Backtests list rows are links to their run (#610)", () => {
  it("gives each row a real link to the run's address", async () => {
    renderList();
    const link = within(await rowFor("RS leaders")).getByTestId("run-list-link");
    expect(link.tagName).toBe("A");
    expect(link).toHaveAttribute("href", "/en/backtests/run-aaa-111/overview");
    const open = within(await rowFor("Other")).getByTestId("run-list-link");
    expect(open).toHaveAttribute("aria-current", "page");
    expect(link).not.toHaveAttribute("aria-current");
  });

  it("opens the run in this tab on a plain click", async () => {
    renderList();
    const link = within(await rowFor("RS leaders")).getByTestId("run-list-link");
    const plain = fireEvent.click(link);
    expect(plain).toBe(false); // default prevented: no full page load
    expect(screen.getByTestId("where")).toHaveTextContent("/en/backtests/run-aaa-111/overview");
  });

  it("leaves a command, control or shift click to the browser and does not move this tab", async () => {
    renderList();
    const link = within(await rowFor("RS leaders")).getByTestId("run-list-link");
    for (const mod of [{ metaKey: true }, { ctrlKey: true }, { shiftKey: true }]) {
      const notPrevented = fireEvent.click(link, mod);
      expect(notPrevented).toBe(true);
      expect(screen.getByTestId("where")).toHaveTextContent("/en/backtests/run-bbb-222/overview");
    }
  });
});

it("keeps the comparison checkbox from opening the run", async () => {
  renderList();
  const row = await rowFor("RS leaders");
  fireEvent.click(within(row).getByRole("checkbox", { name: "Select for comparison" }));
  expect(screen.getByTestId("where")).toHaveTextContent("/en/backtests/run-bbb-222/overview");
});

describe("isPlainClick", () => {
  const base = { button: 0, metaKey: false, ctrlKey: false, shiftKey: false, altKey: false };
  it("is true only for an unmodified primary click", () => {
    expect(isPlainClick(base)).toBe(true);
    expect(isPlainClick({ ...base, button: 1 })).toBe(false);
    expect(isPlainClick({ ...base, metaKey: true })).toBe(false);
    expect(isPlainClick({ ...base, ctrlKey: true })).toBe(false);
    expect(isPlainClick({ ...base, shiftKey: true })).toBe(false);
    expect(isPlainClick({ ...base, altKey: true })).toBe(false);
  });
});
