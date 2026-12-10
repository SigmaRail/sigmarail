import { MockedProvider } from '@apollo/client/testing/react';
import { render, screen } from '@testing-library/react';

import { currentUserFactory } from '../../../tests/factories/auth';
import { fillCommonQueryWithUser } from '../../../tests/factories/commonQuery';
import { commonQueryCurrentUserQuery } from '../commonQuery.graphql';
import { CommonQuery, currentUserFailure } from '../commonQuery.component';

const serverDown = {
  request: { query: commonQueryCurrentUserQuery },
  error: Object.assign(new Error('Response not successful: Received status code 500'), { statusCode: 500 }),
};

describe('CommonQuery while the server restarts (#874)', () => {
  it('waits and asks again instead of rendering the app as signed out', async () => {
    const replace = jest.fn();
    Object.defineProperty(window, 'location', { value: { ...window.location, replace, pathname: '/en/studio' }, writable: true });
    jest.useFakeTimers();
    const user = fillCommonQueryWithUser(currentUserFactory());
    render(
      <MockedProvider mocks={[serverDown, user]}>
        <CommonQuery>
          <span>app</span>
        </CommonQuery>
      </MockedProvider>
    );
    expect((await screen.findByTestId('server-unreachable')).textContent).toContain('still signed in');
    expect(screen.queryByText('app')).toBeNull();
    await jest.advanceTimersByTimeAsync(3000);
    await jest.advanceTimersByTimeAsync(100);
    expect(screen.queryByText('app')).not.toBeNull();
    expect(screen.queryByTestId('server-unreachable')).toBeNull();
    expect(replace).not.toHaveBeenCalled();
    jest.useRealTimers();
  });

  it('says it is waiting, not a blank page, when the first answer is slow (#874 live check)', async () => {
    jest.useFakeTimers();
    const user = { ...fillCommonQueryWithUser(currentUserFactory()), delay: 10000 };
    render(
      <MockedProvider mocks={[user]}>
        <CommonQuery>
          <span>app</span>
        </CommonQuery>
      </MockedProvider>
    );
    expect(screen.queryByTestId('server-unreachable')).toBeNull();
    await jest.advanceTimersByTimeAsync(2100);
    expect(screen.getByTestId('server-unreachable').textContent).toContain('Waiting for');
    await jest.advanceTimersByTimeAsync(8000);
    expect(screen.queryByText('app')).not.toBeNull();
    expect(screen.queryByTestId('server-unreachable')).toBeNull();
    jest.useRealTimers();
  });

  it('shows a plain error, without waiting, when the server answers with a GraphQL error (#874 review)', async () => {
    const resolverError = {
      request: { query: commonQueryCurrentUserQuery },
      result: { errors: [{ message: 'Resolver failed' }] },
    };
    render(
      <MockedProvider mocks={[resolverError as never]}>
        <CommonQuery>
          <span>app</span>
        </CommonQuery>
      </MockedProvider>
    );
    expect((await screen.findByTestId('server-error')).textContent).toContain('Resolver failed');
    expect(screen.queryByTestId('server-unreachable')).toBeNull();
  });
});

describe('currentUserFailure follows the refresh refusal rule (#874 review)', () => {
  const withStatus = (status: number) => Object.assign(new Error(`status code ${status}`), { statusCode: status });
  it.each([
    [withStatus(401), 'auth'],
    [withStatus(403), 'auth'],
    [withStatus(400), 'auth'],
    [{ errors: [{ message: 'no', extensions: { code: 'UNAUTHENTICATED' } }] }, 'auth'],
    [withStatus(500), 'unreachable'],
    [withStatus(502), 'unreachable'],
    [withStatus(408), 'unreachable'],
    [withStatus(429), 'unreachable'],
    [new Error('Failed to fetch'), 'unreachable'],
    [{ message: 'Resolver failed', errors: [{ message: 'Resolver failed' }] }, 'other'],
  ])('%#', (error, expected) => {
    expect(currentUserFailure(error)).toBe(expected);
  });

  it('clears stale tokens on the login page without redirecting', async () => {
    const replace = jest.fn();
    Object.defineProperty(window, 'location', { value: { ...window.location, replace, pathname: '/en/auth/login', search: '' }, writable: true });
    localStorage.setItem('token', 'stale');
    const refused = { request: { query: commonQueryCurrentUserQuery }, error: withStatus(401) };
    render(
      <MockedProvider mocks={[refused]}>
        <CommonQuery>
          <span>login</span>
        </CommonQuery>
      </MockedProvider>
    );
    expect(await screen.findByText('login')).not.toBeNull();
    expect(localStorage.getItem('token')).toBeNull();
    expect(replace).not.toHaveBeenCalled();
  });
});
