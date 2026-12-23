/**
 * #1385 item 1: while Check reports a screen that looks back over past sessions, each part of
 * Universe whose own request was refused for that says so, with no control. Every other failure
 * keeps Try again. The page is real; only the network is mocked.
 */
import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { authenticatedFetch } from "../../api/authenticatedFetch";
import { setActiveTenantId } from "../../lib/tenantRequest";
import { V3StrategyPanel } from "./V3StrategyPanel";
import type { V3Document } from "./v3Document";

jest.mock("../../api/authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));
// lightweight-charts needs a canvas.
jest.mock("../workbench/StockChartEngine", () => ({ StockChartEngine: () => null }));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const authoring = JSON.parse(readFileSync(join(SPEC, "tests/fixtures/editing/authoring.json"), "utf-8")) as unknown;
const leaders = JSON.parse(readFileSync(join(SPEC, "examples/v3/liquid-rs-leaders.json"), "utf-8")) as V3Document;

const SENTENCES = {
  count: "The count can't run until the problem with looking back over past sessions is fixed.",
  membership: "This chart can't load until the problem with looking back over past sessions is fixed.",
  rows: "These rows can't load until the problem with looking back over past sessions is fixed.",
  charts: "These charts can't load until the problem with looking back over past sessions is fixed.",
};
type Place = keyof typeof SENTENCES;
const PLACES = Object.keys(SENTENCES) as Place[];

/** `refused`: the query doesn't compile. `invalid`: refused for another reason. `timeout`: a gateway's 504. */
type Answer = "refused" | "invalid" | "timeout" | "loaded";
type Check = "look-back" | "look-back and another" | "clean" | "failed" | Promise<unknown>;

const SESSION = "2026-12-10";
const json = (body: unknown, status = 200) =>
  ({ ok: status < 400, status, json: async () => body, text: async () => JSON.stringify(body), headers: new Headers() }) as Response;
const never = () => new Promise<Response>(() => undefined);

const REFUSAL = "A look-back screen reads the screener only.";
const diagnosticsFor = (answer: Answer) => [
  { code: answer === "refused" ? "not_compilable" : "unknown_field", path: "universe.query", message: REFUSAL },
];

const stat = (...values: number[]) => ({ mean: values, least: values, most: values });
const LOADED: Record<Place, unknown> = {
  count: { as_of: SESSION, rows_scanned: 5210, lines: [], matched: 412, limit: null, members: 412 },
  rows: { as_of: SESSION, requested_as_of: SESSION, fields: ["ticker"], rows: [{ ticker: "AAA" }], count: 1, sql_hash: "x", sectors: null },
  membership: null,
  charts: null,
};
LOADED.membership = LOADED.charts = {
  start: "2026-12-09",
  end: SESSION,
  bucket: "session",
  limit: null,
  summary: { sessions: 2, counted: 2, not_counted: 0, query: { members: { mean: 1.5, least: 1, most: 2 } } },
  series: {
    bucket: "session",
    start: ["2026-12-09", SESSION],
    end: ["2026-12-09", SESSION],
    sessions: [1, 1],
    counted: [1, 1],
    query: { scanned: stat(9, 9), matched: stat(1, 2), members: stat(1, 2), cut: stat(0, 0) },
    lines: [],
    sectors: [{ sector: "Technology", matched: stat(1, 2), members: stat(1, 2) }],
  },
};

const LOOK_BACK_IN_FILTER = "universe.query.where";

function serve(answers: Partial<Record<Place, Answer>>, check: Check, path: string) {
  const graphql = (field: string, place: Place) => {
    const answer = answers[place] ?? "refused";
    if (answer === "timeout") return json(null, 504);
    if (answer === "loaded") return json({ data: { [field]: LOADED[place] } });
    return json({ data: { [field]: { error: REFUSAL, code: "invalid_universe_query", diagnostics: diagnosticsFor(answer) } } });
  };
  const lookBack = {
    valid: false,
    diagnostics: [{ code: "unsupported_look_back", path, message: "Debt to equity can't be read here.", rule_id: null }],
  };
  jest.mocked(authenticatedFetch).mockImplementation(async (input, init) => {
    const url = String(input);
    if (url.includes("/validate")) {
      if (check === "failed") return json(null, 504);
      if (check === "clean") return json({ valid: true, diagnostics: [] });
      if (check === "look-back and another") {
        const another = { code: "unknown_field", path: "universe.query.where", message: "There is no such field.", rule_id: null };
        return json({ valid: false, diagnostics: [another, ...lookBack.diagnostics] });
      }
      if (check !== "look-back") await check;
      return json(lookBack);
    }
    if (url.includes("/universe/members")) {
      const answer = answers.rows ?? "refused";
      if (answer === "timeout") return json(null, 504);
      return answer === "loaded" ? json(LOADED.rows) : json({ detail: REFUSAL, diagnostics: diagnosticsFor(answer) }, 400);
    }
    if (url.includes("/authoring")) return json(authoring);
    if (url.includes("/as-of-range")) return json({ dates: [SESSION, "2026-12-09"] });
    if (url.includes("/backtests/runs?")) return json({ runs: [] });
    if (url.includes("/backtests/specs/strat-1")) {
      return json({ ir_id: "strat-1", title: leaders.name, schema_status: "v3", spec: leaders, ir_content_hash: "h1" });
    }
    if (url.includes("/graphql")) {
      const { query, variables } = JSON.parse(String(init?.body)) as { query: string; variables: { groupBy?: string | null } };
      if (query.includes("PreviewSigmaRailScreen")) return graphql("sigmarailScreenPreview", "count");
      if (query.includes("GetSigmaRailQueryConditionCounts")) {
        return graphql("sigmarailQueryConditionCounts", variables.groupBy ? "membership" : "charts");
      }
      if (query.includes("PreviewSigmaRailUniverseAfterRules")) {
        return json({ data: { sigmarailUniverseAfterRules: { refused: { code: "once_rule", reason: "Run a backtest.", problems: [] } } } });
      }
    }
    return never();
  });
}

function open(answers: Partial<Record<Place, Answer>>, check: Check = "look-back", path = LOOK_BACK_IN_FILTER) {
  serve(answers, check, path);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={["/?tab=universe"]}>
        <V3StrategyPanel routeStrategyIrId="strat-1" draftFrom={null} onNavigateStrategy={jest.fn()} onNewStrategy={jest.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** What a place says when its request failed: its sentence with no control, or its own way to try again. */
const PLACE_TEST_ID: Record<Place, string> = {
  count: "query-funnel-scanned",
  membership: "membership-error",
  rows: "v3-universe-rows-state",
  charts: "condition-charts-message",
};
const placeOf = (place: Place) => screen.getByTestId(PLACE_TEST_ID[place]);
const WAIT = { timeout: 3_000 };
jest.setTimeout(20_000);

const says = (place: Place) =>
  waitFor(() => {
    // Its sentence and nothing else; the count's line goes on to the charts' period.
    const text = placeOf(place).textContent!.replace(/^ · /, "").trim();
    // The charts share that line and may offer their own Try again there.
    if (place === "count") expect(text.startsWith(SENTENCES.count) && !text.includes("Couldn’t count.")).toBe(true);
    else {
      expect(text).toBe(SENTENCES[place]);
      expect(within(placeOf(place)).queryByRole("button")).toBeNull();
    }
  }, WAIT);

const offersRetry = (place: Place) =>
  waitFor(() => {
    const [first] = within(placeOf(place)).getAllByRole("button", { name: "Try again" });
    expect(first).toBeTruthy();
    if (place === "count") expect(placeOf("count").textContent!.startsWith("Couldn’t count. Try again")).toBe(true);
  }, WAIT);
const tableLine = () => screen.getByTestId("v3-universe-funnel-line").textContent;
const noSentence = (place: Place) => expect(document.body.textContent).not.toContain(SENTENCES[place]);
const settle = () => act(async () => new Promise((resolve) => setTimeout(resolve, 1_200)));

beforeEach(() => {
  window.localStorage.clear();
  setActiveTenantId("tenant-1");
  jest.mocked(authenticatedFetch).mockReset();
});
afterEach(() => setActiveTenantId(null));

test("a look-back problem that every request was refused for: each place says its sentence, with no control", async () => {
  open({});
  for (const place of PLACES) await says(place);
  // The result table's line reads the same count.
  expect(tableLine()).toBe(SENTENCES.count);
  // The period stays beside the charts' sentence, and can still be changed.
  expect(screen.getByTestId("condition-charts-period-button")).toBeTruthy();
});

test("a look-back problem beside another problem: each place still says its sentence", async () => {
  open({}, "look-back and another");
  for (const place of PLACES) await says(place);
  expect(tableLine()).toBe(SENTENCES.count);
});

describe("the problem without the refusal", () => {
  test("the result table's line: a count that timed out keeps its own words", async () => {
    open({ count: "timeout" });
    await offersRetry("count");
    await says("rows");
    expect(tableLine()).toBe("Couldn't count the funnel.");
  });

  test.each(PLACES)("%s: its own request timed out, so it keeps Try again", async (place) => {
    open({ [place]: "timeout" });
    await offersRetry(place);
    for (const other of PLACES) {
      if (other !== place) await says(other);
    }
    noSentence(place);
  });

  test("a query refused for another reason keeps Try again", async () => {
    open({ count: "invalid", membership: "invalid", rows: "invalid", charts: "invalid" });
    for (const place of ["count", "membership", "rows"] as const) await offersRetry(place);
    await settle();
    PLACES.forEach(noSentence);
  });

  test("what did load is never replaced", async () => {
    open({ count: "loaded", membership: "loaded", rows: "loaded", charts: "loaded" });
    await waitFor(() => expect(screen.getByTestId("query-funnel-scanned").textContent).toContain("5,210 scanned"), WAIT);
    await waitFor(() => expect(within(screen.getByTestId("v3-universe-rows")).getByText("AAA")).toBeTruthy(), WAIT);
    await settle();
    expect(screen.queryByTestId("membership-error")).toBeNull();
    expect(screen.queryByTestId("condition-charts-message")).toBeNull();
    PLACES.forEach(noSentence);
  });
});

describe("the refusal without the problem", () => {
  test("the result table's line: Check reports no look-back, so it keeps its own words", async () => {
    open({}, "clean");
    await offersRetry("count");
    await settle();
    expect(tableLine()).toBe("Couldn't count the funnel.");
  });

  test.each(PLACES)("%s: Check reports no look-back, so it shows what it did", async (place) => {
    // With the count loaded, the charts' line is on screen to be read.
    open(place === "charts" ? { count: "loaded" } : {}, "clean");
    if (place === "charts") {
      await waitFor(() => expect(screen.getByTestId("condition-charts-period-button")).toBeTruthy(), WAIT);
      await settle();
      expect(screen.queryByTestId("condition-charts-message")).toBeNull();
    } else {
      await offersRetry(place);
      await settle();
    }
    noSentence(place);
  });

  test("while Check runs nothing is claimed; its answer brings the sentences", async () => {
    let answer: (value?: unknown) => void = () => undefined;
    open({}, new Promise((resolve) => (answer = resolve)));
    for (const place of ["count", "membership", "rows"] as const) await offersRetry(place);
    await settle();
    PLACES.forEach(noSentence);
    await act(async () => answer());
    for (const place of PLACES) await says(place);
  });

  test("when Check failed, each keeps Try again", async () => {
    open({}, "failed");
    for (const place of ["count", "membership", "rows"] as const) await offersRetry(place);
    await settle();
    PLACES.forEach(noSentence);
  });

  test("an edit Check hasn't seen takes the sentences away until it answers", async () => {
    open({});
    for (const place of PLACES) await says(place);
    serve({}, new Promise(() => undefined), LOOK_BACK_IN_FILTER);
    fireEvent.change(screen.getByRole("textbox", { name: "Name of this strategy" }), { target: { value: "Renamed" } });
    for (const place of ["count", "membership", "rows"] as const) await offersRetry(place);
    PLACES.forEach(noSentence);
  });
});

test("a look-back in a returned column: the rows wait for it, and a count that timed out keeps Try again", async () => {
  const [column] = Object.keys(leaders.universe.query!.fields);
  open({ count: "timeout", membership: "loaded", charts: "loaded" }, "look-back", `universe.query.fields.${column}`);
  await says("rows");
  await offersRetry("count");
  await settle();
  for (const place of ["count", "membership", "charts"] as const) noSentence(place);
});
