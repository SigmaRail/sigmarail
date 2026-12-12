import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { fetchGlossary } from "../api/glossary";
import { useMeasureTerms } from "./measures";

jest.mock("../api/glossary", () => ({ fetchGlossary: jest.fn() }));

function Probe() {
  const terms = useMeasureTerms();
  return <span data-testid="terms">{terms == null ? "not yet" : JSON.stringify(terms)}</span>;
}

function renderProbe() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <Probe />
    </QueryClientProvider>,
  );
}

// #1003: a label never arrives after its number, so no label is given before the glossary loads.
describe("useMeasureTerms (#1003)", () => {
  it("gives nothing while the glossary loads, then the served terms by id", async () => {
    let answer: (entries: unknown) => void = () => undefined;
    jest.mocked(fetchGlossary).mockReturnValue(new Promise((resolve) => (answer = resolve)) as never);
    renderProbe();
    expect(screen.getByTestId("terms")).toHaveTextContent("not yet");
    answer([{ id: "max_drawdown", term: "Worst drawdown", definition: "…", records: [] }]);
    await waitFor(() => expect(screen.getByTestId("terms")).toHaveTextContent('{"max_drawdown":"Worst drawdown"}'));
  });

  it("gives no terms when the glossary can't load, so labels fall back to words", async () => {
    jest.mocked(fetchGlossary).mockRejectedValue(new Error("The server ran into a problem."));
    renderProbe();
    await waitFor(() => expect(screen.getByTestId("terms")).toHaveTextContent("{}"));
  });
});
