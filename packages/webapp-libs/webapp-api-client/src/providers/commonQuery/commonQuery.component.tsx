import { useQuery } from '@apollo/client/react';
import { setUserId } from '@sb/webapp-core/services/analytics';
import { PropsWithChildren, useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { auth } from '../../api';
import { extractGraphQLErrors } from '../../api/apolloError.types';
import { CurrentUserType } from '../../graphql';
import commonDataContext from './commonQuery.context';
import { commonQueryCurrentUserQuery } from './commonQuery.graphql';

/**
 *
 * @param children
 * @constructor
 *
 * @category Component
 */
/** How often the current user is asked for again while the server can't be reached. */
export const UNREACHABLE_RETRY_MS = 3000;
/** After this long with no answer, the page says it is waiting instead of staying blank. */
export const SLOW_ANSWER_MS = 2000;

function WaitingForServer({ text }: { text: string }) {
  return (
    <div
      role="status"
      data-testid="server-unreachable"
      style={{ display: 'flex', minHeight: '100vh', alignItems: 'center', justifyContent: 'center', padding: 24 }}
    >
      <p style={{ maxWidth: 420, textAlign: 'center', fontSize: 14 }}>{text}</p>
    </div>
  );
}

type CurrentUserFailure = 'auth' | 'unreachable' | 'other';

function httpStatus(error: any): number | null {
  const status =
    error?.statusCode ??
    error?.status ??
    error?.response?.status ??
    error?.networkError?.statusCode ??
    error?.networkError?.response?.status ??
    error?.cause?.statusCode ??
    error?.cause?.response?.status;
  return typeof status === 'number' ? status : null;
}

/**
 * Why the current user couldn't be read (#874 review):
 * - `auth`: the session was refused, by the same rule a token refresh uses (any 4xx but 408 and 429,
 *   or an UNAUTHENTICATED GraphQL error), so the page never says "you are still signed in" for it;
 * - `unreachable`: no answer, a 5xx, 408 or 429, and no GraphQL error: worth waiting for;
 * - `other`: the server answered with an error (a resolver error after a deploy): waiting won't help.
 */
export function currentUserFailure(error: unknown): CurrentUserFailure {
  const e = error as any;
  const graphQLErrors = extractGraphQLErrors(e) ?? [];
  const status = httpStatus(e);
  const message = String(e?.message ?? '');
  if (
    graphQLErrors.some((g) => g.extensions?.['code'] === 'UNAUTHENTICATED') ||
    message.includes('Unauthorized') ||
    (status != null && auth.refreshRefusedSession({ response: { status } })) ||
    (status == null && /status code 4\d\d/.test(message) && !/status code (408|429)/.test(message))
  ) {
    return 'auth';
  }
  if (graphQLErrors.length === 0 && (status == null || status >= 500 || status === 408 || status === 429)) {
    return 'unreachable';
  }
  return 'other';
}

function clearStoredTokens() {
  try {
    localStorage.removeItem('token');
    localStorage.removeItem('refresh_token');
  } catch {
    // Ignore storage errors
  }
}

export const CommonQuery = ({ children }: PropsWithChildren) => {
  const { loading, data, error, refetch } = useQuery(commonQueryCurrentUserQuery, { nextFetchPolicy: 'network-only' });
  const redirectAttempted = useRef(false);

  const reload = useCallback(async () => {
    try {
      await refetch();
    } catch (error) {
      // Ignore AbortError - this happens when the component unmounts during refetch
      // which is expected behavior during navigation/login flows
      if (error instanceof Error && error.name === 'AbortError') {
        return;
      }
      throw error;
    }
  }, [refetch]);

  const value = useMemo(() => ({ data: data || null, reload }), [data, reload]);

  const userId = (data?.currentUser as CurrentUserType)?.id;

  useEffect(() => {
    userId && setUserId(userId);
  }, [userId]);

  // Handle authentication errors - if we get an error and no data, the session likely expired
  // The refreshTokenLink should have already attempted to refresh and redirected if failed
  // This is a fallback to prevent blank pages if the redirect didn't happen
  useEffect(() => {
    if (error && !data && !loading && !redirectAttempted.current) {
      if (currentUserFailure(error) === 'auth') {
        redirectAttempted.current = true;
        // Stale tokens go, on the login page too, so nothing keeps trying them (#874 review).
        clearStoredTokens();

        // Extract locale from current pathname
        const pathname = window.location.pathname;
        const localeMatch = pathname.match(/^\/([a-z]{2})\//);
        const locale = localeMatch ? localeMatch[1] : 'en';
        
        // Preserve current URL as redirect parameter (include pathname and search params)
        const currentUrl = pathname + window.location.search;
        const redirectParam = encodeURIComponent(currentUrl);
        const loginPath = `/${locale}/auth/login?redirect=${redirectParam}`;

        // Only redirect if not already on login page
        if (!pathname.includes('/auth/login')) {
          window.location.replace(loginPath);
        }
      }
    }
  }, [error, data, loading]);

  // A server that can't be reached (a restart, a 5xx from the proxy) is not a signed-out user:
  // rendering the app with no user would send every guarded page to the login (#874). Wait,
  // asking again, until the server answers.
  const failure = error && !data ? currentUserFailure(error) : null;
  const unreachable = failure === 'unreachable';
  useEffect(() => {
    if (!unreachable) return;
    const timer = setInterval(() => {
      refetch().catch(() => undefined);
    }, UNREACHABLE_RETRY_MS);
    return () => clearInterval(timer);
  }, [unreachable, refetch]);

  // The first answer can take half a minute while the server restarts and requests are retried:
  // say so instead of an empty page (#874 live check).
  const [slow, setSlow] = useState(false);
  const waiting = loading && !data;
  useEffect(() => {
    if (!waiting) {
      setSlow(false);
      return;
    }
    const timer = setTimeout(() => setSlow(true), SLOW_ANSWER_MS);
    return () => clearTimeout(timer);
  }, [waiting]);

  if (unreachable) {
    return (
      <WaitingForServer text="SigmaRail can't reach its server right now, probably because it is restarting. You are still signed in; this page opens by itself once the server answers." />
    );
  }
  if (failure === 'other') {
    return (
      <div
        role="alert"
        data-testid="server-error"
        style={{ display: 'flex', minHeight: '100vh', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 12, padding: 24 }}
      >
        <p style={{ maxWidth: 420, textAlign: 'center', fontSize: 14 }}>
          SigmaRail's server answered with an error, so this page can't open: {error?.message}
        </p>
        <button type="button" onClick={() => reload().catch(() => undefined)} style={{ fontSize: 14, textDecoration: 'underline' }}>
          Try again
        </button>
      </div>
    );
  }
  if (waiting && slow) {
    return (
      <WaitingForServer text="Waiting for SigmaRail's server to answer; it may be restarting. This page opens by itself once it does." />
    );
  }

  // Show loading state while fetching
  if (loading) {
    return null;
  }

  // If we have an error but no data, render children with null data
  // This allows the app to render (potentially showing login page or error state)
  // instead of showing a blank page forever
  if (error && !data) {
    // While redirecting after an auth error, provide empty context to prevent a blank page
    const emptyValue = { data: null, reload };
    return <commonDataContext.Provider value={emptyValue}>{children}</commonDataContext.Provider>;
  }

  if (!data) {
    return null;
  }

  return <commonDataContext.Provider value={value}>{children}</commonDataContext.Provider>;
};
