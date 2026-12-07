import { readFileSync } from "fs";
import { resolve } from "path";

import { setActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { fetchUniverseFunnel, PREVIEW_SCREEN_QUERY, UniverseFunnelError } from "./universeFunnel";

jest.mock("./authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));

const fetchMock = jest.mocked(authenticatedFetch);

function graphqlResponse(value: unknown): Response {
  return new Response(JSON.stringify({ data: { sigmarailScreenPreview: value } }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

const squash = (text: string) => text.split(/\s+/).filter(Boolean).join(" ");

describe("universeFunnel client (#506)", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    setActiveTenantId("tenant-1");
  });

  it("sends the SigmaRail MCP tool's query document", () => {
    const operation = readFileSync(
      resolve(__dirname, "../../../../mcp-server/operations/preview-sigmarail-screen.graphql"),
      "utf-8",
    );
    const body = operation.split("\n").filter((line) => !line.startsWith("#")).join("\n");
    expect(squash(PREVIEW_SCREEN_QUERY)).toBe(squash(body));
  });

  it("asks for the document's funnel on one date with the active tenant", async () => {
    fetchMock.mockResolvedValue(graphqlResponse({ as_of: "2026-12-04", rows_scanned: 10, lines: [], matched: 10, limit: null, members: 10 }));
    const doc = { kind: "sigmarail.strategy", version: 3 };
    await expect(fetchUniverseFunnel(doc, "2026-12-04")).resolves.toMatchObject({ rows_scanned: 10 });
    const [path, init] = fetchMock.mock.calls[0]!;
    expect(path).toBe("/api/graphql/");
    expect(JSON.parse(String(init?.body)).variables).toEqual({ tenantId: "tenant-1", spec: null, document: doc, asOf: "2026-12-04" });
  });

  it("passes on the reader's own error in its words", async () => {
    fetchMock.mockResolvedValue(
      graphqlResponse({ error: "The funnel scan ran past its 30-second limit and was stopped.", code: "query_time_limit" }),
    );
    const failure = fetchUniverseFunnel({}, "2026-12-04");
    await expect(failure).rejects.toBeInstanceOf(UniverseFunnelError);
    await expect(failure).rejects.toThrow("ran past its 30-second limit");
  });
});
