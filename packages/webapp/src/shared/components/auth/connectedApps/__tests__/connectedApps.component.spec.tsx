import { currentUserFactory, fillCommonQueryWithUser } from '@sb/webapp-api-client/tests/factories';
import { composeMockedQueryResult } from '@sb/webapp-api-client/tests/utils';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { render } from '../../../../../tests/utils/rendering';
import { CONNECTED_APPS_QUERY, ConnectedApps, UPDATE_CONNECTED_APP_MUTATION } from '../connectedApps.component';

const permission = (code: string, kind: string, title: string, allowed: boolean) => ({
  __typename: 'AppPermissionType' as const,
  code,
  kind,
  title,
  description: `${title}, described.`,
  allowed,
});

const app = (id: string, name: string, connected = true, runs = true) => ({
  __typename: 'ConnectedAppType' as const,
  id,
  name,
  shared: name === 'Unidentified app',
  connected,
  firstConnectedAt: '2026-01-05T12:00:00Z',
  lastUsedAt: '2026-01-09T12:00:00Z',
  permissions: [
    permission('market.read', 'read', 'See market data', true),
    permission('backtests.run', 'write', 'Run backtests', runs),
  ],
});

const listed = (apps: ReturnType<typeof app>[]) =>
  composeMockedQueryResult(CONNECTED_APPS_QUERY, { data: { myConnectedApps: apps } });

const changed = (variables: Record<string, unknown>, connectedApp: ReturnType<typeof app>) =>
  composeMockedQueryResult(UPDATE_CONNECTED_APP_MUTATION, {
    variables: variables as never,
    data: {
      updateConnectedApp: { __typename: 'UpdateConnectedAppMutation' as const, connectedApp },
    },
  });

const show = (mocks: unknown[]) =>
  render(<ConnectedApps />, {
    apolloMocks: [fillCommonQueryWithUser(currentUserFactory()), ...mocks] as never,
  });

const card = async (name: string) => within(await screen.findByRole('region', { name }));

describe('ConnectedApps', () => {
  it('says when no app is listed', async () => {
    show([listed([])]);
    expect(await screen.findByText(/No app is listed yet/)).toBeInTheDocument();
  });

  it('leaves out the note about names when no app is listed, and keeps the other two notes', async () => {
    show([listed([])]);
    expect(await screen.findByText(/No app is listed yet/)).toBeInTheDocument();
    expect(screen.queryByText(/Each app gives its own name/)).not.toBeInTheDocument();
    expect(screen.getByText(/^Every connected app can see your name/)).toBeInTheDocument();
    expect(screen.getByText(/^No app can change these permissions/)).toBeInTheDocument();
  });

  it('shows the note about names once, under the apps, when an app is listed', async () => {
    show([listed([app('1', 'Claude'), app('2', 'ChatGPT')])]);
    await card('Claude');
    expect(screen.getAllByText("Each app gives its own name. SigmaRail doesn't check it.")).toHaveLength(1);
  });

  it('shows each app with its dates and what it may do', async () => {
    show([listed([app('1', 'Claude'), app('2', 'ChatGPT', true, false)])]);
    expect((await card('Claude')).getByRole('switch', { name: 'Run backtests' })).toBeChecked();
    const other = await card('ChatGPT');
    expect(other.getByRole('switch', { name: 'Run backtests' })).not.toBeChecked();
    expect(other.getByText(/Listed here since Jan 5, 2026. Last used Jan 9, 2026, .+\./)).toBeInTheDocument();
  });

  it('explains an entry that several apps share', async () => {
    show([listed([app('1', 'Claude'), app('2', 'Unidentified app')])]);
    const explanation = /a change here applies to all of them/;
    expect((await card('Unidentified app')).getByText(explanation)).toBeInTheDocument();
    expect((await card('Claude')).queryByText(explanation)).not.toBeInTheDocument();
  });

  it('switches one permission off for one app and leaves the other app alone', async () => {
    show([
      listed([app('1', 'Claude'), app('2', 'ChatGPT')]),
      changed({ id: '1', permission: 'backtests.run', allowed: false }, app('1', 'Claude', true, false)),
    ]);
    await userEvent.click((await card('Claude')).getByRole('switch', { name: 'Run backtests' }));
    await waitFor(async () =>
      expect((await card('Claude')).getByRole('switch', { name: 'Run backtests' })).not.toBeChecked()
    );
    expect((await card('ChatGPT')).getByRole('switch', { name: 'Run backtests' })).toBeChecked();
  });

  it('disconnects an app and offers to allow it again', async () => {
    show([listed([app('1', 'Claude')]), changed({ id: '1', connected: false }, app('1', 'Claude', false))]);
    await userEvent.click((await card('Claude')).getByRole('button', { name: 'Disconnect' }));
    expect(await screen.findByRole('button', { name: 'Allow again' })).toBeInTheDocument();
    expect(screen.queryByRole('switch')).not.toBeInTheDocument();
  });

  it('says a change was not saved and keeps the switch as it was', async () => {
    show([
      listed([app('1', 'Claude')]),
      {
        request: {
          query: UPDATE_CONNECTED_APP_MUTATION,
          variables: { id: '1', permission: 'backtests.run', allowed: false },
        },
        error: new Error('refused'),
      },
    ]);
    await userEvent.click((await card('Claude')).getByRole('switch', { name: 'Run backtests' }));
    expect(await screen.findByText("The change to Claude wasn't saved. Try again.")).toBeInTheDocument();
    expect((await card('Claude')).getByRole('switch', { name: 'Run backtests' })).toBeChecked();
  });

  it('never shows a failed load as an empty list', async () => {
    show([{ request: { query: CONNECTED_APPS_QUERY }, error: new Error('down') }]);
    expect(await screen.findByRole('alert')).toHaveTextContent("Your connected apps couldn't be loaded");
    expect(screen.queryByText(/No app is listed yet/)).not.toBeInTheDocument();
  });
});
