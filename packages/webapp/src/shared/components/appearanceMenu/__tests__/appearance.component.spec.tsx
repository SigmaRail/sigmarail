import { currentUserFactory, fillCommonQueryWithUser } from '@sb/webapp-api-client/tests/factories';
import { composeMockedQueryResult } from '@sb/webapp-api-client/tests/utils';
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from '@sb/webapp-core/components/ui/dropdown-menu';
import { ThemeProvider } from '@sb/webapp-core/providers/themeProvider';
import { act, screen, waitFor, within } from '@testing-library/react';
import { userEvent } from '@testing-library/user-event';
import { GraphQLError } from 'graphql';

import { render } from '../../../../tests/utils/rendering';
import { authUpdateUserProfileMutation } from '../../auth/editProfileForm/editProfileForm.graphql';
import { AppearanceMenu } from '../appearanceMenu.component';
import { AppearanceSettings } from '../appearanceSettings.component';

const NAMES = ['Ocean', 'Forest', 'Plum', 'Copper', 'Neutral'];
const user = currentUserFactory({ appearance: 'light', themePreset: 'copper' });

const saved = (input: Record<string, string>) =>
  composeMockedQueryResult(authUpdateUserProfileMutation, {
    variables: { input },
    data: {
      updateCurrentUser: {
        __typename: 'UpdateCurrentUserMutationPayload',
        userProfile: { __typename: 'UserProfileType', id: 'profile', user: { ...user, ...input } },
      },
    },
  });

const Settings = () => (
  <ThemeProvider>
    <AppearanceSettings />
  </ThemeProvider>
);

const shownTheme = () => document.documentElement.getAttribute('data-theme-preset');

beforeEach(() => document.documentElement.removeAttribute('data-theme-preset'));

describe('AppearanceSettings', () => {
  it('offers the five themes as one group, with the saved one chosen and shown', async () => {
    render(<Settings />, { apolloMocks: [fillCommonQueryWithUser(user)] });

    const themes = await screen.findByRole('radiogroup', { name: 'Color theme' });
    expect(
      within(themes)
        .getAllByRole('radio')
        .map((radio) => radio.closest('label')?.textContent)
    ).toEqual(NAMES);
    await waitFor(() => expect(within(themes).getByRole('radio', { name: 'Copper' })).toBeChecked());
    expect(shownTheme()).toBe('copper');
    const modes = screen.getByRole('radiogroup', { name: 'Light or dark' });
    expect(within(modes).getByRole('radio', { name: 'Light' })).toBeChecked();
  });

  it('shows the chosen theme at once and saves it on the profile', async () => {
    const mutation = saved({ themePreset: 'forest' });
    render(<Settings />, { apolloMocks: [fillCommonQueryWithUser(user), mutation] });
    await waitFor(() => expect(shownTheme()).toBe('copper'));

    await userEvent.click(screen.getByRole('radio', { name: 'Forest' }));

    expect(shownTheme()).toBe('forest');
    expect(screen.getByRole('radio', { name: 'Forest' })).toBeChecked();
    await waitFor(() => expect(mutation.result).toHaveBeenCalledTimes(1));
  });

  it('keeps the last choice on screen and on the server when the first save answers late', async () => {
    const server: string[] = [];
    const slow = (preset: string, delay: number) => {
      const mock = saved({ themePreset: preset });
      const answer = mock.result as () => unknown;
      return {
        ...mock,
        delay,
        result: () => {
          server.push(preset);
          return answer();
        },
      };
    };
    const shown: (string | null)[] = [];
    render(<Settings />, { apolloMocks: [fillCommonQueryWithUser(user), slow('forest', 150), slow('plum', 20)] });
    await waitFor(() => expect(shownTheme()).toBe('copper'));
    const watcher = new MutationObserver(() => shown.push(shownTheme()));
    watcher.observe(document.documentElement, { attributeFilter: ['data-theme-preset'] });

    await userEvent.click(screen.getByRole('radio', { name: 'Forest' }));
    await userEvent.click(screen.getByRole('radio', { name: 'Plum' }));
    await waitFor(() => expect(server).toHaveLength(2));
    await act(() => new Promise((resolve) => setTimeout(resolve, 100)));
    watcher.disconnect();

    expect(server).toEqual(['forest', 'plum']);
    expect(shown.filter((preset, i) => preset !== shown[i - 1])).toEqual(['forest', 'plum']);
    expect(screen.getByRole('radio', { name: 'Plum' })).toBeChecked();
  });

  it.each([
    [{ themePreset: 'plum' }, 'Plum', 'Copper'],
    [{ appearance: 'dark' }, 'Dark', 'Light'],
  ])('goes back to the saved choice and says so when %j was not saved', async (input, chosen, kept) => {
    const refused = {
      request: { query: authUpdateUserProfileMutation, variables: { input } },
      result: { errors: [new GraphQLError('The server is not answering.')] },
    };
    render(<Settings />, { apolloMocks: [fillCommonQueryWithUser(user), refused] });
    await waitFor(() => expect(shownTheme()).toBe('copper'));

    await userEvent.click(screen.getByRole('radio', { name: chosen }));

    expect(await screen.findByText('Appearance was not saved')).toBeInTheDocument();
    expect(screen.getByText('SigmaRail went back to your last saved choice. Please try again.')).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: kept })).toBeChecked();
    expect(shownTheme()).toBe('copper');
    expect(document.documentElement).toHaveClass('light');
  });
});

describe('AppearanceMenu', () => {
  it('lists the modes and the five themes, and saves the one chosen', async () => {
    const mutation = saved({ themePreset: 'plum' });
    render(
      <ThemeProvider>
        <DropdownMenu>
          <DropdownMenuTrigger>Open</DropdownMenuTrigger>
          <DropdownMenuContent>
            <AppearanceMenu />
          </DropdownMenuContent>
        </DropdownMenu>
      </ThemeProvider>,
      { apolloMocks: [fillCommonQueryWithUser(user), mutation] }
    );
    await userEvent.click(await screen.findByText('Open'));
    const trigger = await screen.findByRole('menuitem', { name: 'Appearance' });
    act(() => trigger.focus());
    await userEvent.keyboard('{Enter}');

    const options = await screen.findAllByRole('menuitemradio');
    expect(options.map((option) => option.textContent)).toEqual(['Light', 'Dark', 'System', ...NAMES]);
    await waitFor(() => expect(screen.getByRole('menuitemradio', { name: 'Copper' })).toBeChecked());

    act(() => screen.getByRole('menuitemradio', { name: 'Plum' }).focus());
    await userEvent.keyboard('{Enter}');

    expect(shownTheme()).toBe('plum');
    await waitFor(() => expect(mutation.result).toHaveBeenCalledTimes(1));
  });
});
