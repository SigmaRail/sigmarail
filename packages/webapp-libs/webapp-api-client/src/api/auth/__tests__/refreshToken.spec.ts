import { client } from '../../client';
import { createRefreshTokenInterceptor, withFreshToken } from '../../interceptors';
import { REFRESH_TIMEOUT_MS, refreshRefusedSession, refreshToken, refreshTokenWhenReachable } from '../auth.requests';

// The test setup has already loaded the client, so it is spied on rather than module-mocked.
const post = jest.spyOn(client, 'post') as unknown as jest.Mock;

describe('refreshToken (#856)', () => {
  beforeEach(() => {
    post.mockReset();
    localStorage.clear();
    localStorage.setItem('refresh_token', 'r1');
  });

  it('sends one refresh for concurrent callers, so a rotated token is never sent twice', async () => {
    let answer: (value: unknown) => void = () => undefined;
    post.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    const first = refreshToken();
    const second = refreshToken();
    answer({ data: { access: 'a2', refresh: 'r2' } });
    await Promise.all([first, second]);
    expect(post).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0][1]).toEqual({ refresh: 'r1' });
    expect(localStorage.getItem('token')).toBe('a2');
    expect(localStorage.getItem('refresh_token')).toBe('r2');
  });

  it('refreshes again once the earlier refresh has finished', async () => {
    post.mockResolvedValueOnce({ data: { access: 'a2', refresh: 'r2' } });
    await refreshToken();
    post.mockResolvedValueOnce({ data: { access: 'a3', refresh: 'r3' } });
    await refreshToken();
    expect(post).toHaveBeenCalledTimes(2);
    expect(post.mock.calls[1][1]).toEqual({ refresh: 'r2' });
  });

  it('uses the token another tab stored while it waited, instead of sending the spent one', async () => {
    const queue: Array<() => Promise<unknown>> = [];
    Object.defineProperty(navigator, 'locks', {
      configurable: true,
      value: {
        request: (_name: string, _options: unknown, run: () => Promise<unknown>) =>
          new Promise((resolve) => queue.push(() => run().then(resolve))),
      },
    });
    try {
      const waiting = refreshToken();
      // Another tab holds the lock and rotates the token meanwhile.
      localStorage.setItem('refresh_token', 'r2');
      localStorage.setItem('token', 'a2');
      await queue[0]!();
      await waiting;
      expect(post).not.toHaveBeenCalled();
    } finally {
      delete (navigator as { locks?: unknown }).locks;
    }
  });

  it('a refused refresh rejects every waiter, and a later call tries again', async () => {
    let refuse: (reason: unknown) => void = () => undefined;
    post.mockReturnValueOnce(new Promise((_, reject) => (refuse = reject)));
    const first = refreshToken();
    const second = refreshToken();
    const refused = new Error('401');
    refuse(refused);
    await expect(first).rejects.toBe(refused);
    await expect(second).rejects.toBe(refused);
    expect(post).toHaveBeenCalledTimes(1);
    post.mockResolvedValueOnce({ data: { access: 'a2', refresh: 'r2' } });
    await refreshToken();
    expect(post).toHaveBeenCalledTimes(2);
  });

  it('gives the refresh request a timeout, so one that never answers fails', async () => {
    post.mockResolvedValueOnce({ data: { access: 'a2', refresh: 'r2' } });
    await refreshToken();
    expect(post.mock.calls[0][2]).toEqual({ timeout: REFRESH_TIMEOUT_MS });
  });

  it('stops waiting for a lock another tab never releases, and fails like a refused refresh', async () => {
    const given: Array<AbortSignal | undefined> = [];
    Object.defineProperty(navigator, 'locks', {
      configurable: true,
      value: {
        // A frozen tab holds the lock: only the timeout signal ends the wait.
        request: (_name: string, options: { signal?: AbortSignal }) =>
          new Promise((_, reject) => {
            given.push(options.signal);
            options.signal?.addEventListener('abort', () => reject(options.signal?.reason));
          }),
      },
    });
    const realTimeout = AbortSignal.timeout;
    const controller = new AbortController();
    const timeout = jest.fn(() => controller.signal);
    (AbortSignal as unknown as { timeout: unknown }).timeout = timeout;
    try {
      const waiting = refreshToken();
      expect(timeout).toHaveBeenCalledWith(REFRESH_TIMEOUT_MS);
      expect(given[0]).toBe(controller.signal);
      controller.abort(new Error('timed out'));
      await expect(waiting).rejects.toThrow('timed out');
      expect(post).not.toHaveBeenCalled();
    } finally {
      (AbortSignal as unknown as { timeout: unknown }).timeout = realTimeout;
      delete (navigator as { locks?: unknown }).locks;
    }
  });
});

describe('withFreshToken (#856)', () => {
  beforeEach(() => localStorage.clear());

  it('replaces an expired bearer whatever its case, keeping the other headers', () => {
    localStorage.setItem('token', 'fresh');
    expect(withFreshToken({ authorization: 'Bearer old', 'X-Tenant': 't1' } as never)).toEqual({
      'X-Tenant': 't1',
      Authorization: 'Bearer fresh',
    });
    expect(withFreshToken({ Authorization: 'Bearer old' } as never)).toEqual({ Authorization: 'Bearer fresh' });
    expect(withFreshToken(undefined)).toEqual({ Authorization: 'Bearer fresh' });
  });

  it('leaves the headers as they are when no token is stored', () => {
    const headers = { Authorization: 'Bearer old' } as never;
    expect(withFreshToken(headers)).toBe(headers);
  });
});

describe('a backend restart does not sign out (#874)', () => {
  const noWait = () => Promise.resolve();
  const failure = (status?: number) =>
    Object.assign(new Error(status ? `status ${status}` : 'Network Error'), status ? { response: { status } } : {});

  beforeEach(() => {
    post.mockReset();
    localStorage.clear();
    localStorage.setItem('refresh_token', 'r1');
  });

  it.each([
    ['a network error', undefined],
    ['a 502', 502],
    ['a 503', 503],
  ])('retries a refresh that failed with %s, and succeeds once the backend is back', async (_label, status) => {
    post.mockRejectedValueOnce(failure(status)).mockRejectedValueOnce(failure(status));
    post.mockResolvedValueOnce({ data: { access: 'a2', refresh: 'r2' } });
    await expect(refreshTokenWhenReachable([1, 1, 1], noWait)).resolves.toEqual({ access: 'a2', refresh: 'r2' });
    expect(post).toHaveBeenCalledTimes(3);
    expect(localStorage.getItem('token')).toBe('a2');
  });

  it('gives up after the last wait without calling it a refused session', async () => {
    post.mockRejectedValue(failure(502));
    const error = await refreshTokenWhenReachable([1, 1], noWait).catch((e) => e);
    expect(post).toHaveBeenCalledTimes(3);
    expect(refreshRefusedSession(error)).toBe(false);
  });

  it('stops at once on a 401: only that ends the session', async () => {
    post.mockRejectedValue(failure(401));
    const error = await refreshTokenWhenReachable([1, 1], noWait).catch((e) => e);
    expect(post).toHaveBeenCalledTimes(1);
    expect(refreshRefusedSession(error)).toBe(true);
  });

  it('rejects each waiting request with its own error when the refresh gets no answer (#874 review)', async () => {
    const interceptor = createRefreshTokenInterceptor({ emitter: { dispatchEvent: jest.fn() } as never });
    const first = { response: { status: 401 }, config: { url: '/api/a/', headers: {} } } as never;
    const second = { response: { status: 401 }, config: { url: '/api/b/', headers: {} } } as never;
    post.mockRejectedValue(failure(503));
    jest.useFakeTimers();
    const a = interceptor.onRejected(first).catch((e) => e);
    const b = interceptor.onRejected(second).catch((e) => e);
    await jest.runAllTimersAsync();
    const [ea, eb] = await Promise.all([a, b]);
    jest.useRealTimers();
    expect(ea).toBe(first);
    expect(eb).toBe(second);
  });

  it('the interceptor signs out only on a refused refresh', async () => {
    const emitter = { dispatchEvent: jest.fn() };
    const interceptor = createRefreshTokenInterceptor({ emitter: emitter as never });
    const unauthorized = { response: { status: 401 }, config: { url: '/api/things/', headers: {} } } as never;
    post.mockRejectedValue(failure(503));
    jest.useFakeTimers();
    const pending = interceptor.onRejected(unauthorized).catch((e) => e);
    await jest.runAllTimersAsync();
    await pending;
    jest.useRealTimers();
    expect(emitter.dispatchEvent).not.toHaveBeenCalled();

    post.mockReset().mockRejectedValue(failure(401));
    await interceptor.onRejected(unauthorized).catch(() => undefined);
    expect(emitter.dispatchEvent).toHaveBeenCalledTimes(1);
  });
});
