import { readFileSync } from "fs";
import { resolve } from "path";

import { setActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { fetchRunFacts, RUN_FACTS_QUERY } from "./runFacts";

jest.mock("./authenticatedFetch", () => ({
  authenticatedFetch: jest.fn(),
}));

const authenticatedFetchMock = jest.mocked(authenticatedFetch);

function graphqlResponse(runFacts: unknown): Response {
  return new Response(JSON.stringify({ data: { runFacts } }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function squash(text: string): string {
  return text.split(/\s+/).filter(Boolean).join(" ");
}

describe("runFacts client", () => {
  beforeEach(() => {
    authenticatedFetchMock.mockReset();
    setActiveTenantId("tenant-1");
  });

  it("sends the SigmaRail MCP tool's query document", () => {
    const operation = readFileSync(
      resolve(__dirname, "../../../../mcp-server/operations/get-sigmarail-run-facts.graphql"),
      "utf-8",
    );
    const body = operation.split("\n").filter((line) => !line.startsWith("#")).join("\n");
    expect(squash(RUN_FACTS_QUERY)).toBe(squash(body));
  });

  it("reads one view with the active tenant", async () => {
    authenticatedFetchMock.mockResolvedValue(graphqlResponse({ run_id: "r1", view: "alpha", rows: [] }));

    await expect(
      fetchRunFacts({ run: "r1", view: "alpha", from: "2025-01-02", to: "2025-01-15", tickers: ["AAA"] }),
    ).resolves.toMatchObject({ run_id: "r1", view: "alpha" });

    const [path, init] = authenticatedFetchMock.mock.calls[0];
    expect(path).toBe("/api/graphql/");
    expect(JSON.parse(String(init?.body)).variables).toEqual({
      tenantId: "tenant-1",
      run: "r1",
      view: "alpha",
      from: "2025-01-02",
      to: "2025-01-15",
      tickers: ["AAA"],
      cursor: null,
    });
  });

  it("raises the reader's refusal", async () => {
    authenticatedFetchMock.mockResolvedValue(graphqlResponse({ error: "Backtest run not found.", code: "not_found" }));

    await expect(fetchRunFacts({ run: "x", view: "overview" })).rejects.toThrow("Backtest run not found.");
  });
});
