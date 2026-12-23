import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ApiError, READ_REFUSAL_FALLBACK } from "../api/httpErrors";
import { formatElapsed, PanelState, panelStatus, UpdatingBadge, type PanelStatus } from "./PanelState";

/** One panel's four states, at three sizes (#1000; designer's wording on the issue). */

function show(status: PanelStatus, size: "panel" | "inline" | "row" = "panel") {
  return render(
    <MemoryRouter>
      <PanelState {...({ status, size } as Parameters<typeof PanelState>[0])} testId="state">
        <p>the panel's own content</p>
      </PanelState>
    </MemoryRouter>,
  );
}

describe("PanelState: loading", () => {
  afterEach(() => jest.useRealTimers());

  it("says what is loading on the first frame, with no time before 3 s", () => {
    jest.useFakeTimers();
    show({ kind: "loading", what: "backtests" });
    expect(screen.getByTestId("state")).toHaveTextContent(/^Loading backtests…$/);
    act(() => jest.advanceTimersByTime(2_000));
    expect(screen.getByTestId("state")).toHaveTextContent(/^Loading backtests…$/);
  });

  it("leaves out the seconds when asked, and still offers Try again from 30 s", () => {
    jest.useFakeTimers();
    show({ kind: "loading", what: "AAPL", elapsed: false, onRetry: jest.fn() });
    act(() => jest.advanceTimersByTime(29_000));
    expect(screen.getByTestId("state")).toHaveTextContent(/^Loading AAPL…$/);
    act(() => jest.advanceTimersByTime(1_000));
    expect(screen.getByTestId("state")).toHaveTextContent(/^Loading AAPL…\s*This is taking longer than usual\.\s*Try again$/);
  });

  it("adds the elapsed time and what it waits on from 3 s", () => {
    jest.useFakeTimers();
    show({ kind: "loading", what: "this backtest's report", waitingOn: "the server to read the run's trades" });
    act(() => jest.advanceTimersByTime(12_000));
    expect(screen.getByTestId("state")).toHaveTextContent(
      /^Loading this backtest's report…Waiting for the server to read the run's trades. 12 s$/,
    );
  });

  it("offers Try again from 30 s, saying it is taking longer than usual", () => {
    jest.useFakeTimers();
    const onRetry = jest.fn();
    show({ kind: "loading", what: "screens", onRetry });
    act(() => jest.advanceTimersByTime(29_000));
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    act(() => jest.advanceTimersByTime(1_000));
    expect(screen.getByTestId("state")).toHaveTextContent(/^Loading screens…30 s This is taking longer than usual\.Try again$/);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("writes minutes past a minute", () => {
    expect(formatElapsed(0)).toBe("0 s");
    expect(formatElapsed(12)).toBe("12 s");
    expect(formatElapsed(60)).toBe("1 min");
    expect(formatElapsed(65)).toBe("1 min 5 s");
    expect(formatElapsed(3_725)).toBe("62 min 5 s");
  });
});

describe("PanelState: failed", () => {
  it("names what couldn't load, why, and always has Try again", () => {
    const onRetry = jest.fn();
    show({ kind: "failed", what: "paper deployments", error: new ApiError("The server took too long to answer.", 504, null), onRetry });
    expect(screen.getByRole("alert")).toHaveTextContent(/^Couldn't load paper deployments\. The server took too long to answer\.Try again$/);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("filters text written for developers out of the reason", () => {
    show({ kind: "failed", what: "screens", error: new Error("<html><body>Bad Gateway</body></html>"), onRetry: () => {} });
    expect(screen.getByRole("alert")).toHaveTextContent(/^Couldn't load screens\. The server sent an answer Studio couldn't read\.Try again$/);
  });

  it("shows Trying again… and disables the button while a retry runs", () => {
    show({ kind: "failed", what: "screens", error: null, onRetry: () => {}, retrying: true }, "inline");
    expect(screen.getByRole("alert")).toHaveTextContent(/^Couldn't load screens\.Trying again…$/);
    expect(screen.getByRole("button", { name: "Trying again…" })).toBeDisabled();
  });
});

describe("PanelState: empty", () => {
  it("says the sentence and offers the next step as a button", () => {
    const onClick = jest.fn();
    show({ kind: "empty", text: "No backtests yet.", next: { label: "Run one from Strategies", onClick } });
    expect(screen.getByTestId("state")).toHaveTextContent(/^No backtests yet\.Run one from Strategies$/);
    fireEvent.click(screen.getByRole("button", { name: "Run one from Strategies" }));
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it("offers a next step with an address as a link", () => {
    show({ kind: "empty", text: "Nothing deployed yet.", next: { label: "Open Deploy", to: "/deploy" } });
    expect(screen.getByRole("link", { name: "Open Deploy" })).toHaveAttribute("href", "/deploy");
  });

  it("may leave out the next step on one line", () => {
    show({ kind: "empty", text: "No filter yet." }, "inline");
    expect(screen.getByTestId("state")).toHaveTextContent(/^No filter yet\.$/);
  });
});

describe("PanelState: refused", () => {
  it("shows the served sentence exactly, then the served next step", () => {
    show({
      kind: "refused",
      message: "This screen reads a field that isn't on localhost:9000 yet.",
      next: "Ask the data desk to load it.",
      code: "field_not_loaded",
    });
    expect(screen.getByTestId("state")).toHaveTextContent(
      /^This screen reads a field that isn't on localhost:9000 yet\.Ask the data desk to load it\.$/,
    );
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByTestId("state")).toHaveAttribute("data-state", "refused");
  });

  it("says the one fallback when the refusal came with no sentence", () => {
    show({ kind: "refused", message: "  ", code: "x" }, "row");
    expect(screen.getByTestId("state")).toHaveTextContent(new RegExp(`^${READ_REFUSAL_FALLBACK.replace(".", "\\.")}$`));
  });
});

describe("PanelState: ready", () => {
  it("draws the panel's own content and nothing else", () => {
    show({ kind: "ready" });
    expect(screen.getByText("the panel's own content")).toBeInTheDocument();
    expect(screen.queryByTestId("state")).toBeNull();
  });

  it("draws no content in any other state", () => {
    show({ kind: "loading", what: "screens" });
    expect(screen.queryByText("the panel's own content")).toBeNull();
  });

  it("marks each state and size for layout and tests", () => {
    show({ kind: "empty", text: "No rows.", next: { label: "Add one", onClick: () => {} } }, "row");
    expect(screen.getByTestId("state")).toHaveAttribute("data-state", "empty");
    expect(screen.getByTestId("state")).toHaveAttribute("data-size", "row");
  });
});

describe("UpdatingBadge", () => {
  it("reads Updating… while a refetch runs, and nothing otherwise", () => {
    const { rerender } = render(<UpdatingBadge active />);
    expect(screen.getByRole("status")).toHaveTextContent(/^Updating…$/);
    rerender(<UpdatingBadge active={false} />);
    expect(screen.queryByRole("status")).toBeNull();
  });
});

describe("panelStatus: a query's state as a panel state", () => {
  const refetch = jest.fn();
  const base = { isPending: false, isFetching: false, error: null as unknown, data: undefined as string[] | undefined, refetch };
  beforeEach(() => refetch.mockClear());

  it("maps a first load to loading, with Try again wired to refetch", () => {
    const s = panelStatus({ ...base, isPending: true, isFetching: true }, { what: "screens", waitingOn: "the screen catalog" });
    expect(s).toEqual({ kind: "loading", what: "screens", waitingOn: "the screen catalog", onRetry: expect.any(Function) });
    if (s.kind === "loading") s.onRetry?.();
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("maps a gateway timeout, a 500 and an uncoded 4xx to failed", () => {
    for (const error of [
      new ApiError("The server took too long to answer.", 504, null),
      new ApiError("The server ran into a problem.", 500, { code: "internal" }),
      new ApiError("Your session has ended. Sign in again.", 401, { detail: "Your session has ended. Sign in again." }),
      new Error("Failed to fetch"),
    ]) {
      expect(panelStatus({ ...base, error }, { what: "screens" })).toEqual({
        kind: "failed", what: "screens", error, onRetry: expect.any(Function), retrying: false,
      });
    }
  });

  it("maps a coded 4xx to refused, with the served sentence and next step", () => {
    const error = new ApiError("x", 422, { code: "query_time_limit", message: "This screen took longer than 30 s to run.", next: "Narrow it with a filter." });
    expect(panelStatus({ ...base, error }, { what: "this screen's results" })).toEqual({
      kind: "refused", message: "This screen took longer than 30 s to run.", next: "Narrow it with a filter.", code: "query_time_limit",
    });
  });

  it("maps a refusal that arrives as data to refused", () => {
    const s = panelStatus(
      { ...base, data: ["refused"] },
      { what: "x", refused: (d) => (d[0] === "refused" ? { message: "Not usable in a strategy.", code: "unsupported_field" } : null) },
    );
    expect(s).toEqual({ kind: "refused", message: "Not usable in a strategy.", code: "unsupported_field" });
  });

  it("maps an empty answer to its empty sentence, and anything else to ready", () => {
    const empty = (d: string[]) => (d.length === 0 ? { text: "No screens yet.", next: { label: "New screen", onClick: () => {} } } : null);
    expect(panelStatus({ ...base, data: [] }, { what: "screens", empty })).toEqual({
      kind: "empty", text: "No screens yet.", next: { label: "New screen", onClick: expect.any(Function) },
    });
    expect(panelStatus({ ...base, data: ["a"] }, { what: "screens", empty })).toEqual({ kind: "ready" });
  });

  it("stays ready when a refetch fails with data on screen", () => {
    expect(panelStatus({ ...base, data: ["a"], error: new Error("Failed to fetch") }, { what: "screens" })).toEqual({ kind: "ready" });
  });

  it("says retrying while a failed query fetches again", () => {
    const error = new Error("Failed to fetch");
    expect(panelStatus({ ...base, error, isFetching: true }, { what: "screens" })).toMatchObject({ kind: "failed", retrying: true });
  });
});

describe("a failure that wasn't a load (#1000 step 8)", () => {
  it("names its own verb: Couldn't check …", () => {
    render(
      <PanelState
        size="inline"
        status={{ kind: "failed", verb: "check", what: "the strategy", error: new Error("The server ran into a problem."), onRetry: jest.fn() }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(/^Couldn't check the strategy\./);
  });
});

