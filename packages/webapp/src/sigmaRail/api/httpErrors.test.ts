import { errorText } from "../components/RequestState";
import {
  ApiError,
  failedResponse,
  isServerUnavailable,
  plainText,
  READ_REFUSAL_FALLBACK,
  readResponse,
  REFUSAL_FALLBACK,
  refusalOf,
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

describe("refusalOf: a refusal is an answer with a served code (#1000, ADR 0103 rule 5)", () => {
  it("returns the served sentence, next step and code of a coded 4xx", () => {
    const error = new ApiError("ignored", 409, { code: "stale_hash", message: "Someone saved a newer version.", next: "Reopen the strategy." });
    expect(refusalOf(error)).toEqual({ message: "Someone saved a newer version.", next: "Reopen the strategy.", code: "stale_hash" });
  });

  it("reads detail when the answer has no message", () => {
    expect(refusalOf(new ApiError("x", 400, { code: "invalid_universe_query", detail: "The screen has no filter." }))).toEqual({
      message: "The screen has no filter.", code: "invalid_universe_query",
    });
  });

  it("shows the served sentence as served, without the developer-text filter", () => {
    const said = "The data at http://example.org isn't loaded yet.";
    expect(refusalOf(new ApiError("x", 422, { code: "not_loaded", message: said }))?.message).toBe(said);
  });

  it("treats an unknown code as a refusal too", () => {
    expect(refusalOf(new ApiError("x", 403, { code: "some_new_code", message: "No." }))).toEqual({ message: "No.", code: "some_new_code" });
  });

  it("gives the fallback for a coded refusal with no sentence: the read one by default, or the caller's", () => {
    const error = new ApiError("x", 409, { code: "job_not_done" });
    expect(refusalOf(error)).toEqual({ message: READ_REFUSAL_FALLBACK, code: "job_not_done" });
    expect(refusalOf(error, REFUSAL_FALLBACK)).toEqual({ message: REFUSAL_FALLBACK, code: "job_not_done" });
    expect(READ_REFUSAL_FALLBACK).toBe("The server refused this request.");
    expect(REFUSAL_FALLBACK).toBe("The server refused this request. Nothing was changed.");
  });

  it("is a failure, not a refusal, with no code, a 5xx, no answer, or a plain error", () => {
    expect(refusalOf(new ApiError("Your session has ended. Sign in again.", 401, { detail: "Your session has ended." }))).toBeNull();
    expect(refusalOf(new ApiError("x", 500, { code: "internal", message: "Boom." }))).toBeNull();
    expect(refusalOf(new ApiError("x", 0, null))).toBeNull();
    expect(refusalOf(new Error("Failed to fetch"))).toBeNull();
    expect(refusalOf(null)).toBeNull();
  });
});

describe("errorText says the status sentence for a server failure (#1000, Architect on 94cbbc56)", () => {
  it("uses the plain sentence for a 5xx or no answer, never the response's reason phrase", () => {
    expect(errorText(new ApiError("Gateway Timeout", 504, null), "")).toBe(SERVER_TIMEOUT);
    expect(errorText(new ApiError("Bad Gateway", 502, null), "")).toBe("The server isn't available right now.");
    expect(errorText(new ApiError("Internal Server Error", 500, null), "")).toBe("The server ran into a problem.");
    expect(errorText(new ApiError("Failed to fetch", 0, null), "")).toBe("Couldn't reach the server. Check your connection.");
  });

  it("keeps a 4xx answer's own sentence, which the server wrote for the person", () => {
    expect(errorText(new ApiError("This strategy has no Universe query yet.", 400, null), "")).toBe("This strategy has no Universe query yet.");
  });
});
