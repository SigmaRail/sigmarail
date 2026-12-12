import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { fetchGlossary } from "../api/glossary";
import { MeasureRow } from "./MeasureRow";

jest.mock("../api/glossary", () => ({ fetchGlossary: jest.fn() }));

const MEASURES = [
  { key: "total_return", value: 0.155 },
  { key: "sharpe_ratio", value: 0.591 },
  { key: "max_drawdown", value: -0.157 },
] as const;

function renderRow(after?: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MeasureRow testIdPrefix="row" measures={[...MEASURES]} after={after} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  jest.mocked(fetchGlossary).mockResolvedValue([
    { id: "total_return", term: "Total return", definition: "…", records: [] },
    { id: "max_drawdown", term: "Max drawdown", definition: "…", records: [] },
  ]);
});

// #1003: a run row never cuts off its return, Sharpe or drawdown.
describe("MeasureRow (#1003)", () => {
  it("writes each measure as one unbreakable item, named as the glossary names it", async () => {
    renderRow();
    const items = await screen.findAllByTestId("row-measure");
    expect(items.map((item) => item.textContent)).toEqual(["Total return +15.5%", "Sharpe 0.59", "Max drawdown 15.7%"]);
    for (const item of items) {
      expect(item).toHaveClass("whitespace-nowrap");
      expect(item).not.toHaveClass("truncate");
    }
  });

  it("never truncates the line that holds the measures; it wraps instead", async () => {
    renderRow();
    const row = await screen.findByTestId("row-measures");
    expect(row).toHaveClass("flex-wrap");
    for (let el: HTMLElement | null = row; el; el = el.parentElement) expect(el).not.toHaveClass("truncate");
  });

  it("puts the trailing text after the measures on a line of its own, the only part that truncates", async () => {
    renderRow("ran 11 Dec 2026, 22:12 · Trade at the close");
    const after = await screen.findByTestId("row-after");
    expect(after).toHaveTextContent(/^ran 11 Dec 2026, 22:12 · Trade at the close$/);
    expect(after).toHaveClass("truncate");
    expect(after).toHaveClass("basis-full");
    const all = Array.from(screen.getByTestId("row-measures").children);
    expect(all.indexOf(after)).toBe(all.length - 1);
  });

  it("shows a measure the run didn't record as the missing mark, never 0, saying so on hover (designer on c2b3f1a7)", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MeasureRow testIdPrefix="row" measures={[{ key: "sharpe_ratio", value: null }]} />
      </QueryClientProvider>,
    );
    const item = await screen.findByTestId("row-measure");
    expect(item).toHaveTextContent(/^Sharpe —$/);
    expect(item).toHaveAttribute("title", "Not recorded for this run");
    // A screen reader hears a sentence, not "dash" (#1003, designer).
    expect(item).toHaveAttribute("aria-label", "Sharpe: not recorded for this run");
  });

  it("shows no name before the glossary has loaded", () => {
    jest.mocked(fetchGlossary).mockReturnValue(new Promise(() => undefined));
    renderRow();
    expect(screen.queryByText("Total return")).toBeNull();
    expect(screen.queryByText("+15.5%")).toBeNull();
  });
});
