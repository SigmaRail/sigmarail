/**
 * #1385 item 1: while Check reports a screen that looks back over past sessions, each part of
 * Universe whose own request was refused for that says so, with no control. Every other failure
 * keeps Try again. While Check hasn't answered for a refused query the place is loading, and an
 * empty sort key stops each request before it is sent (#1402 decisions 1 and 5, #1409).
 * The page is real; only the network is mocked.
 */
import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { authenticatedFetch } from "../../api/authenticatedFetch";
import { setActiveTenantId } from "../../lib/tenantRequest";
import { PROBLEM_LOOK } from "../ruleFieldPicker/FieldNotice";
import { InlineScreenerPanel, MEMBERSHIP_STORAGE_KEY } from "../workbench/InlineScreenerPanel";
import { V3StrategyPanel } from "./V3StrategyPanel";
import type { V3Document, V3Query } from "./v3Document";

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
type Check = "look-back" | "look-back and another" | "another" | "clean" | "failed" | "empty sort key" | Promise<unknown>;

const SESSION = "2026-12-10";
const json = (body: unknown, status = 200) =>
  ({ ok: status < 400, status, json: async () => body, text: async () => JSON.stringify(body), headers: new Headers() }) as Response;
/** What the server has answered, so a test can say "nothing appears" once every answer is in, with no wait. */
type Asked = Place | "check" | "after-rules preview";
const answered = new Set<Asked>();
const answer = (who: Asked, response: Response) => {
  answered.add(who);
  return response;
};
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

/** Rows with what is drawn around them: two sectors, more rows than one page, and members after the rules. */
const OTHER_SESSION = "2026-12-09";
const OTHER_SESSION_COUNT = { as_of: OTHER_SESSION, rows_scanned: 5190, lines: [], matched: 398, limit: null, members: 398 };
const MANY = Array.from({ length: 30 }, (_, i) => (i ? `T${String(i).padStart(2, "0")}` : "AAA"));
const metric = (median: number) => ({ count: 2, mean: median, q1: median - 1, median, q3: median + 1 });
const manyRows = (asOf: string) => ({
  as_of: asOf,
  requested_as_of: asOf,
  fields: ["ticker"],
  rows: MANY.map((ticker) => ({ ticker })),
  count: 30,
  sql_hash: "x",
  sectors: {
    as_of: asOf,
    count: 30,
    universe: { count: 30, rs_rating: metric(97), atr_14_pct: metric(4) },
    sectors: [
      { sector: "Technology", count: 20, tickers: MANY.slice(0, 20), rs_rating: metric(98), atr_14_pct: metric(5) },
      { sector: "Energy", count: 10, tickers: MANY.slice(20), rs_rating: metric(95), atr_14_pct: null },
    ],
  },
});
const MANY_AFTER_RULES = {
  start_date: "2026-12-09",
  end_date: SESSION,
  sessions: 2,
  bucket: "session",
  series_label: "Members after the rules",
  points: [],
  members: {
    as_of: SESSION,
    count: 12,
    fields: ["ticker"],
    rows: MANY.map((ticker, i) => ({ ticker, included: i < 12, matched: [], statuses: [] })),
  },
  note: "",
  regime_note: null,
};
/** Set by a test that needs them; the others keep the one row and no preview. */
let many = false;

const LOOK_BACK_IN_FILTER = "universe.query.where";
const EMPTY_KEY = "This sort key is empty. Choose a field or a formula, or remove it.";
const EMPTY_KEY_SENTENCES: Record<Exclude<Place, "count">, string> = {
  membership: "This chart can't load until the empty sort key is filled in or removed.",
  rows: "These rows can't load until the empty sort key is filled in or removed.",
  charts: "These charts can't load until the empty sort key is filled in or removed.",
};

function serve(answers: Partial<Record<Place, Answer>>, check: Check, path: string) {
  const graphql = (field: string, place: Place) => {
    const answer = answers[place] ?? "refused";
    if (answer === "timeout") return json(null, 504);
    if (answer === "loaded") return json({ data: { [field]: LOADED[place] } });
    return json({ data: { [field]: { error: REFUSAL, code: "invalid_universe_query", diagnostics: diagnosticsFor(answer) } } });
  };
  const graphqlAnswer = (field: string, place: Place) => answer(place, graphql(field, place));
  const lookBack = {
    valid: false,
    diagnostics: [{ code: "unsupported_look_back", path, message: "Debt to equity can't be read here.", rule_id: null }],
  };
  jest.mocked(authenticatedFetch).mockImplementation(async (input, init) => {
    const url = String(input);
    if (url.includes("/validate")) {
      if (check === "empty sort key") {
        const { document } = JSON.parse(String(init?.body)) as { document: V3Document };
        // As the Spec answers: one message at each key with no expression, or a field reference with no field.
        const diagnostics = document.universe.query!.order_by.flatMap((key, at) =>
          key.expr == null || (key.expr.type === "ref" && (key.expr as { field?: unknown }).field == null)
            ? [{ code: "schema", path: `universe.query.order_by[${at}].expr`, message: EMPTY_KEY, rule_id: null }]
            : [],
        );
        return answer("check", json({ valid: !diagnostics.length, diagnostics }));
      }
      if (check === "failed") return answer("check", json(null, 504));
      if (check === "clean") return answer("check", json({ valid: true, diagnostics: [] }));
      const another = { code: "unknown_field", path: "universe.query.where", message: "There is no such field.", rule_id: null };
      if (check === "another") return answer("check", json({ valid: false, diagnostics: [another] }));
      if (check === "look-back and another") {
        return answer("check", json({ valid: false, diagnostics: [another, ...lookBack.diagnostics] }));
      }
      if (check !== "look-back") await check;
      return answer("check", json(lookBack));
    }
    if (url.includes("/universe/members")) {
      const rows = answers.rows ?? "refused";
      if (rows === "timeout") return answer("rows", json(null, 504));
      const { as_of } = JSON.parse(String(init?.body)) as { as_of: string };
      return answer("rows", rows === "loaded" ? json(many ? manyRows(as_of) : LOADED.rows) : json({ detail: REFUSAL, diagnostics: diagnosticsFor(rows) }, 400));
    }
    if (url.includes("/authoring")) return json(authoring);
    if (url.includes("/as-of-range")) {
      await datesAfter;
      return json({ dates: [SESSION, "2026-12-09"] });
    }
    if (url.includes("/backtests/runs?")) return json({ runs: [] });
    if (url.includes("/backtests/specs/strat-1")) {
      return json({ ir_id: "strat-1", title: leaders.name, schema_status: "v3", spec: leaders, ir_content_hash: "h1" });
    }
    if (url.includes("/graphql")) {
      const { query, variables } = JSON.parse(String(init?.body)) as { query: string; variables: { groupBy?: string | null; asOf?: string } };
      if (query.includes("PreviewSigmaRailScreen")) {
        // Another session has its own count.
        if (variables.asOf === OTHER_SESSION && (answers.count ?? "refused") === "loaded") {
          return answer("count", json({ data: { sigmarailScreenPreview: OTHER_SESSION_COUNT } }));
        }
        return graphqlAnswer("sigmarailScreenPreview", "count");
      }
      if (query.includes("GetSigmaRailQueryConditionCounts")) {
        return graphqlAnswer("sigmarailQueryConditionCounts", variables.groupBy ? "membership" : "charts");
      }
      if (query.includes("PreviewSigmaRailUniverseAfterRules")) {
        const refused = { code: "once_rule", reason: "Run a backtest.", problems: [] };
        return answer("after-rules preview", json({ data: { sigmarailUniverseAfterRules: many ? MANY_AFTER_RULES : { refused } } }));
      }
    }
    return never();
  });
}

/** The market dates wait for this, so a test can have Check answer before any place may ask. */
let datesAfter: Promise<unknown> | null = null;

/** The same query as a screen: it names no parameter or definition. */
const SCREEN = { ...leaders.universe.query!, where: { type: "all", items: [(leaders.universe.query!.where as unknown as { items: unknown[] }).items[1]] } } as V3Query;

function Screener() {
  const [query, setQuery] = useState(SCREEN);
  const [asOf, setAsOf] = useState<string | null>(null);
  return (
    <InlineScreenerPanel
      query={query}
      loaded
      onQueryChange={setQuery}
      asOf={asOf}
      onAsOfChange={setAsOf}
      presets={[]}
      savedScreens={[]}
      onSelectPreset={() => undefined}
      onSelectSaved={() => undefined}
      screenName="Leaders"
      screenKind="Saved screen"
    />
  );
}

/** The Screener on the same server, with Membership over time open. */
function openScreener(answers: Partial<Record<Place, Answer>>, check: Check = "look-back") {
  window.localStorage.setItem(MEMBERSHIP_STORAGE_KEY, "open");
  serve(answers, check, LOOK_BACK_IN_FILTER);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <Screener />
      </MemoryRouter>
    </QueryClientProvider>,
  );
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
/** Every one of these has its answer and the page has drawn it: what isn't on screen now won't come. */
const settle = async (...asked: Asked[]) => {
  await waitFor(() => expect(asked.filter((who) => !answered.has(who))).toEqual([]), WAIT);
  await act(async () => undefined);
};
const EVERY: Asked[] = [...PLACES, "check"];
/** A place that is loading: its loading words, no sentence, no control and none of the server's own words. */
const LOADING: Record<Exclude<Place, "charts">, { testId: string; text: string }> = {
  count: { testId: "query-funnel-scanned", text: "Counting…" },
  membership: { testId: "membership-loading", text: "Loading the membership history…" },
  rows: { testId: "v3-universe-rows-state", text: "Loading the query's rows…" },
};
const loads = (place: Exclude<Place, "charts">) =>
  waitFor(() => {
    const shown = screen.getByTestId(LOADING[place].testId);
    expect(shown.textContent).toContain(LOADING[place].text);
    expect(within(shown).queryByRole("button", { name: "Try again" })).toBeNull();
  }, WAIT);
const noRawText = () => expect(document.body.textContent).not.toContain(REFUSAL);

beforeEach(() => {
  window.localStorage.clear();
  setActiveTenantId("tenant-1");
  jest.mocked(authenticatedFetch).mockReset();
  answered.clear();
  datesAfter = null;
  many = false;
});
afterEach(() => {
  jest.useRealTimers();
  setActiveTenantId(null);
});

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

describe("one look (#1385)", () => {
  it.each(PLACES)("%s: the sentence has the look of a problem under a condition", async (place) => {
    open({ [place]: "refused" });
    await says(place);
    const sentence = [placeOf(place), ...placeOf(place).querySelectorAll("*")].filter((el) => el.textContent === SENTENCES[place]).pop();
    expect(sentence?.closest(".border-l-amber-700")).toHaveClass(...PROBLEM_LOOK.split(" "));
  });
});

describe("the problem without the refusal", () => {
  test("the result table's line: a count that timed out keeps its own words", async () => {
    open({ count: "timeout" });
    await offersRetry("count");
    await says("rows");
    expect(tableLine()).toBe("Couldn't count the funnel.");
  });

  test("the count's Try again is 44 px to press below 1024 px wide", async () => {
    open({ count: "timeout" });
    await offersRetry("count");
    const [button] = within(placeOf("count")).getAllByRole("button", { name: "Try again" });
    expect(button!.className.split(" ")).toEqual(expect.arrayContaining(["max-lg:min-h-11", "max-lg:min-w-11"]));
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
    await settle(...EVERY);
    PLACES.forEach(noSentence);
  });

  test("what did load is never replaced", async () => {
    open({ count: "loaded", membership: "loaded", rows: "loaded", charts: "loaded" });
    await waitFor(() => expect(screen.getByTestId("query-funnel-scanned").textContent).toContain("5,210 scanned"), WAIT);
    await waitFor(() => expect(within(screen.getByTestId("v3-universe-rows")).getByText("AAA")).toBeTruthy(), WAIT);
    await settle(...EVERY);
    expect(screen.queryByTestId("membership-error")).toBeNull();
    expect(screen.queryByTestId("condition-charts-message")).toBeNull();
    PLACES.forEach(noSentence);
  });
});

describe("the refusal without the problem", () => {
  test("the result table's line: Check reports no look-back, so it keeps its own words", async () => {
    open({}, "clean");
    await offersRetry("count");
    await settle(...EVERY);
    expect(tableLine()).toBe("Couldn't count the funnel.");
  });

  test.each(PLACES)("%s: Check reports no look-back, so it shows what it did", async (place) => {
    // With the count loaded, the charts' line is on screen to be read.
    open(place === "charts" ? { count: "loaded" } : {}, "clean");
    if (place === "charts") {
      await waitFor(() => expect(screen.getByTestId("condition-charts-period-button")).toBeTruthy(), WAIT);
      await settle(...EVERY);
      expect(screen.queryByTestId("condition-charts-message")).toBeNull();
    } else {
      await offersRetry(place);
      await settle(...EVERY);
    }
    noSentence(place);
  });

  test("while Check runs nothing is claimed; its answer brings the sentences", async () => {
    let checkAnswers: (value?: unknown) => void = () => undefined;
    open({}, new Promise((resolve) => (checkAnswers = resolve)));
    // Refused, and Check hasn't said why yet: each place is still loading (#1402 decision 1).
    await settle(...PLACES);
    for (const place of ["count", "membership", "rows"] as const) await loads(place);
    PLACES.forEach(noSentence);
    noRawText();
    await act(async () => checkAnswers());
    for (const place of PLACES) await says(place);
  });

  test("when Check failed, each keeps Try again", async () => {
    open({}, "failed");
    for (const place of ["count", "membership", "rows"] as const) await offersRetry(place);
    await settle(...EVERY);
    PLACES.forEach(noSentence);
  });

  test("an edit to the query that Check hasn't seen takes the sentences away until it answers", async () => {
    open({});
    for (const place of PLACES) await says(place);
    serve({}, new Promise(() => undefined), LOOK_BACK_IN_FILTER);
    keep(5);
    // Check is asked again and hasn't answered: loading, not a sentence it no longer stands behind (#1402 decision 1).
    for (const place of ["count", "membership", "rows"] as const) await loads(place);
    PLACES.forEach(noSentence);
    noRawText();
  });

  test("an edit to the strategy's name leaves the sentences as they are, while Check runs again", async () => {
    open({});
    for (const place of PLACES) await says(place);
    await settle(...EVERY);
    serve({}, new Promise(() => undefined), LOOK_BACK_IN_FILTER);
    const checks = () => jest.mocked(authenticatedFetch).mock.calls.filter(([url]) => String(url).includes("/validate")).length;
    const before = checks();
    jest.useFakeTimers({ doNotFake: ["queueMicrotask", "nextTick"] });
    fireEvent.change(screen.getByRole("textbox", { name: "Name of this strategy" }), { target: { value: "Renamed" } });
    await pass(1_000);
    // Check was asked about the renamed strategy and hasn't answered; its answer for this query still stands.
    expect(checks() - before).toBe(1);
    for (const place of PLACES) await says(place);
    expect(tableLine()).toBe(SENTENCES.count);
    expect(document.body.textContent).not.toContain("Counting…");
  });
});

test("a look-back in a returned column: the rows wait for it, and a count that timed out keeps Try again", async () => {
  const [column] = Object.keys(leaders.universe.query!.fields);
  open({ count: "timeout", membership: "loaded", charts: "loaded" }, "look-back", `universe.query.fields.${column}`);
  await says("rows");
  await offersRetry("count");
  await settle(...EVERY);
  for (const place of ["count", "membership", "charts"] as const) noSentence(place);
});

const ALL_LOADED = { count: "loaded", membership: "loaded", rows: "loaded", charts: "loaded" } as const;

/**
 * Time passes on jest's clock, so "nothing was sent" is said after every delay has run out, with no
 * real wait. In steps, since the page draws what a step changed, and asks for it, only once the step ends.
 */
async function pass(ms: number) {
  for (let passed = 0; passed < ms; passed += 50) {
    await act(async () => {
      await jest.advanceTimersByTimeAsync(50);
    });
  }
}
const pickSession = (date: string) => fireEvent.change(screen.getByLabelText("Results date"), { target: { value: date } });
/** The Screener's date is behind its as-of button. */
function pickScreenerSession(date: string) {
  fireEvent.click(screen.getByRole("button", { name: /^Choose as-of date/ }));
  fireEvent.change(screen.getByLabelText("Enter a date"), { target: { value: date } });
}
/** Sets Keep to the top `n`: an edit to what the count depends on. */
function keep(n: number) {
  fireEvent.click(screen.getByRole("button", { name: "Edit limit" }));
  const input = screen.getByRole("spinbutton", { name: "Query limit: number" });
  fireEvent.change(input, { target: { value: String(n) } });
  fireEvent.blur(input);
}
const at = (path: string) => [...document.querySelectorAll<HTMLElement>("[data-path]")].find((e) => e.dataset.path === path)!;
/** Picks the first field the sort key at `i` doesn't already read. */
function pickField(i: number) {
  // A key that already reads a field shows it in words until it is opened.
  const closed = at(`universe.query.order_by[${i}].expr:open`);
  if (closed) fireEvent.click(closed);
  fireEvent.click(within(at(`universe.query.order_by[${i}].expr:field`)).getByRole("button"));
  const options = screen.getAllByRole("option").filter((option) => option.tagName !== "OPTION");
  fireEvent.click(options.find((option) => option.getAttribute("aria-selected") !== "true" && !option.getAttribute("aria-disabled"))!);
}
const rows = () => within(screen.getByTestId("v3-universe-rows")).getByText("AAA");
const sortBy = () => screen.getByTestId("query-sort-row").parentElement!;
const COUNT_WAITS = "The count can't run until the empty sort key is filled in or removed.";

/** The open page has loaded everything; from here time is jest's. Returns the place of the key "+ add sort key" adds. */
async function loaded() {
  await waitFor(() => expect(placeOf("count").textContent).toContain("5,210 scanned"), WAIT);
  await waitFor(() => expect(rows()).toBeTruthy(), WAIT);
  await settle(...EVERY);
  answered.clear();
  jest.useFakeTimers({ doNotFake: ["queueMicrotask", "nextTick"] });
  fireEvent.click(screen.getByRole("button", { name: "Edit sort order" }));
  return screen.getAllByRole("button", { name: "Remove sort key" }).length;
}

/** Each place that would ask says why it can't, with no control; `count`: whether the count still stands. */
function saysEmptyKey(count: "stays" | "waits") {
  for (const place of ["membership", "rows", "charts"] as const) {
    expect(placeOf(place).textContent!.replace(/^ · /, "").trim()).toBe(EMPTY_KEY_SENTENCES[place]);
    expect(within(placeOf(place)).queryByRole("button")).toBeNull();
  }
  if (count === "stays") {
    // The count was made for everything it depends on, so it stays.
    expect(placeOf("count").textContent).toContain("5,210 scanned");
    expect(document.body.textContent).not.toContain(COUNT_WAITS);
  } else {
    expect(placeOf("count").textContent!.startsWith(COUNT_WAITS)).toBe(true);
    expect(tableLine()).toBe(COUNT_WAITS);
  }
}

/** Once every delay has run out: the served message under Sort by and nowhere below Keep, and nothing but Check asked. */
async function onlyCheckAsked() {
  await pass(1_000);
  expect(within(sortBy()).getByText(EMPTY_KEY)).toBeTruthy();
  const shown = [...document.querySelectorAll("[data-diagnostic-path^='universe.query.order_by']")];
  expect(shown.map((problem) => sortBy().contains(problem))).toEqual([true]);
  expect(within(screen.getByTestId("query-keep-row").parentElement!).queryByText(EMPTY_KEY)).toBeNull();
  expect([...answered]).toEqual(["check"]);
}

/** The message and every sentence are gone, at once. */
function noEmptyKey() {
  expect(within(sortBy()).queryByText(EMPTY_KEY)).toBeNull();
  for (const sentence of [COUNT_WAITS, ...Object.values(EMPTY_KEY_SENTENCES)]) expect(document.body.textContent).not.toContain(sentence);
}

function removeLastKey() {
  const removes = screen.getAllByRole("button", { name: "Remove sort key" });
  fireEvent.click(removes[removes.length - 1]!);
}

/** The flows of an empty sort key, the same on Universe and on the Screener (#1402 decisions 2 and 5). */
function emptySortKeyTests(openPage: () => void, afterRules: Asked[], pick: (date: string) => void) {
  test("an empty sort key and another session picked: the count of the first session is not shown under the new one", async () => {
    openPage();
    await loaded();
    const counts = () =>
      jest
        .mocked(authenticatedFetch)
        .mock.calls.filter(([, init]) => String(init?.body).includes("PreviewSigmaRailScreen"))
        .map(([, init]) => (JSON.parse(String(init!.body)) as { variables: { asOf: string } }).variables.asOf);
    const before = counts().length;
    expect(tableLine()).toBe("412 matched");
    fireEvent.click(screen.getByText("+ add sort key"));

    pick(OTHER_SESSION);
    await pass(1_000);
    expect(tableLine()).toBe(COUNT_WAITS);
    expect(placeOf("count").textContent!.startsWith(COUNT_WAITS)).toBe(true);
    expect(counts().slice(before)).toEqual([]);

    pick(SESSION);
    await pass(1_000);
    expect(tableLine()).toBe("412 matched");
    expect(placeOf("count").textContent).toContain("5,210 scanned");
    expect(counts().slice(before)).toEqual([]);

    pick(OTHER_SESSION);
    await pass(1_000);
    expect(tableLine()).toBe(COUNT_WAITS);
    removeLastKey();
    await pass(1_000);
    expect(tableLine()).toBe("398 matched");
    expect(placeOf("count").textContent).toContain("5,190 scanned");
    expect(counts().slice(before)).toEqual([OTHER_SESSION]);
  });

  test("an empty sort key: its message under Sort by, each place's sentence, no request, and all back once it is removed", async () => {
    openPage();
    await loaded();
    fireEvent.click(screen.getByText("+ add sort key"));
    // At once, before Check answers.
    saysEmptyKey("stays");
    await onlyCheckAsked();
    saysEmptyKey("stays");

    removeLastKey();
    // Gone at once, without waiting for Check.
    noEmptyKey();
    await pass(1_000);
    expect(rows()).toBeTruthy();
    expect(screen.queryByTestId("membership-error")).toBeNull();
    expect(screen.queryByTestId("condition-charts-message")).toBeNull();
  });

  test("“A field” with no field picked is an empty sort key still; picking one brings the results", async () => {
    openPage();
    const added = await loaded();
    fireEvent.click(screen.getByText("+ add sort key"));
    await onlyCheckAsked();

    answered.clear();
    fireEvent.change(screen.getByRole("combobox", { name: `Sort by ${added + 1}` }), { target: { value: "ref" } });
    saysEmptyKey("stays");
    await onlyCheckAsked();
    saysEmptyKey("stays");

    answered.clear();
    pickField(added);
    noEmptyKey();
    await pass(1_000);
    // The key reads a field now, so everything is asked again, the count too.
    expect([...answered].sort()).toEqual(["charts", "check", "count", "membership", "rows", ...afterRules].sort());
    expect(placeOf("count").textContent).toContain("5,210 scanned");
    expect(rows()).toBeTruthy();
    expect(screen.queryByTestId("membership-error")).toBeNull();
    expect(screen.queryByTestId("condition-charts-message")).toBeNull();
  });

  test("an empty sort key removed after the limit changed: the count is asked for the new limit", async () => {
    openPage();
    await loaded();
    keep(5);
    fireEvent.click(screen.getByText("+ add sort key"));
    // The count on screen was made for another limit.
    saysEmptyKey("waits");
    await onlyCheckAsked();
    saysEmptyKey("waits");

    removeLastKey();
    noEmptyKey();
    await pass(1_000);
    expect([...answered].sort()).toEqual(["charts", "check", "count", "membership", "rows", ...afterRules].sort());
    expect(placeOf("count").textContent).toContain("5,210 scanned");
  });

  test("an empty sort key filled in after the filter changed: the count is asked once, for the query on screen", async () => {
    openPage();
    const added = await loaded();
    fireEvent.click(screen.getByText("+ add sort key"));
    keep(5);
    await onlyCheckAsked();
    const counts = () =>
      jest.mocked(authenticatedFetch).mock.calls.filter(([, init]) => String(init?.body).includes("PreviewSigmaRailScreen")).length;
    const before = counts();
    fireEvent.change(screen.getByRole("combobox", { name: `Sort by ${added + 1}` }), { target: { value: "ref" } });
    pickField(added);
    await pass(1_000);
    expect(counts() - before).toBe(1);
    expect(placeOf("count").textContent).toContain("5,210 scanned");
  });

  test("while a sort key is empty, a count made before another key's field changed is not shown as current", async () => {
    openPage();
    await loaded();
    fireEvent.click(screen.getByText("+ add sort key"));
    saysEmptyKey("stays");
    pickField(0);
    saysEmptyKey("waits");
    await onlyCheckAsked();
    saysEmptyKey("waits");
  });
}

/** What is drawn from the rows, around them. `null`: not on screen. */
const around = () => ({
  heading: screen.getByTestId("v3-universe-session").textContent,
  sectors: screen.queryByText(/^Share of /)?.textContent ?? null,
  members: screen.queryByTestId("v3-universe-run-members")?.textContent ?? null,
  more: screen.queryByRole("button", { name: /^Show more/ })?.textContent ?? null,
  tickers: MANY.filter((ticker) => screen.queryAllByText(ticker).length).length,
});
const removeCondition = () => fireEvent.click(screen.getByRole("button", { name: "Remove condition 2" }));

describe("while the rows wait, nothing drawn from the last rows shows as current (#1409)", () => {
  const SHOWN = { heading: "Query rows on 10 Dec 2026", more: "Show more · 5 remaining", tickers: 25 };
  const GONE = { sectors: null, members: null, more: null, tickers: 0 };

  test("Universe, an empty sort key: the sectors, the members figure and Show more go, and the heading names the picked session", async () => {
    many = true;
    open(ALL_LOADED, "empty sort key");
    await loaded();
    await pass(1_000);
    expect(around()).toEqual({ ...SHOWN, sectors: expect.stringMatching(/^Share of 30 rows/), members: " · 12 members" });

    fireEvent.click(screen.getByText("+ add sort key"));
    expect(around()).toEqual({ ...GONE, heading: "Query rows on 10 Dec 2026" });
    removeCondition();
    pickSession("2026-12-09");
    await pass(1_000);
    expect(around()).toEqual({ ...GONE, heading: "Query rows on 9 Dec 2026 (picked)" });
    saysEmptyKey("waits");

    removeLastKey();
    await pass(1_000);
    // The rows for the edited query on the picked session; the preview answered for 10 Dec, so no members figure.
    expect(around()).toEqual({
      heading: "Query rows on 9 Dec 2026 (picked)",
      sectors: expect.stringMatching(/^Share of 30 rows/),
      members: null,
      more: "Show more · 5 remaining",
      tickers: 25,
    });
  });

  test("Universe, a look-back problem: the same", async () => {
    many = true;
    open(ALL_LOADED, "clean");
    await loaded();
    await pass(1_000);
    expect(around()).toEqual({ ...SHOWN, sectors: expect.stringMatching(/^Share of 30 rows/), members: " · 12 members" });

    serve({}, "look-back", LOOK_BACK_IN_FILTER);
    removeCondition();
    pickSession("2026-12-09");
    await pass(1_000);
    expect(placeOf("rows").textContent).toBe(SENTENCES.rows);
    expect(around()).toEqual({ ...GONE, heading: "Query rows on 9 Dec 2026 (picked)" });
  });

  test("Universe, an ordinary edit to the filter: the last rows stay, marked as updating, until the new ones answer", async () => {
    many = true;
    open(ALL_LOADED, "clean");
    await loaded();
    await pass(1_000);
    jest.mocked(authenticatedFetch).mockImplementation(never);
    removeCondition();
    await pass(1_000);
    expect(around()).toEqual({ ...SHOWN, sectors: expect.stringMatching(/^Share of 30 rows/), members: " · 12 members" });
    expect(screen.getByTestId("v3-universe-results").textContent).toContain("412 matched · 12 membersUpdating…");
  });

  test("the Screener, an empty sort key: Show more goes, and the heading names the picked session", async () => {
    many = true;
    openScreener(ALL_LOADED, "empty sort key");
    await loaded();
    await pass(1_000);
    expect(around()).toEqual({ ...SHOWN, sectors: null, members: null });

    fireEvent.click(screen.getByText("+ add sort key"));
    expect(around()).toEqual({ ...GONE, heading: "Query rows on 10 Dec 2026" });
    pickScreenerSession("2026-12-09");
    await pass(1_000);
    expect(around()).toEqual({ ...GONE, heading: "Query rows on 9 Dec 2026 (picked)" });
  });
});

describe("an empty sort key on Universe (#1402 decision 5)", () => {
  emptySortKeyTests(() => open(ALL_LOADED, "empty sort key"), ["after-rules preview"], pickSession);
});

describe("the Screener follows the same rule (#1402 decision 2)", () => {
  const asked = (part: string) => jest.mocked(authenticatedFetch).mock.calls.filter(([url]) => String(url).includes(part)).length;

  test("a look-back problem that every request was refused for: each place says its sentence, with no control", async () => {
    openScreener({});
    for (const place of PLACES) await says(place);
    expect(tableLine()).toBe(SENTENCES.count);
  });

  test("until Check answers, a refused place is loading; then it says its sentence", async () => {
    let release!: () => void;
    openScreener({}, new Promise<void>((resolve) => (release = resolve)));
    for (const place of ["count", "membership", "rows"] as const) await loads(place);
    await settle(...PLACES);
    PLACES.forEach(noSentence);
    noRawText();
    release();
    for (const place of PLACES) await says(place);
  });

  test("Check reports no look-back problem: a refused place keeps Try again", async () => {
    openScreener({}, "clean");
    for (const place of ["count", "membership", "rows"] as const) await offersRetry(place);
    await settle(...EVERY);
    PLACES.forEach(noSentence);
  });

  test("the server doesn't answer: each place keeps Try again, and pressing it asks again", async () => {
    openScreener({ count: "timeout", membership: "timeout", rows: "timeout", charts: "timeout" }, "failed");
    for (const place of PLACES) await offersRetry(place);
    PLACES.forEach(noSentence);
    expect(asked("/universe/members")).toBe(1);
    fireEvent.click(within(placeOf("rows")).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(asked("/universe/members")).toBe(2), WAIT);
    await offersRetry("rows");
  });

  test("a problem other than look-back: the charts send no request", async () => {
    let release!: () => void;
    datesAfter = new Promise<void>((resolve) => (release = resolve));
    openScreener(ALL_LOADED, "another");
    // Check has answered before the market dates let any place ask.
    await settle("check");
    release();
    await settle("count", "membership", "rows");
    expect(answered.has("charts")).toBe(false);
    expect(screen.queryByTestId("condition-charts-message")).toBeNull();
  });

  emptySortKeyTests(() => openScreener(ALL_LOADED, "empty sort key"), [], pickScreenerSession);
});
