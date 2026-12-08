import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";

import { fetchBacktestSpecDetail } from "../../api/backtests";
import type { V3Document } from "../strategyV3/v3Document";
import { RunRuleNames, useRuleName } from "./ruleNames";

jest.mock("../../api/backtests", () => ({ fetchBacktestSpecDetail: jest.fn() }));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const example = JSON.parse(readFileSync(join(SPEC, "examples/v3/liquid-rs-leaders.json"), "utf-8")) as V3Document;
const detail = fetchBacktestSpecDetail as jest.Mock;

function Name({ id }: { id: string }) {
  return <span data-testid="name">{useRuleName()(id)}</span>;
}

function renderWith(runHash: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RunRuleNames irId="strat-1" runHash={runHash}>
        <Name id="a1" />
      </RunRuleNames>
    </QueryClientProvider>,
  );
}

describe("Rule names on the run's slot tabs (#536)", () => {
  beforeEach(() => detail.mockResolvedValue({ ir_id: "strat-1", ir_content_hash: "h1", spec: example }));

  it("names a rule by its label when the strategy's current version is the one the run ran", async () => {
    renderWith("h1");
    expect(await screen.findByText(example.alpha.rules[0]!.label)).toBeTruthy();
  });

  it("says “rule <id>” when the strategy has changed since the run", async () => {
    renderWith("h0");
    await waitFor(() => expect(detail).toHaveBeenCalledWith("strat-1"));
    await act(async () => undefined);
    expect(screen.getByTestId("name")).toHaveTextContent("rule a1");
  });
});
