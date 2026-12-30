import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { authenticatedFetch } from "../api/authenticatedFetch";
import { setActiveTenantId } from "../lib/tenantRequest";
import { useAccounts } from "./useAccounts";

// Only the network is mocked: the query, its mapping and the hook's states are the real ones.
jest.mock("../api/authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));
const fetchMock = jest.mocked(authenticatedFetch);

const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const served = (sigmarailAccounts: unknown) => reply({ data: { sigmarailAccounts } });

function read() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  return renderHook(() => useAccounts(), { wrapper });
}

const ONE = {
  refusal: null,
  syncedAt: "2026-12-29T19:45:02Z",
  pricedOn: "2026-12-28",
  accounts: [
    {
      accountId: "0a1b2c",
      name: "Made-up account",
      broker: "Made-up broker",
      paper: false,
      cash: 250.5,
      sessions: [
        { date: "2026-12-24", value: 1000, netDeposits: 0, spyClose: 100, supported: true },
        { date: "2026-12-28", value: 1210, netDeposits: null, spyClose: null, supported: false },
      ],
      holdings: [
        { symbol: "AAA", value: 600, today: 0.01, cost: 500, boughtOn: null, spyCloseAtBuy: null, yearlyDividends: null, deploymentId: null },
        { symbol: null, value: null, today: null, cost: null, boughtOn: null, spyCloseAtBuy: null, yearlyDividends: null, deploymentId: null },
      ],
    },
  ],
};

beforeEach(() => {
  fetchMock.mockReset();
  setActiveTenantId("tenant-1");
});

describe("reading the stored accounts (issue 1659)", () => {
  it("is loading until the answer comes, then gives the accounts as served: unknown stays null, never 0", async () => {
    fetchMock.mockResolvedValue(served(ONE));
    const { result } = read();
    expect(result.current).toMatchObject({ state: "loading", accounts: [], synced_at: null, priced_on: null, refusal: null });
    await waitFor(() => expect(result.current.state).toBe("ready"));
    expect(result.current).toMatchObject({ refusal: null, synced_at: "2026-12-29T19:45:02Z", priced_on: "2026-12-28" });
    expect(result.current.accounts).toEqual([
      {
        account_id: "0a1b2c",
        name: "Made-up account",
        broker: "Made-up broker",
        paper: false,
        cash: 250.5,
        sessions: [
          { date: "2026-12-24", value: 1000, net_deposits: 0, spy_close: 100, supported: true },
          { date: "2026-12-28", value: 1210, net_deposits: null, spy_close: null, supported: false },
        ],
        holdings: [
          { symbol: "AAA", value: 600, today: 0.01, cost: 500, bought_on: null, spy_close_at_buy: null, yearly_dividends: null },
          { symbol: null, value: null, today: null, cost: null, bought_on: null, spy_close_at_buy: null, yearly_dividends: null },
        ],
      },
    ]);
  });

  it("asks once, for the active workspace, with no account named in the address", async () => {
    fetchMock.mockResolvedValue(served(ONE));
    const { result } = read();
    await waitFor(() => expect(result.current.state).toBe("ready"));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, request] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/graphql/");
    const body = JSON.parse(String(request!.body));
    expect(body.variables).toEqual({ tenantId: "tenant-1" });
    expect(body.query).toContain("sigmarailAccounts(tenantId: $tenantId)");
    // An account's holdings are asked for with nothing of a deployment.
    expect(body.query).toContain("holdings { symbol value today cost boughtOn spyCloseAtBuy yearlyDividends }");
  });

  it("none stored is ready with no account, and is not a failure", async () => {
    fetchMock.mockResolvedValue(served({ refusal: null, syncedAt: null, pricedOn: null, accounts: [] }));
    const { result } = read();
    await waitFor(() => expect(result.current.state).toBe("ready"));
    expect(result.current).toMatchObject({ accounts: [], synced_at: null, priced_on: null });
  });

  it("a refusal gives the server's sentence and no account, count or time", async () => {
    const refusal = "Only the owner of the workspace that these accounts belong to can see them.";
    fetchMock.mockResolvedValue(served({ refusal, syncedAt: null, pricedOn: null, accounts: null }));
    const { result } = read();
    await waitFor(() => expect(result.current.state).toBe("refused"));
    expect(result.current).toMatchObject({ refusal, accounts: [], synced_at: null, priced_on: null });
  });

  it("a failed read, an error in the answer and an answer with nothing in it are each failed, never no account", async () => {
    for (const answer of [() => Promise.reject(new Error("offline")), async () => reply({ errors: [{ message: "Couldn't load the accounts." }] }), async () => served(null)]) {
      fetchMock.mockReset();
      fetchMock.mockImplementation(answer as never);
      const { result, unmount } = read();
      await waitFor(() => expect(result.current.state).toBe("failed"));
      expect(result.current).toMatchObject({ accounts: [], refusal: null, synced_at: null });
      unmount();
    }
  });

  it("a retry after a failed read reads again", async () => {
    fetchMock.mockRejectedValueOnce(new Error("offline"));
    fetchMock.mockResolvedValue(served(ONE));
    const { result } = read();
    await waitFor(() => expect(result.current.state).toBe("failed"));
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.state).toBe("ready"));
    expect(result.current.accounts.map((account) => account.name)).toEqual(["Made-up account"]);
  });
});
