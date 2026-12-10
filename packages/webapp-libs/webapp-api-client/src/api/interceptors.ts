import axios, { AxiosError, AxiosRequestConfig, AxiosResponse } from 'axios';
import { StatusCodes } from 'http-status-codes';

import { Emitter } from '../utils/eventEmitter';
import { AUTH_URL, refreshRefusedSession, refreshTokenWhenReachable } from './auth';
import { ApiClientEvents, PendingRequest } from './types';

let pendingRequests: PendingRequest[] = [];

function delayRequest(request?: AxiosRequestConfig, error?: unknown) {
  return new Promise((resolve, reject) => {
    pendingRequests.push({
      request,
      error,
      resolve,
      reject,
    });
  });
}

/** The retried request carries the refreshed access token, not the expired one it failed with (#856). */
export function withFreshToken(headers: AxiosRequestConfig['headers']): AxiosRequestConfig['headers'] {
  let token: string | null = null;
  try {
    token = localStorage.getItem('token');
  } catch {
    // Ignore storage errors
  }
  if (!token) return headers;
  // Header names are case-insensitive: an `authorization` already there is replaced, not doubled.
  const fresh: Record<string, unknown> = {};
  for (const [name, value] of Object.entries(headers ?? {})) {
    if (name.toLowerCase() !== 'authorization') fresh[name] = value;
  }
  fresh['Authorization'] = `Bearer ${token}`;
  return fresh as AxiosRequestConfig['headers'];
}

type CreateRefreshTokenInterceptorProps = { emitter?: Emitter };
export const createRefreshTokenInterceptor = (props?: CreateRefreshTokenInterceptorProps) => ({
  onFulfilled: (response: AxiosResponse) => response,
  onRejected: async (error: AxiosError) => {
    const forceLogout = () => {
      props?.emitter?.dispatchEvent(ApiClientEvents.FORCE_LOGOUT_REQUESTED, {});
      return Promise.reject(error);
    };

    if (error.response?.status !== StatusCodes.UNAUTHORIZED) {
      return Promise.reject(error);
    }

    // Don't try to refresh tokens for auth-related endpoints
    // These should fail gracefully without triggering refresh loops
    if (error.config?.url === AUTH_URL.REFRESH_TOKEN || error.config?.url === AUTH_URL.LOGOUT) {
      return Promise.reject(error);
    }

    let requestPromise: Promise<unknown> | null = null;
    try {
      const isRequestQueueEmpty = pendingRequests.length === 0;
      requestPromise = delayRequest(error.config, error);

      if (isRequestQueueEmpty) {
        await refreshTokenWhenReachable();
        await Promise.all(
          pendingRequests.map(async ({ request, resolve, reject }: PendingRequest) => {
            try {
              resolve(axios.request({ ...request, baseURL: '/', headers: withFreshToken(request?.headers) }));
            } catch (e) {
              reject(e);
            }
          })
        );
        pendingRequests = [];
      }
      return requestPromise;
    } catch (ex) {
      const waiting = pendingRequests;
      pendingRequests = [];
      // Only a refused refresh ends the session; a backend that stayed away fails the waiting
      // requests and the next one tries again (#874).
      if (refreshRefusedSession(ex)) return forceLogout();
      waiting.forEach(({ reject, error: own }) => reject(own ?? error));
      return requestPromise ?? Promise.reject(error);
    }
  },
});
