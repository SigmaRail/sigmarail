import { errorText } from "../components/RequestState";
import {
  ApiError,
  failedResponse,
  isServerUnavailable,
  plainText,
  readResponse,
  retryOnceUnlessUnavailable,
  SERVER_TIMEOUT,
  SERVER_UNREADABLE,
} from "./httpErrors";

const GATEWAY_HTML =
  "<html> <head><title>504 Gateway Time-out</title></head> <body><center><h1>504 Gateway Time-out</h1></center><hr><center>nginx</center></body></html>";

const INTERNALS = /Invalid JSON|<html|nginx|Django|:8001|https?:\/\//i;

describe("plain API errors (issue #470)", () => {
  it("turns a gateway timeout's HTML page into a plain sentence", async () => {
    const res = new Response(GATEWAY_HTML, { status: 504, statusText: "Gateway Time-out" });
    const error = await readResponse(res).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(504);
    expect((error as ApiError).message).toBe(SERVER_TIMEOUT);
    expect((error as ApiError).message).not.toMatch(INTERNALS);
  });

  it("says an unreadable OK answer plainly", async () => {
    const error = await readResponse(new Response("<html>login</html>", { status: 200 })).catch((e: unknown) => e);
    expect((error as ApiError).message).toBe(SERVER_UNREADABLE);
  });

  it("keeps a 4xx detail written for the person, and its body", () => {
    const res = new Response(null, { status: 409 });
    const error = failedResponse(res, { code: "conflict", detail: "Someone else saved first." });
    expect(error.message).toBe("Someone else saved first.");
    expect(error.code).toBe("conflict");
  });

  it("never passes on a 5xx detail, which may carry internals", () => {
    const error = failedResponse(new Response(null, { status: 500 }), { detail: "KeyError at /api/x" });
    expect(error.message).toBe("The server ran into a problem.");
  });

  it("drops a 4xx detail that carries internals", () => {
    const error = failedResponse(new Response(null, { status: 400 }), { detail: "Is Django running on :8001?" });
    expect(error.message).toBe("The request was refused.");
  });

  it("recognises text written for developers", () => {
    expect(plainText(`Invalid JSON from https://studio/api/backtests/specs (504): ${GATEWAY_HTML}`)).toBeNull();
    expect(plainText("Request failed 502: bad gateway")).toBeNull();
    expect(plainText("Is Django running on :8001?")).toBeNull();
    expect(plainText("Saved at 10:30.")).toBe("Saved at 10:30.");
    expect(plainText("Range 2020:2024 has no trading days.")).toBe("Range 2020:2024 has no trading days.");
    expect(plainText("Use <field> >= <number>.")).toBe("Use <field> >= <number>.");
    expect(plainText("Strategy name is required.")).toBe("Strategy name is required.");
  });

  it("shows a plain sentence even for an old-style raw error", () => {
    const text = errorText(new Error(`Invalid JSON from /api/backtests/specs (504): ${GATEWAY_HTML}`), "Failed");
    expect(text).toBe(SERVER_UNREADABLE);
    expect(errorText(new ApiError("<html>", 504, null), "Failed")).toBe(SERVER_TIMEOUT);
    expect(errorText(new Error("Strategy name is required."), "Failed")).toBe("Strategy name is required.");
  });

  it("doesn't retry quietly when the server is slow or down", () => {
    expect(isServerUnavailable(new ApiError(SERVER_TIMEOUT, 504, null))).toBe(true);
    expect(retryOnceUnlessUnavailable(0, new ApiError(SERVER_TIMEOUT, 504, null))).toBe(false);
    expect(retryOnceUnlessUnavailable(0, new ApiError("x", 0, null))).toBe(false);
    expect(retryOnceUnlessUnavailable(0, new Error("glitch"))).toBe(true);
    expect(retryOnceUnlessUnavailable(1, new Error("glitch"))).toBe(false);
  });
});
