import { useEffect, useState } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { ApiError, plainText, SERVER_UNREADABLE, statusSentence } from "../api/httpErrors";

/** After this long a pending request says what it is waiting for (issue #418). */
export const SLOW_REQUEST_MS = 3_000;

/** True once `active` has stayed true for `ms`; false again as soon as it stops. */
export function useSlowPending(active: boolean, ms: number = SLOW_REQUEST_MS): boolean {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!active) {
      setSlow(false);
      return;
    }
    const timer = window.setTimeout(() => setSlow(true), ms);
    return () => window.clearTimeout(timer);
  }, [active, ms]);
  return slow;
}

/**
 * Short, plain text for an error of unknown shape. Text written for developers (markup, URLs,
 * ports, server names) is replaced by a plain sentence (issue #470), and a server failure always
 * reads as its status sentence (#1000).
 */
export function errorText(error: unknown, fallback: string): string {
  // A server failure or no answer: the plain status sentence, never the response's reason phrase.
  if (error instanceof ApiError && (error.status === 0 || error.status >= 500)) return statusSentence(error.status);
  const raw = error instanceof Error ? error.message : typeof error === "string" ? error : "";
  if (!raw) return fallback;
  return plainText(raw) ?? (error instanceof ApiError ? statusSentence(error.status) : SERVER_UNREADABLE);
}

/**
 * A page-wide problem, said plainly, with a Retry and a way to close it (issue #470). Closing
 * hides this message only: a different one shows again.
 */
export function ErrorBanner({
  message,
  onRetry,
  retrying = false,
  testId,
}: {
  message: string;
  onRetry?: () => void;
  retrying?: boolean;
  testId?: string;
}) {
  const [closed, setClosed] = useState<string | null>(null);
  if (closed === message) return null;
  return (
    <div
      role="alert"
      data-testid={testId}
      className="flex flex-wrap items-center gap-2 border-b border-danger/30 bg-danger-soft px-4 py-1.5 text-[12px] text-danger"
    >
      <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{message}</span>
      {onRetry ? (
        <Button type="button" size="sm" variant="outline" onClick={onRetry} disabled={retrying}>
          {retrying ? "Retrying…" : "Retry"}
        </Button>
      ) : null}
      <Button type="button" size="sm" variant="ghost" aria-label="Close this message" onClick={() => setClosed(message)}>
        ×
      </Button>
    </div>
  );
}
