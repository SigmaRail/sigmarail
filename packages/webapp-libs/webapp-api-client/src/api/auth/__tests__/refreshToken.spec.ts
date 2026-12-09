import { client } from '../../client';
import { withFreshToken } from '../../interceptors';
import { REFRESH_TIMEOUT_MS, refreshToken } from '../auth.requests';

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
