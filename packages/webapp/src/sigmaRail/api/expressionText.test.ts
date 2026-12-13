import { readFileSync } from "fs";
import { resolve } from "path";

import { setActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import {
  canonicalTree,
  completeExpression,
  COMPLETE_EXPRESSION_QUERY,
  EXPRESSION_TIMEOUT_MS,
  ExpressionCallError,
  parseExpression,
  PARSE_EXPRESSION_QUERY,
  printExpression,
  PRINT_EXPRESSION_QUERY,
  sameTree,
} from "./expressionText";

jest.mock("./authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));

const fetchMock = jest.mocked(authenticatedFetch);

function graphqlResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

const squash = (text: string) => text.split(/\s+/).filter(Boolean).join(" ");
const operation = (name: string) =>
  readFileSync(resolve(__dirname, `../../../../mcp-server/operations/${name}.graphql`), "utf-8")
    .split("\n")
    .filter((line) => !line.startsWith("#"))
    .join("\n");

const RS80 = { type: "gte", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 80 } };

describe("expressionText client (ADR 0107 rule 7)", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    setActiveTenantId("tenant-1");
  });

  it("sends the SigmaRail MCP tools' query documents", () => {
    expect(squash(PARSE_EXPRESSION_QUERY)).toBe(squash(operation("parse-sigmarail-expression")));
    expect(squash(PRINT_EXPRESSION_QUERY)).toBe(squash(operation("print-sigmarail-expression")));
  });

  it("asks the server to parse the text at its place in the document, with the active tenant", async () => {
    const answer = { tree: RS80, result_type: "bool", diagnostics: [], sentence: "Relative strength rating (percentile 0-100) is at least 80" };
    fetchMock.mockResolvedValue(graphqlResponse({ data: { sigmarailExpressionParse: answer } }));
    const doc = { kind: "sigmarail.strategy", version: 3 } as never;
    await expect(parseExpression("px.rs_rating >= 80", "universe.query.where", doc)).resolves.toEqual(answer);
    const [path, init] = fetchMock.mock.calls[0]!;
    expect(path).toBe("/api/graphql/");
    const body = JSON.parse(String(init?.body));
    expect(body.query).toBe(PARSE_EXPRESSION_QUERY);
    expect(body.variables).toEqual({ tenantId: "tenant-1", text: "px.rs_rating >= 80", site: "universe.query.where", document: doc });
  });

  it("asks the server to print a stored node", async () => {
    const answer = { writable: true, text: "px.rs_rating >= 80", reason: null };
    fetchMock.mockResolvedValue(graphqlResponse({ data: { sigmarailExpressionPrint: answer } }));
    await expect(printExpression(RS80)).resolves.toEqual(answer);
    const body = JSON.parse(String(fetchMock.mock.calls[0]![1]?.body));
    expect(body.query).toBe(PRINT_EXPRESSION_QUERY);
    expect(body.variables).toEqual({ tenantId: "tenant-1", expression: RS80 });
  });

  it("asks the server for the word under the caret and the names it could be", async () => {
    const answer = {
      word: [0, 5],
      suggestions: [{ text: "px.adv20_dollar", ns: "row", name: "adv20_dollar", title: "Average daily dollar volume, 20 sessions (USD)", meaning: null }],
    };
    fetchMock.mockResolvedValue(graphqlResponse({ data: { sigmarailExpressionComplete: answer } }));
    const doc = { kind: "sigmarail.strategy", version: 3 } as never;
    await expect(completeExpression("adv20", 5, "universe.query.where", doc)).resolves.toEqual(answer);
    const body = JSON.parse(String(fetchMock.mock.calls[0]![1]?.body));
    expect(body.query).toBe(COMPLETE_EXPRESSION_QUERY);
    expect(body.variables).toEqual({ tenantId: "tenant-1", text: "adv20", caret: 5, site: "universe.query.where", document: doc });
  });

  it("names each failure: a GraphQL error, an empty or malformed answer, and no answer", async () => {
    const kindOf = (call: Promise<unknown>) =>
      call.then(
        () => "answered",
        (error: unknown) => (error instanceof ExpressionCallError ? error.kind : "other"),
      );
    const doc = {} as never;
    fetchMock.mockResolvedValueOnce(graphqlResponse({ errors: [{ message: "Not allowed" }] }));
    await expect(kindOf(printExpression(RS80))).resolves.toBe("server_error");
    fetchMock.mockResolvedValueOnce(graphqlResponse({ data: { sigmarailExpressionPrint: null } }));
    await expect(kindOf(printExpression(RS80))).resolves.toBe("empty");
    // An answer without the field's shape, such as {}, is empty, never a stuck check.
    fetchMock.mockResolvedValueOnce(graphqlResponse({ data: { sigmarailExpressionParse: {} } }));
    await expect(kindOf(parseExpression("px.close > 1", "universe.query.where", doc))).resolves.toBe("empty");
    fetchMock.mockResolvedValueOnce(graphqlResponse({ data: { sigmarailExpressionComplete: { word: "x", suggestions: [] } } }));
    await expect(kindOf(completeExpression("x", 1, "universe.query.where", doc))).resolves.toBe("empty");
    fetchMock.mockResolvedValueOnce(graphqlResponse({}, 502));
    await expect(kindOf(printExpression(RS80))).resolves.toBe("network");
    fetchMock.mockResolvedValueOnce(graphqlResponse({}, 500));
    await expect(kindOf(printExpression(RS80))).resolves.toBe("server_error");
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(kindOf(printExpression(RS80))).resolves.toBe("network");
  });

  it("a server that never answers fails as no answer once the wait is over", async () => {
    jest.useFakeTimers();
    try {
      fetchMock.mockImplementation(
        (_path, init) =>
          new Promise((_resolve, reject) =>
            init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))),
          ),
      );
      const call = printExpression(RS80).catch((error: unknown) => error);
      await jest.advanceTimersByTimeAsync(EXPRESSION_TIMEOUT_MS);
      const error = await call;
      expect(error).toBeInstanceOf(ExpressionCallError);
      expect((error as ExpressionCallError).kind).toBe("network");
    } finally {
      jest.useRealTimers();
    }
  });

  it("compares trees by content, whatever their key order", () => {
    const reordered = { right: { value: 80, type: "lit" }, type: "gte", left: { field: "rs_rating", ns: "row", type: "ref" } };
    expect(canonicalTree(reordered)).toBe(
      '{"left":{"field":"rs_rating","ns":"row","type":"ref"},"right":{"type":"lit","value":80},"type":"gte"}',
    );
    expect(sameTree(RS80, reordered)).toBe(true);
    expect(sameTree(RS80, { ...RS80, right: { type: "lit", value: 85 } })).toBe(false);
    // Item order in a list is meaning, not layout.
    expect(sameTree({ type: "all", items: [1, 2] }, { type: "all", items: [2, 1] })).toBe(false);
  });
});
