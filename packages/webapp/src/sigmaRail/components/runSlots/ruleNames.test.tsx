import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";

import { fetchBacktestSpecDetail } from "../../api/backtests";
import type { V3Document } from "../strategyV3/v3Document";
import { RunRuleNames, useRuleName, useRuleNameFrom, useRuleNamesStatus, type RuleSlot } from "./ruleNames";

jest.mock("../../api/backtests", () => ({ fetchBacktestSpecDetail: jest.fn() }));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const example = JSON.parse(readFileSync(join(SPEC, "examples/v3/liquid-rs-leaders.json"), "utf-8")) as V3Document;
const detail = fetchBacktestSpecDetail as jest.Mock;

function Name({ id, slot = "alpha" }: { id: string; slot?: RuleSlot }) {
  return <span data-testid={`name-${slot}`}>{useRuleName(slot)(id)}</span>;
}

function StopName({ id }: { id: string }) {
  return <span data-testid={`stop-${id}`}>{useRuleNameFrom(["risk", "execution"])(id)}</span>;
}

function Status() {
  return <span data-testid="names-status">{String(useRuleNamesStatus())}</span>;
}

function renderWith(runHash: string, extra: React.ReactNode = null) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RunRuleNames irId="strat-1" runHash={runHash}>
        <Name id="a1" />
        {extra}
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
    expect(screen.getByTestId("name-alpha")).toHaveTextContent("rule a1");
  });

  it("looks a rule up in its own slot: Universe and Alpha may both have a1", async () => {
    const universeRule = { ...example.alpha.rules[0]!, label: "Liquid names only", then: [{ type: "include" }] };
    detail.mockResolvedValue({
      ir_id: "strat-1",
      ir_content_hash: "h1",
      spec: { ...example, universe: { ...example.universe, rules: [universeRule] } },
    });
    renderWith("h1", <Name id="a1" slot="universe" />);
    expect(await screen.findByText("Liquid names only")).toBeTruthy();
    expect(screen.getByTestId("name-alpha")).toHaveTextContent(example.alpha.rules[0]!.label);
    expect(screen.getByTestId("name-universe")).toHaveTextContent("Liquid names only");
  });

  it("names a stop's rule from Risk or Execution only when one slot has that id", async () => {
    const rule = (id: string, label: string) => ({ ...example.alpha.rules[0]!, id, label });
    detail.mockResolvedValue({
      ir_id: "strat-1",
      ir_content_hash: "h1",
      spec: {
        ...example,
        risk: { ...example.risk, rules: [rule("r1", "Trailing stop"), rule("e1", "Risk e1")] },
        execution: { ...example.execution, rules: [rule("e1", "Buy at open with stop"), rule("e2", "Limit entry")] },
      },
    });
    renderWith("h1", (
      <>
        <StopName id="r1" />
        <StopName id="e2" />
        <StopName id="e1" />
      </>
    ));
    expect(await screen.findByText("Trailing stop")).toBeTruthy();
    expect(screen.getByTestId("stop-e2")).toHaveTextContent("Limit entry");
    expect(screen.getByTestId("stop-e1")).toHaveTextContent("rule e1");
  });

  it("says whether rules can be named: by labels, changed since the run, or unreadable (#1212)", async () => {
    renderWith("h1", <Status />);
    await waitFor(() => expect(screen.getByTestId("names-status")).toHaveTextContent("labels"));
  });

  it("reports a changed strategy when the readable version isn't the run's (#1212)", async () => {
    renderWith("h0", <Status />);
    await waitFor(() => expect(screen.getByTestId("names-status")).toHaveTextContent("changed"));
  });

  it("reports unreadable when the run recorded no version or it couldn't be read (#1212)", async () => {
    renderWith("", <Status />);
    expect(screen.getByTestId("names-status")).toHaveTextContent("unreadable");
  });

  it("reports unreadable when reading the version fails (#1212)", async () => {
    detail.mockRejectedValue(new Error("down"));
    renderWith("h1", <Status />);
    await waitFor(() => expect(screen.getByTestId("names-status")).toHaveTextContent("unreadable"));
  });
});
