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
  const request = (locks ? locks.request(REFRESH_LOCK, run) : run()) as Promise<RefreshTokenResponse | undefined>;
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
    refreshTokenValue ? { refresh: refreshTokenValue } : undefined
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
