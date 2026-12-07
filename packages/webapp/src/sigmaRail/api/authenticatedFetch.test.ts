import { apiClient } from "@sb/webapp-api-client/api";
import { authenticatedFetch } from "./authenticatedFetch";
import { setActiveTenantId } from "../lib/tenantRequest";

jest.mock("@sb/webapp-api-client/api", () => ({
  apiClient: { request: jest.fn() },
}));

const requestMock = jest.mocked(apiClient.request);

describe("authenticatedFetch", () => {
  beforeEach(() => {
    requestMock.mockReset();
    setActiveTenantId("tenant-global-id");
  });

  it("uses the AppTension client while preserving SigmaRail wire-case JSON", async () => {
    const payload = '{"SigmaRail":{"DataSources":[{"overall_score":1}]}}';
    requestMock.mockResolvedValue({
      data: payload,
      status: 200,
      statusText: "OK",
      headers: { "content-type": "application/json" },
    } as never);

    const response = await authenticatedFetch("/api/backtests/specs", {
      method: "POST",
      body: payload,
    });

    expect(requestMock).toHaveBeenCalledTimes(1);
    const config = requestMock.mock.calls[0]?.[0];
    expect(config?.url).toBe("/api/backtests/specs");
    expect(config?.method).toBe("POST");
    expect(config?.headers).toMatchObject({ "x-tenant-id": "tenant-global-id" });
    const requestTransformers = config?.transformRequest as Array<(data: unknown) => unknown> | undefined;
    const responseTransformers = config?.transformResponse as Array<(data: unknown) => unknown> | undefined;
    expect(requestTransformers?.[0](payload)).toBe(payload);
    expect(responseTransformers?.[0](payload)).toBe(payload);
    expect(await response.text()).toBe(payload);
  });

  it("returns error responses to existing Fetch-style handlers", async () => {
    requestMock.mockRejectedValue({
      response: {
        data: '{"detail":"Authentication credentials were not provided."}',
        status: 401,
        statusText: "Unauthorized",
        headers: { "content-type": "application/json" },
      },
    });

    const response = await authenticatedFetch("/api/screens/preview-ir");

    expect(response.status).toBe(401);
    await expect(response.json()).resolves.toEqual({
      detail: "Authentication credentials were not provided.",
    });
  });

  it("turns a request with no response into a plain error (issue #470)", async () => {
    requestMock.mockRejectedValue(Object.assign(new Error("Network Error"), { code: "ERR_NETWORK", isAxiosError: true }));
    await expect(authenticatedFetch("/api/x")).rejects.toMatchObject({
      name: "ApiError",
      status: 0,
      message: "Couldn't reach the server. Check your connection.",
    });
    requestMock.mockRejectedValue(Object.assign(new Error("timeout of 60000ms exceeded"), { code: "ECONNABORTED", isAxiosError: true }));
    await expect(authenticatedFetch("/api/x")).rejects.toMatchObject({ status: 408, message: "The server took too long to answer." });
  });

  it("passes on an error that isn't a failed request", async () => {
    const bug = new TypeError("boom");
    requestMock.mockRejectedValue(bug);
    await expect(authenticatedFetch("/api/x")).rejects.toBe(bug);
  });

  it("passes a cancelled request on untouched", async () => {
    const cancelled = Object.assign(new Error("canceled"), { code: "ERR_CANCELED" });
    requestMock.mockRejectedValue(cancelled);
    await expect(authenticatedFetch("/api/x")).rejects.toBe(cancelled);
  });
});
