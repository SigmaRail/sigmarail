import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DescribedText, definitionsRead, V3ExprViewProvider, fallbackDescription, nodeWordsOf, paramValueWords } from "./V3ExprView";

describe("rules read as sentences (#671)", () => {
  it("shows each parameter's value beside its name, which stays as written", () => {
    render(
      <V3ExprViewProvider descriptions={{}} params={{ top_n: { type: "number", value: 5 }, exit_rs: { type: "number", value: 70 } }}>
        <p data-testid="s">
          <DescribedText text="when Relative strength rating (percentile 0-100) is below parameter exit_rs: target a weight of 0.95 / parameter top_n" />
        </p>
      </V3ExprViewProvider>,
    );
    expect(screen.getByTestId("s")).toHaveTextContent(
      "when Relative strength rating (percentile 0-100) is below parameter exit_rs (70): target a weight of 0.95 / parameter top_n (5)",
    );
    expect(screen.getAllByTestId("param-inline").map((e) => e.getAttribute("title"))).toEqual(["parameter exit_rs = 70", "parameter top_n = 5"]);
  });

  it("quotes a parameter's value by the number rule: digits grouped, decimals as written (#1003)", () => {
    expect(paramValueWords(20000000)).toBe("20,000,000");
    expect(paramValueWords(0.1)).toBe("0.1");
    expect(paramValueWords(1e-7)).toBe("0.0000001");
    expect(paramValueWords(2.5e-8)).toBe("0.000000025");
    expect(paramValueWords(-2.5)).toBe("−2.5");
    expect(paramValueWords(true)).toBe("true");
    render(<p data-testid="s"><DescribedText text="when parameter min_dollar_vol is met" params={{ min_dollar_vol: { type: "number", value: 20000000 } }} /></p>);
    expect(screen.getByTestId("s")).toHaveTextContent("when parameter min_dollar_vol (20,000,000) is met");
  });

  it("leaves a parameter the strategy doesn't have, and text with none, as it is", () => {
    render(<p data-testid="s"><DescribedText text="when parameter missing is true" params={{}} /></p>);
    expect(screen.getByTestId("s")).toHaveTextContent("when parameter missing is true");
    expect(screen.queryByTestId("param-inline")).toBeNull();
  });

  it("labels a definition the sentence reads, and shows its formula when asked", async () => {
    const defs = { stop_distance: "position entry price * parameter stop_pct / 100" };
    render(
      <p data-testid="s">
        <DescribedText text="when Close is below position entry price - stop_distance: sell everything" defs={defs} params={{ stop_pct: { type: "number", value: 8 } }} />
      </p>,
    );
    expect(screen.getByTestId("s")).toHaveTextContent("when Close is below position entry price - definition stop_distance: sell everything");
    const label = screen.getByRole("button", { name: "definition stop_distance" });
    expect(label).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(label);
    expect(label).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("s")).toHaveTextContent(
      "when Close is below position entry price - definition stop_distance (position entry price * parameter stop_pct (8) / 100): sell everything",
    );
    await userEvent.click(label);
    expect(screen.getByTestId("s")).toHaveTextContent("when Close is below position entry price - definition stop_distance: sell everything");
  });

  it("a definition's link has a press area 44 px high and wide round it, under every link's words (#1402)", () => {
    const defs = { stop_distance: "Close / 2" };
    render(<p><DescribedText text="sell below stop_distance" defs={defs} /></p>);
    const link = screen.getByRole("button", { name: "definition stop_distance" });
    // Out of the flow and centred on the link: it takes no room, so the line keeps its height and breaks.
    expect(link).toHaveClass("relative", "after:absolute", "after:left-1/2", "after:top-1/2", "after:-translate-x-1/2", "after:-translate-y-1/2");
    expect(link).toHaveClass("after:h-11", "after:w-full", "after:min-w-11", "after:content-['']");
    expect(link.className).not.toMatch(/(^|\s)(p|px|py|pt|pb|pl|pr|m|mx|my|mt|mb|leading|h|min-h|min-w)-/);
    // A neighbour's area can lie over this line; the words are above it, so they open their own link.
    const words = screen.getByText("definition stop_distance");
    expect(words.parentElement).toBe(link);
    expect(words).toHaveClass("relative", "z-[1]");
  });

  it("a parameter lies above the press area of a definition on the line before it (#1402)", () => {
    const params = { stop_pct: { type: "number", value: 8 } } as unknown as Parameters<typeof DescribedText>[0]["params"];
    render(<p><DescribedText text="parameter stop_pct" params={params} /></p>);
    expect(screen.getByTestId("param-inline")).toHaveClass("relative", "z-[1]");
  });

  it("labels only whole names, and a definition with no formula served has nothing to open", () => {
    render(<p data-testid="s"><DescribedText text="stop is above my_stop_distance and stop" defs={{ stop: "" }} /></p>);
    expect(screen.getByTestId("s")).toHaveTextContent("definition stop is above my_stop_distance and definition stop");
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("finds the definitions an expression reads, each once, with the formula served for it", () => {
    const ref = (ns: string, field: string) => ({ type: "ref", ns, field });
    const rule = {
      when: { type: "lt", left: ref("row", "close"), right: { type: "sub", left: ref("pos", "entry_price"), right: ref("def", "stop_distance") } },
      then: [{ type: "stop", price: ref("def", "stop_distance") }, { type: "exit", fraction: ref("def", "third") }],
    };
    expect(definitionsRead(rule, { "defs.stop_distance": "position entry price * 0.08", "portfolio.rules[id=p1].when": "x" })).toEqual({
      stop_distance: "position entry price * 0.08",
      third: "",
    });
    expect(definitionsRead({ type: "lit", value: 1 }, {})).toEqual({});
  });

  it("before the description arrives, a number reads as the description will: a whole number grouped (#1142)", () => {
    const adv = (value: number) => ({
      type: "gte",
      left: { type: "ref", ns: "row", field: "adv20_dollar" },
      right: { type: "lit", value },
    }) as never;
    const titles = { "row.adv20_dollar": "Average daily dollar volume, 20 sessions (USD)" };
    const words = { gte: "is at least" };
    // The Spec's own forms (lang/nodes.py _fmt_number): 10,000,000; a decimal as written.
    expect(fallbackDescription(adv(10000000), titles, words)).toBe("Average daily dollar volume, 20 sessions (USD) is at least 10,000,000");
    expect(fallbackDescription(adv(12345.5), titles, words)).toBe("Average daily dollar volume, 20 sessions (USD) is at least 12345.5");
    expect(fallbackDescription(adv(0.95), titles, words)).toBe("Average daily dollar volume, 20 sessions (USD) is at least 0.95");
  });

  it("before the description arrives, a field reads by its served title, not its key", () => {
    const titles = { "row.closeunadj": "Close, unadjusted as traded (price)" };
    expect(fallbackDescription({ type: "ref", ns: "row", field: "closeunadj" }, titles)).toBe("Close, unadjusted as traded (price)");
    expect(fallbackDescription({ type: "ref", ns: "row", field: "volume" }, titles)).toBe("volume");
    expect(fallbackDescription({ type: "ref", ns: "param", field: "risk_pct" }, titles)).toBe("parameter risk_pct");
  });

  it("before the description arrives, a node reads by its served word and never by its type (#1004)", () => {
    const titles = { "row.rs_rating": "Relative strength rating" };
    const words = nodeWordsOf([{ type: "gte", label: "is at least" }, { type: "lag" }, { type: "not", title: "Not" }, { type: "eq", label: "equals", title: "Equals" }]);
    // The Spec's word reads mid-sentence; a title is a name and comes only where there is no word (#730).
    expect(words).toEqual({ gte: "is at least", not: "Not", eq: "equals" });
    const gte = { type: "gte", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 80 } } as never;
    expect(fallbackDescription(gte, titles, words)).toBe("Relative strength rating is at least 80");
    expect(fallbackDescription({ type: "not", item: gte } as never, titles, words)).toBe("Not …");
    expect(fallbackDescription({ type: "lag", of: gte, sessions: { type: "lit", value: 1 } } as never, titles, words)).toBe("…");
    expect(fallbackDescription({ type: "all", items: [gte] } as never, titles, words)).toBe("…");
  });
});
