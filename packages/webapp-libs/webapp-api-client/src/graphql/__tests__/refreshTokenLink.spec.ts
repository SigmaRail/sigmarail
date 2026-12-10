import { ApolloLink, Observable, execute, from, gql } from '@apollo/client';

import { auth } from '../../api';
import { client, refreshTokenLink } from '../apolloClient';

const QUERY = gql`
  mutation Save {
    save
  }
`;

// Answers every operation with a 401, as the backend does for an expired token.
const unauthenticated = new ApolloLink(
  () =>
    new Observable((observer) => {
      observer.error(Object.assign(new Error('Unauthorized'), { statusCode: 401 }));
    })
);

describe('refreshTokenLink after a refresh that got no answer (#874 review)', () => {
  it('settles every queued operation, so no mutation hangs', async () => {
    let fail: (error: unknown) => void = () => undefined;
    const refresh = jest
      .spyOn(auth, 'refreshTokenWhenReachable')
      .mockImplementation(() => new Promise((_resolve, reject) => (fail = reject)));
    const link = from([refreshTokenLink, unauthenticated]);
    const settle = () =>
      new Promise<string>((resolve) => {
        execute(link, { query: QUERY }, { client }).subscribe({
          next: () => undefined,
          error: () => resolve('error'),
          complete: () => resolve('complete'),
        });
      });
    const all = Promise.all([settle(), settle(), settle()]);
    await new Promise((resolve) => setTimeout(resolve, 0));
    fail(Object.assign(new Error('Service Unavailable'), { response: { status: 503 } }));
    await expect(all).resolves.toEqual(['error', 'error', 'error']);
    expect(refresh).toHaveBeenCalledTimes(1);
    refresh.mockRestore();
  });
});
