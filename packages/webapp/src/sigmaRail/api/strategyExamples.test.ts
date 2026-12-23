import { EXAMPLES_QUERY, fetchStrategyExamples } from "./strategyExamples";
import { authenticatedFetch } from "./authenticatedFetch";

jest.mock("./authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));
jest.mock("../lib/tenantRequest", () => ({ getActiveTenantId: () => "tenant-1" }));

const fetchMock = authenticatedFetch as jest.Mock;
const answer = (body: unknown, ok = true, status = 200) =>
  ({ ok, status, statusText: "", headers: new Headers(), json: async () => body }) as unknown as Response;

const doc = { kind: "sigmarail.strategy", version: 3, name: "SPY buy and hold" };

describe("the served examples", () => {
  beforeEach(() => fetchMock.mockReset());

  it("asks the same question the SigmaRail MCP tool asks, for the active tenant", async () => {
    fetchMock.mockResolvedValue(answer({ data: { sigmarailStrategyExamples: { examples: [] } } }));
    await fetchStrategyExamples();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [path, init] = fetchMock.mock.calls[0];
    expect(path).toBe("/api/graphql/");
    expect(JSON.parse(init.body)).toEqual({ query: EXAMPLES_QUERY, variables: { tenantId: "tenant-1" } });
    expect(EXAMPLES_QUERY).toBe(
      "query GetSigmaRailStrategyExamples($tenantId: ID!) {\n  sigmarailStrategyExamples(tenantId: $tenantId)\n}",
    );
  });

  it("returns each example as served, in the served order", async () => {
    const served = [
      { id: "spy-buy-and-hold", name: "SPY buy and hold", description: "Buys the SPY ETF.", document: doc },
      { id: "new-one", name: "New one", description: "Something new.", document: { ...doc, name: "New one" } },
    ];
    fetchMock.mockResolvedValue(answer({ data: { sigmarailStrategyExamples: { examples: served } } }));
    await expect(fetchStrategyExamples()).resolves.toEqual(served);
  });

  it("fails when the answer has no list of examples, instead of reading as none", async () => {
    fetchMock.mockResolvedValue(answer({ data: { sigmarailStrategyExamples: null } }));
    await expect(fetchStrategyExamples()).rejects.toThrow("The examples were not in the answer");
  });

  it("leaves out an entry that is not a version 3 strategy with a name", async () => {
    const good = { id: "a", name: "A", description: "First.", document: doc };
    fetchMock.mockResolvedValue(
      answer({ data: { sigmarailStrategyExamples: { examples: [good, { id: "b", name: "B", description: "", document: { version: 2 } }, { id: "c" }] } } }),
    );
    await expect(fetchStrategyExamples()).resolves.toEqual([good]);
  });

  it("fails on a GraphQL error", async () => {
    fetchMock.mockResolvedValue(answer({ errors: [{ message: "Not allowed" }] }));
    await expect(fetchStrategyExamples()).rejects.toThrow("Not allowed");
  });
});
