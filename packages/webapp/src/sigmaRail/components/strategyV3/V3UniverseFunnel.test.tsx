/**
 * #1141 review, #1142: the query editor's counts on a new session never carry the failure of the
 * session before. Only the network is mocked.
 */
import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { fetchUniverseFunnel } from "../../api/universeFunnel";
import { screenDocument } from "./screenDocument";
import { countKey, UniverseFunnelProvider, usePublishFunnelTarget, useUniverseQueryCounts } from "./V3UniverseFunnel";
import type { V3Document, V3Query } from "./v3Document";

jest.mock("../../api/universeFunnel", () => ({
  fetchUniverseFunnel: jest.fn(),
  UniverseFunnelError: class UniverseFunnelError extends Error {},
}));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const example = JSON.parse(readFileSync(join(SPEC, "examples/v3/trend-template-breakout.json"), "utf-8")) as V3Document;
const DOC = screenDocument(example.universe.query as V3Query);

/** Every state the editor's counts passed through, in order. */
const seen: { asOf: string | null; failed: boolean; fetching: boolean }[] = [];

function Counts({ asOf }: { asOf: string }) {
  usePublishFunnelTarget(DOC, "doc-1", asOf);
  const counts = useUniverseQueryCounts();
  if (counts) seen.push({ asOf: counts.asOf, failed: counts.failed, fetching: counts.fetching });
  return <span data-testid="state">{counts ? `${counts.asOf} ${counts.failed ? "failed" : counts.fetching ? "counting" : "counted"}` : "none"}</span>;
}

test("a new session's counts start as counting, never as the last session's failure", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  jest.mocked(fetchUniverseFunnel).mockImplementation(async (_doc, asOf) => {
    if (asOf === "2026-11-26") throw new Error("Gateway Timeout");
    return new Promise(() => undefined);
  });
  const tree = (asOf: string) => (
    <QueryClientProvider client={client}>
      <UniverseFunnelProvider doc={DOC}>
        <Counts asOf={asOf} />
      </UniverseFunnelProvider>
    </QueryClientProvider>
  );
  const view = render(tree("2026-11-26"));
  await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("2026-11-26 failed"));

  seen.length = 0;
  view.rerender(tree("2026-11-27"));
  await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("2026-11-27 counting"));
  // Not one render on 27 Nov showed 26 Nov's failure.
  expect(seen.filter((s) => s.asOf === "2026-11-27")).not.toHaveLength(0);
  expect(seen.filter((s) => s.asOf === "2026-11-27" && s.failed)).toEqual([]);
});

/** What the editor's count line would say of `asked`, published as the results do, with `live` on screen. */
function Line({ asked }: { asked: V3Document }) {
  usePublishFunnelTarget(asked, countKey(asked), "2026-11-27");
  const counts = useUniverseQueryCounts();
  const state = !counts ? "none" : (counts.waits ?? (counts.failed ? "failed" : counts.fetching ? "counting" : `counted ${counts.funnel?.matched}`));
  return <span data-testid="line">{state}</span>;
}
const QUERY = DOC.universe.query as V3Query;
const withQuery = (query: Partial<V3Query>): V3Document => ({ ...DOC, universe: { ...DOC.universe, query: { ...QUERY, ...query } } });
const CLOSE = { type: "ref", ns: "row", field: "close" } as const;
const FLIPPED = withQuery({ order_by: QUERY.order_by.map((key) => ({ ...key, direction: key.direction === "asc" ? ("desc" as const) : ("asc" as const) })) });
const EMPTY_KEY = withQuery({ order_by: [...QUERY.order_by, { expr: null, direction: "desc" }] });
const FILLED_KEY = withQuery({ order_by: [...QUERY.order_by, { expr: CLOSE, direction: "desc" }] });
const OTHER_FILTER = withQuery({ where: { type: "gt", left: CLOSE, right: { type: "lit", value: 5 } } as V3Query["where"] });
const EMPTY_SORT_KEY = "The count can't run until the empty sort key is filled in or removed.";
const FUNNEL = { as_of: "2026-11-27", rows_scanned: 5210, lines: [], matched: 412, limit: null, members: 412 };

function page() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const tree = (live: V3Document, asked: V3Document) => (
    <QueryClientProvider client={client}>
      <UniverseFunnelProvider doc={live}>
        <Line asked={asked} />
      </UniverseFunnelProvider>
    </QueryClientProvider>
  );
  return { tree, line: () => screen.getByTestId("line").textContent };
}

describe("what the count depends on (#1409)", () => {
  // Columns are left out on purpose, although the server's count reads them (#1415): a column edit must not run the scan again.
  test("the filter, the limit and what each sort key reads; not a key's direction, nor a key still empty; columns are left out on purpose", () => {
    expect(countKey(FLIPPED)).toBe(countKey(DOC));
    expect(countKey(EMPTY_KEY)).toBe(countKey(DOC));
    expect(countKey(FILLED_KEY)).not.toBe(countKey(DOC));
    expect(countKey(OTHER_FILTER)).not.toBe(countKey(DOC));
    expect(countKey(withQuery({ limit: { type: "lit", value: 7 } }))).not.toBe(countKey(DOC));
  });

  test("a failed count is still this query's after a sort-only edit: its failure stays, not Counting…", async () => {
    jest.mocked(fetchUniverseFunnel).mockReset().mockRejectedValue(new Error("Gateway Timeout"));
    const { tree, line } = page();
    const view = render(tree(DOC, DOC));
    await waitFor(() => expect(line()).toBe("failed"));
    view.rerender(tree(FLIPPED, DOC));
    expect(line()).toBe("failed");
    expect(fetchUniverseFunnel).toHaveBeenCalledTimes(1);
  });

  test("a failed count of the filter before an edit is not this query's: counting again", async () => {
    jest.mocked(fetchUniverseFunnel).mockReset().mockRejectedValue(new Error("Gateway Timeout"));
    const { tree, line } = page();
    const view = render(tree(DOC, DOC));
    await waitFor(() => expect(line()).toBe("failed"));
    // The edit is on screen; the results haven't asked for it yet.
    view.rerender(tree(OTHER_FILTER, DOC));
    expect(line()).toBe("counting");
  });
});

describe("an empty sort key (#1402 decision 5)", () => {
  test("a count already made for the same filter and limit stays, and nothing is asked", async () => {
    jest.mocked(fetchUniverseFunnel).mockReset().mockResolvedValue(FUNNEL as never);
    const { tree, line } = page();
    const view = render(tree(DOC, DOC));
    await waitFor(() => expect(line()).toBe("counted 412"));
    view.rerender(tree(EMPTY_KEY, EMPTY_KEY));
    expect(line()).toBe("counted 412");
    expect(fetchUniverseFunnel).toHaveBeenCalledTimes(1);
  });

  test("with no count for this filter the count says its sentence, asks nothing, and runs once the key is filled in", async () => {
    jest.mocked(fetchUniverseFunnel).mockReset().mockResolvedValue(FUNNEL as never);
    const { tree, line } = page();
    const view = render(tree(EMPTY_KEY, EMPTY_KEY));
    expect(line()).toBe(EMPTY_SORT_KEY);
    await waitFor(() => expect(line()).toBe(EMPTY_SORT_KEY));
    expect(fetchUniverseFunnel).not.toHaveBeenCalled();
    view.rerender(tree(FILLED_KEY, FILLED_KEY));
    await waitFor(() => expect(line()).toBe("counted 412"));
    expect(fetchUniverseFunnel).toHaveBeenCalledTimes(1);
    expect(jest.mocked(fetchUniverseFunnel).mock.calls[0]![0]).toEqual(FILLED_KEY);
  });

  test("changing the filter while the key is empty replaces the count with the sentence", async () => {
    jest.mocked(fetchUniverseFunnel).mockReset().mockResolvedValue(FUNNEL as never);
    const { tree, line } = page();
    const view = render(tree(DOC, DOC));
    await waitFor(() => expect(line()).toBe("counted 412"));
    const edited = withQuery({ where: OTHER_FILTER.universe.query!.where, order_by: EMPTY_KEY.universe.query!.order_by });
    view.rerender(tree(edited, edited));
    await waitFor(() => expect(line()).toBe(EMPTY_SORT_KEY));
    expect(fetchUniverseFunnel).toHaveBeenCalledTimes(1);
  });

  test.each([
    ["another sort key's field", withQuery({ order_by: [{ expr: CLOSE, direction: "desc" }, { expr: null, direction: "desc" }] })],
    ["a parameter", { ...EMPTY_KEY, params: { ...EMPTY_KEY.params, floor: { type: "lit", value: 7 } } } as unknown as V3Document],
    ["the source", withQuery({ from: "other_source", order_by: EMPTY_KEY.universe.query!.order_by } as Partial<V3Query>)],
  ])("changing %s while the key is empty replaces the count with the sentence", async (_, edited) => {
    jest.mocked(fetchUniverseFunnel).mockReset().mockResolvedValue(FUNNEL as never);
    const { tree, line } = page();
    const view = render(tree(DOC, DOC));
    await waitFor(() => expect(line()).toBe("counted 412"));
    view.rerender(tree(edited, edited));
    await waitFor(() => expect(line()).toBe(EMPTY_SORT_KEY));
    expect(fetchUniverseFunnel).toHaveBeenCalledTimes(1);
  });

  test("“A field” with no field picked is empty too: the count stays and nothing is asked", async () => {
    jest.mocked(fetchUniverseFunnel).mockReset().mockResolvedValue(FUNNEL as never);
    const { tree, line } = page();
    const view = render(tree(DOC, DOC));
    await waitFor(() => expect(line()).toBe("counted 412"));
    const unpicked = withQuery({ order_by: [...QUERY.order_by, { expr: { type: "ref", ns: null, field: null }, direction: "desc" }] } as unknown as Partial<V3Query>);
    expect(countKey(unpicked)).toBe(countKey(DOC));
    view.rerender(tree(unpicked, unpicked));
    expect(line()).toBe("counted 412");
    expect(fetchUniverseFunnel).toHaveBeenCalledTimes(1);
  });
});
