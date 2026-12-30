import { currentUserFactory, fillCommonQueryWithUser } from '@sb/webapp-api-client/tests/factories';
import { screen, within } from '@testing-library/react';
import { userEvent } from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

import { Role } from '../../modules/auth/auth.types';
import { LayoutContext } from '../../shared/components/layout/layout.context';
import { Sidebar } from '../../shared/components/layout/sidebar';
import { render } from '../../tests/utils/rendering';

jest.mock('@sb/webapp-core/hooks', () => {
  const requireActual = jest.requireActual('@sb/webapp-core/hooks');
  return { ...requireActual, useMediaQuery: jest.fn(() => ({ matches: true })) };
});

// Studio navigation (#456): the pages every signed-in person reaches from the sidebar. Organization settings and
// Admin panel depend on permissions and roles, so they are checked by the other sidebar tests.
const PAGE_NAMES = [
  'Dashboard',
  'Screener',
  'Charts',
  'Watchlists',
  'Market',
  'Strategies',
  'Runs',
  'Optimize',
  'Deploy',
  'Profile',
];

const userMocks = (role: Role = Role.USER) => [fillCommonQueryWithUser(currentUserFactory({ roles: [role] }))];

const renderSidebar = ({ collapsed, route = '/', role }: { collapsed: boolean; route?: string; role?: Role }) =>
  render(
    <LayoutContext.Provider
      value={{
        isSidebarAvailable: true,
        isSideMenuOpen: true,
        isSidebarCollapsed: collapsed,
        setSideMenuOpen: () => null,
        setSidebarCollapsed: () => null,
        isSidebarOverlay: false,
        toggleSidebar: () => null,
      }}
    >
      {/* The test wrapper's router comes from the workspace's react-router copy, which the shared
          Link uses; the Sidebar's own hooks use the webapp's copy, so it gets a router of its own. */}
      <MemoryRouter initialEntries={[route]}>
        <Sidebar />
      </MemoryRouter>
    </LayoutContext.Provider>,
    { apolloMocks: userMocks(role), routerProps: { initialEntries: [route] } }
  );

const mainNavigation = async () => within(await screen.findByRole('navigation', { name: 'Main navigation' }));

describe('Sidebar: navigation names', () => {
  describe.each([
    ['expanded', false],
    ['collapsed', true],
  ])('%s sidebar', (_state, collapsed) => {
    it.each(PAGE_NAMES)('names the %s link', async (name) => {
      const { waitForApolloMocks } = renderSidebar({ collapsed });
      await waitForApolloMocks();

      const nav = await mainNavigation();
      const link = await nav.findByRole('link', { name });
      expect(link).toHaveAccessibleName(name);
      // The name is also visible: next to the icon when expanded, as a caption on the rail.
      expect(link).toHaveTextContent(name);
    });
  });

  it('puts Dashboard first and Accounts beside it, above Screener (issue 1654)', async () => {
    const { waitForApolloMocks } = renderSidebar({ collapsed: false });
    await waitForApolloMocks();
    const nav = await mainNavigation();
    await nav.findByRole('link', { name: 'Dashboard' });
    const names = nav.getAllByRole('link').map((link) => link.textContent);
    expect(names.slice(0, 3)).toEqual(['Dashboard', 'Accounts', 'Screener']);
  });

  it('shows a short caption on the rail inside the full accessible name', async () => {
    const { waitForApolloMocks } = renderSidebar({ collapsed: true });
    await waitForApolloMocks();

    const nav = await mainNavigation();
    for (const link of await nav.findAllByRole('link')) {
      const caption = link.textContent?.trim() ?? '';
      expect(caption).not.toBe('');
      expect(link.getAttribute('aria-label')?.toLowerCase()).toContain(caption.toLowerCase());
    }
  });

  it('captions a long page name with a word of it on the rail', async () => {
    const { waitForApolloMocks } = renderSidebar({ collapsed: true, role: Role.ADMIN });
    await waitForApolloMocks();

    const nav = await mainNavigation();
    const admin = await nav.findByRole('link', { name: 'Admin panel' });
    expect(admin).toHaveTextContent(/^Admin$/);
  });

  it('shows the page name in a tooltip when a rail icon is focused', async () => {
    const { waitForApolloMocks } = renderSidebar({ collapsed: true });
    await waitForApolloMocks();

    const nav = await mainNavigation();
    const link = await nav.findByRole('link', { name: 'Charts' });
    link.focus();

    expect(await screen.findByRole('tooltip')).toHaveTextContent('Charts');
  });

  it('shows the page name in a tooltip when a rail icon is hovered', async () => {
    const { waitForApolloMocks } = renderSidebar({ collapsed: true });
    await waitForApolloMocks();

    const nav = await mainNavigation();
    await userEvent.hover(await nav.findByRole('link', { name: 'Watchlists' }));

    expect(await screen.findByRole('tooltip')).toHaveTextContent('Watchlists');
  });

  it('marks the current page in the nav', async () => {
    const { waitForApolloMocks } = renderSidebar({ collapsed: true, route: '/en/watchlists' });
    await waitForApolloMocks();

    const nav = await mainNavigation();
    expect(await nav.findByRole('link', { name: 'Watchlists' })).toHaveAttribute('aria-current', 'page');
    expect(nav.getByRole('link', { name: 'Charts' })).not.toHaveAttribute('aria-current');
  });
});
