/**
 * Plain errors for Studio's API calls (issue #470).
 *
 * A failed or unreadable response becomes an `ApiError` whose message is a sentence a person
 * can act on. Response bodies that are not JSON (a gateway's HTML page, a stack trace) never
 * reach the message, and neither do URLs, ports or server names.
 */

/** A failed API call. `body` is the parsed error response, e.g. `{code, detail, current_hash}`. */
export class ApiError extends Error {
  /** The HTTP status; 0 when the server could not be reached at all. */
  readonly status: number;
  readonly body: Record<string, unknown> | null;

  constructor(message: string, status: number, body: Record<string, unknown> | null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }

  get code(): string | undefined {
    const code = this.body?.code;
    return typeof code === "string" ? code : undefined;
  }
}

export const SERVER_TIMEOUT = "The server took too long to answer.";
export const SERVER_UNAVAILABLE = "The server isn't available right now.";
export const SERVER_UNREACHABLE = "Couldn't reach the server. Check your connection.";
export const SERVER_FAILED = "The server ran into a problem.";
export const SERVER_UNREADABLE = "The server sent an answer Studio couldn't read.";

/** A sentence for an HTTP status, used when the response itself has nothing plain to say. */
export function statusSentence(status: number): string {
  if (status === 0) return SERVER_UNREACHABLE;
  if (status === 504 || status === 408) return SERVER_TIMEOUT;
  if (status === 502 || status === 503) return SERVER_UNAVAILABLE;
  if (status >= 500) return SERVER_FAILED;
  if (status === 401) return "Your session has ended. Sign in again.";
  if (status === 403) return "You don't have access to this.";
  if (status === 404) return "Not found.";
  if (status === 409) return "Someone else changed this first.";
  if (status === 429) return "Too many requests. Wait a moment and try again.";
  return "The request was refused.";
}

/** Said for a refused action that came without the server's sentence (ADR 0103 rule 5). */
export const REFUSAL_FALLBACK = "The server refused this request. Nothing was changed.";
/** Said for a refused read that came without the server's sentence: a read changes nothing. */
export const READ_REFUSAL_FALLBACK = "The server refused this request.";

/** A refusal: the server's own sentence, its next step and its code (ADR 0103). */
export type Refusal = { message: string; next?: string; code?: string };

/**
 * The refusal in an error, or null when the error is a failure (#1000). A refusal is a 4xx
 * answer that carries a served `code`, whatever the code is; its sentence and next step are
 * shown as served, without `plainText` (ADR 0103 rule 5). No answer, a 5xx, or a 4xx with no
 * code is a failure, which Studio words itself.
 */
export function refusalOf(error: unknown, fallback: string = READ_REFUSAL_FALLBACK): Refusal | null {
  if (!(error instanceof ApiError) || error.status < 400 || error.status >= 500) return null;
  const code = error.code;
  if (!code) return null;
  const body = error.body ?? {};
  const said = [body.message, body.detail].find((v): v is string => typeof v === "string" && v.trim() !== "");
  const next = typeof body.next === "string" && body.next.trim() ? body.next.trim() : undefined;
  return { message: said?.trim() ?? fallback, ...(next ? { next } : {}), code };
}

/**
 * True when the server refused a request because its query doesn't compile. Its code is in the
 * answer's `diagnostics`: on the error itself for a GraphQL refusal, in the body for an HTTP one.
 */
export function isNotCompilable(error: unknown): boolean {
  const diagnostics =
    error instanceof ApiError ? error.body?.diagnostics : (error as { diagnostics?: unknown } | null | undefined)?.diagnostics;
  return Array.isArray(diagnostics) && diagnostics.some((d: { code?: unknown } | null) => d?.code === "not_compilable");
}

/** True for the server being slow or down: worth Try again, not a silent automatic one. */
export function isServerUnavailable(error: unknown): boolean {
  return error instanceof ApiError && [0, 408, 502, 503, 504].includes(error.status);
}

/** Read a JSON body; an unreadable one becomes a plain `ApiError` for the response's status. */
export async function readJson(res: Response): Promise<unknown> {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    throw new ApiError(res.ok ? SERVER_UNREADABLE : statusSentence(res.status), res.status, null);
  }
}

/**
 * The error for a response that isn't OK. A 4xx response's own `detail` or `error` is kept,
 * since the server wrote it for the person; a 5xx always gets the plain status sentence.
 */
export function failedResponse(res: Response, raw: unknown): ApiError {
  const body = raw && typeof raw === "object" && !Array.isArray(raw) ? (raw as Record<string, unknown>) : null;
  const said = body ? (body.detail ?? body.error) : undefined;
  const detail = typeof said === "string" ? plainText(said) : null;
  const message = res.status < 500 && detail ? detail : statusSentence(res.status);
  return new ApiError(message, res.status, body);
}

/** Read a response, throwing a plain `ApiError` unless it is OK. */
export async function readResponse(res: Response): Promise<unknown> {
  const raw = await readJson(res);
  if (!res.ok) throw failedResponse(res, raw);
  return raw;
}

/** Markers of text written for developers, not people: markup, URLs, ports, server internals. */
const INTERNALS =
  /<\s*(?:!doctype|\/?\s*(?:html|head|body|title|center|h1|hr|pre|div|span|p)\b)|https?:\/\/|\blocalhost\b|127\.0\.0\.1|\bport \d+|\bon :\d+|\bDjango\b|\bnginx\b|Invalid JSON|Traceback \(most recent|Request failed \d{3}/i;

/** `text` when it reads as a sentence for a person; null when it carries server internals. */
export function plainText(text: string): string | null {
  const trimmed = text.trim();
  if (!trimmed || INTERNALS.test(trimmed)) return null;
  return trimmed;
}

/**
 * React Query's retry rule: one quiet retry for a passing glitch, none when the server is slow
 * or down, so a gateway timeout reaches the person with Try again at once instead of after a
 * second full timeout.
 */
export function retryOnceUnlessUnavailable(failureCount: number, error: unknown): boolean {
  return failureCount < 1 && !isServerUnavailable(error);
}
