import { client } from '../../client';
import { refreshToken } from '../auth.requests';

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
      value: { request: (_name: string, run: () => Promise<unknown>) => new Promise((resolve) => queue.push(() => run().then(resolve))) },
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
});
