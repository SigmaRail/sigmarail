import { readFileSync } from "fs";
import { resolve } from "path";

import { setActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import {
  canonicalTree,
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
    const answer = { tree: RS80, result_type: "bool", diagnostics: [] };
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

  it("fails, never answers empty, on a GraphQL error or a missing answer", async () => {
    fetchMock.mockResolvedValueOnce(graphqlResponse({ errors: [{ message: "Not allowed" }] }));
    await expect(printExpression(RS80)).rejects.toThrow("Not allowed");
    fetchMock.mockResolvedValueOnce(graphqlResponse({ data: { sigmarailExpressionPrint: null } }));
    await expect(printExpression(RS80)).rejects.toThrow("The server returned no answer");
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
