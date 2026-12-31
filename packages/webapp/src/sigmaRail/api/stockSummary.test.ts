import { setActiveTenantId } from "../lib/tenantRequest";

import { authenticatedFetch } from "./authenticatedFetch";
import { ApiError } from "./httpErrors";
import { fetchStockLinks, fetchStockSummary, fetchWholeHistory } from "./stockSummary";

jest.mock("./authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));

beforeEach(() => setActiveTenantId("tenant-1"));
afterEach(() => setActiveTenantId(null));

const ASKED = { ticker: "ABCD", asOfDate: null };
const replies = (body: string, status = 200) => jest.mocked(authenticatedFetch).mockResolvedValue(new Response(body, { status }));
const failure = (request: Promise<unknown>) => request.then(() => "no failure", (error: unknown) => error);
const EACH = [["the page's facts", fetchStockSummary], ["the whole history", fetchWholeHistory], ["the links", fetchStockLinks]] as const;

const REASON = "Couldn't load the prices. They aren't unknown: the read failed. Try again.";

test("a whole history that couldn't be read fails with the server's reason, not as a stock with no bars", async () => {
  replies(JSON.stringify({ data: { sigmarailStockSummary: { bars: null } }, errors: [{ message: REASON }] }));
  expect(await failure(fetchWholeHistory(ASKED))).toEqual(new Error(REASON));
});

test("a whole history missing with no reason says the answer couldn't be read", async () => {
  replies(JSON.stringify({ data: { sigmarailStockSummary: { bars: null } } }));
  expect(await failure(fetchWholeHistory(ASKED))).toEqual(new Error("The server sent an answer Studio couldn't read."));
});

test("a stock with no bars has an empty history", async () => {
  replies(JSON.stringify({ data: { sigmarailStockSummary: { bars: [] } } }));
  expect(await fetchWholeHistory(ASKED)).toEqual([]);
});

test("the links ask for the exchange and the listing and nothing else, and keep a part that failed as null", async () => {
  const summary = { names: { exchange: "NYSE" }, listing: null };
  replies(JSON.stringify({ data: { sigmarailStockSummary: summary }, errors: [{ message: REASON }] }));
  expect(await fetchStockLinks(ASKED)).toEqual(summary);
  const { query, variables } = JSON.parse(String(jest.mocked(authenticatedFetch).mock.lastCall![1]?.body));
  expect(query.replace(/\s+/g, " ")).toContain("{ names { exchange } listing { isdelisted companysite secfilings } } }");
  expect(variables).toEqual({ tenantId: "tenant-1", ticker: "ABCD", asOfDate: null });
});

describe.each(EACH)("%s", (_, request) => {
  test("fails with the status when the server refuses, even when its answer has the facts in it", async () => {
    replies(JSON.stringify({ detail: "You can't see this tenant.", data: { sigmarailStockSummary: { bars: [] } } }), 403);
    const error = await failure(request(ASKED));
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 403, message: "You can't see this tenant." });
  });

  test("a gateway's own page never reaches the reader", async () => {
    replies("<html><h1>502 Bad Gateway</h1></html>", 502);
    expect(await failure(request(ASKED))).toMatchObject({ status: 502, message: "The server isn't available right now." });
  });

  test("an answer that isn't JSON says it couldn't be read", async () => {
    replies("<html>Sign in</html>");
    expect(await failure(request(ASKED))).toEqual(new Error("The server sent an answer Studio couldn't read."));
  });
});
