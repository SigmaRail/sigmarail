import { skipReasonWords } from "./skipReasonWords";

describe("a backtest session's skip reason in plain words (#871, #1003)", () => {
  it("explains a session with no captured universe, with its date as the page writes dates", () => {
    expect(skipReasonWords("no captured universe for 2026-12-04", "backtest")).toBe(
      "the run had no universe rows for 4 Dec 2026, so there was nothing to choose from. This usually means that day's data wasn't loaded when the run was set up; a run ending a day earlier avoids it",
    );
  });
  it("says which day's prices weren't loaded, without the engine's words", () => {
    expect(skipReasonWords("no completed 2026-08-31 bar for any symbol: data not loaded", "backtest")).toBe("no prices loaded for 31 Aug 2026");
  });
  it("keeps any other reason, writing its dates as the page does, and says when none was recorded", () => {
    expect(skipReasonWords(" market closed ", "backtest")).toBe("market closed");
    expect(skipReasonWords("held over from 2026-08-31", "backtest")).toBe("held over from 31 Aug 2026");
    expect(skipReasonWords("", "backtest")).toBe("reason not recorded");
  });
});

describe("a paper session's skip reason in plain words (#883)", () => {
  it("names the day's file problem, never its path", () => {
    expect(skipReasonWords("no completed 2026-12-10 bar for any symbol: data not loaded", "paper")).toBe("that day's market data hadn't loaded");
    expect(skipReasonWords("/data/capture/2026-12-10.csv has 2 lines for 2026-12-10", "paper")).toBe("that day's data file was listed twice");
    expect(skipReasonWords("capture file /data/2026-12-10.csv missing", "paper")).toBe("that day's members file was missing");
    expect(skipReasonWords("sha256 mismatch for /data/2026-12-10.csv", "paper")).toBe("that day's members file didn't match its checksum");
    expect(skipReasonWords("unreadable /data/2026-12-10.csv", "paper")).toBe("that day's members file couldn't be used");
    expect(skipReasonWords("that morning's list of stock splits couldn't be read", "paper")).toBe("that morning's list of stock splits couldn't be read");
    expect(skipReasonWords(null, "paper")).toBe("no reason was recorded");
  });
  it("says a decision started too late, and never blames the members file (#1579)", () => {
    expect(skipReasonWords("the decision started at 09:40 ET, and it must start before 09:25 ET to trade at the open", "paper")).toBe(
      "the decision didn't start before 09:25 ET, the limit for trading at the open",
    );
  });
  it("says the engine stopped while the strategy was deciding (#1580)", () => {
    expect(skipReasonWords("the engine stopped while the strategy was deciding, and an unfinished decision isn't made again", "paper")).toBe(
      "the engine stopped while the strategy was deciding",
    );
  });
  it("says a decision was missed, or came before the deployment's first start (#1580)", () => {
    expect(skipReasonWords("the engine wasn't running at 09:00 ET, when the decision is made, or couldn't begin the decision, and a missed decision isn't made later", "paper")).toBe(
      "the engine wasn't running at 09:00 ET, when the decision is made, or couldn't begin the decision",
    );
    expect(skipReasonWords("The deployment started after 09:00 ET, when the decision is made", "paper")).toBe(
      "the strategy was deployed after 09:00 ET, when the day's decision is made",
    );
  });
});
