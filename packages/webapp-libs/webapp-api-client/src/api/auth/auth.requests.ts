import { client } from '../client';
import { apiURLs } from '../helpers';
import { LogoutApiResponseData } from './auth.types';
import { storeAuthTokens } from './auth.utils';

export const AUTH_URL = apiURLs('/auth/', {
  REFRESH_TOKEN: '/token-refresh/',
  LOGOUT: '/logout/',
  ME: '/me/',
  UPDATE_PROFILE: '/me/',
  UPDATE_AVATAR: '/me/',
});

interface RefreshTokenResponse {
  access?: string;
  refresh?: string;
}

const readStoredRefresh = (): string | null => {
  try {
    return localStorage.getItem('refresh_token');
  } catch {
    // Ignore storage errors
    return null;
  }
};

const REFRESH_LOCK = 'auth-token-refresh';
/**
 * How long a refresh may wait for another tab's lock, and how long its request may take. A frozen
 * tab holding the lock, or a refresh that never answers, then fails instead of hanging every
 * request behind it; with no answer from the server it is not a refused session (#874).
 */
export const REFRESH_TIMEOUT_MS = 30_000;

const timeoutSignal = (ms: number): AbortSignal | undefined =>
  typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function' ? AbortSignal.timeout(ms) : undefined;

let inFlight: Promise<RefreshTokenResponse | undefined> | null = null;

/**
 * Refresh the access token, once at a time (#856). The backend rotates refresh tokens and
 * blacklists the old one, so two refreshes sent with the same token race: the second is refused
 * and the app logs out. Callers in this tab (the axios interceptor and Apollo's refresh link)
 * share one request, and a Web Lock serializes tabs; a caller that waited on another tab's
 * refresh finds the stored token already rotated and uses it rather than sending the spent one.
 */
export const refreshToken = (): Promise<RefreshTokenResponse | undefined> => {
  if (inFlight) return inFlight;
  const seen = readStoredRefresh();
  const run = () => refreshOnce(seen);
  const locks = typeof navigator !== 'undefined' ? navigator.locks : undefined;
  const request = (
    locks ? locks.request(REFRESH_LOCK, { signal: timeoutSignal(REFRESH_TIMEOUT_MS) }, run) : run()
  ) as Promise<RefreshTokenResponse | undefined>;
  const shared = request.finally(() => {
    inFlight = null;
  });
  inFlight = shared;
  return shared;
};

const refreshOnce = async (seen: string | null): Promise<RefreshTokenResponse | undefined> => {
  // For Safari/mobile: pass refresh token from localStorage in request body
  // because Safari blocks third-party cookies (ITP)
  // Backend accepts refresh token from either cookie or request body
  const refreshTokenValue = readStoredRefresh();
  // Another tab refreshed while this one waited: its tokens are already stored.
  if (seen && refreshTokenValue && refreshTokenValue !== seen) return undefined;

  const res = await client.post<RefreshTokenResponse>(
    AUTH_URL.REFRESH_TOKEN,
    refreshTokenValue ? { refresh: refreshTokenValue } : undefined,
    { timeout: REFRESH_TIMEOUT_MS }
  );

  if (res.data?.access) {
    storeAuthTokens(res.data.access, res.data.refresh);
  }

  return res.data;
};

export const logout = async () => {
  // For Safari/mobile: pass refresh token from localStorage in request body
  // because Safari blocks third-party cookies (ITP)
  // Backend accepts refresh token from either cookie or request body
  let refreshTokenValue: string | null = null;
  try {
    refreshTokenValue = localStorage.getItem('refresh_token');
  } catch {
    // Ignore storage errors
  }
  
  const res = await client.post<LogoutApiResponseData>(
    AUTH_URL.LOGOUT,
    refreshTokenValue ? { refresh: refreshTokenValue } : undefined
  );
  return res.data;
};

/**
 * Whether a failed refresh was the server refusing the session (#874). Only an answer from the
 * server does that: a 401 (or another 4xx but a timeout or rate limit) means the refresh token is
 * no good. No answer, a timeout, or a 5xx means the backend is restarting or unreachable, and the
 * session is still good once it is back.
 */
export const refreshRefusedSession = (error: unknown): boolean => {
  const status = (error as { response?: { status?: number } } | null)?.response?.status;
  if (status == null) return false;
  return status >= 400 && status < 500 && status !== 408 && status !== 429;
};

/** Waits between refresh attempts while the backend is away: about a minute in all (#874). */
export const REFRESH_RETRY_DELAYS_MS = [1_000, 2_000, 4_000, 8_000, 15_000, 15_000, 15_000];

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Refresh the access token, waiting out a backend restart (#874). A refused refresh rejects at
 * once; one that gets no answer or a 5xx is tried again after each delay. If the backend is still
 * away after the last, it rejects with that error, and `refreshRefusedSession` says it is not a
 * reason to sign out.
 */
export const refreshTokenWhenReachable = async (
  delays: readonly number[] = REFRESH_RETRY_DELAYS_MS,
  wait: (ms: number) => Promise<unknown> = sleep
): Promise<RefreshTokenResponse | undefined> => {
  for (let attempt = 0; ; attempt++) {
    try {
      return await refreshToken();
    } catch (error) {
      if (refreshRefusedSession(error) || attempt >= delays.length) throw error;
      await wait(delays[attempt]);
    }
  }
};
