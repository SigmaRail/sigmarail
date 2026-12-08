import { isNil } from 'ramda';
import { ReactNode, useEffect, useMemo, useState } from 'react';
import { matchPath, useLocation } from 'react-router-dom';

import { NO_NAVIGATION_ROUTES } from '../../../app/config/routes';
import { AppearancePreferenceSync } from '../../hooks/useAppearancePreference';
import { WelcomeModal } from '../welcomeModal';
import { Header } from './header';
import { LayoutContext } from './layout.context';
import { Sidebar } from './sidebar';

export type LayoutProps = {
  children?: ReactNode;
};

const SIDEBAR_COLLAPSED_KEY = 'sigmarail.sidebar.collapsed';

const getInitialSidebarCollapsed = () => {
  if (typeof window === 'undefined') return false;
  try {
    const saved = window.localStorage.getItem(SIDEBAR_COLLAPSED_KEY);
    if (saved === 'true') return true;
    if (saved === 'false') return false;
  } catch {
    // Use the responsive default when browser storage is unavailable.
  }
  return window.matchMedia('(min-width: 768px) and (max-width: 1279px)').matches;
};

const saveSidebarPreference = (collapsed: boolean) => {
  try {
    window.localStorage.setItem(SIDEBAR_COLLAPSED_KEY, String(collapsed));
  } catch {
    // The current in-memory choice still works when browser storage is unavailable.
  }
};

export const Layout = ({ children }: LayoutProps) => {
  const [isSideMenuOpen, setSideMenuOpen] = useState(false);
  const [isSidebarCollapsed, setSidebarCollapsed] = useState(getInitialSidebarCollapsed);
  const [railRequested, setRailRequested] = useState(false);
  const [isBelowWide, setBelowWide] = useState(
    () => typeof window !== 'undefined' && window.matchMedia('(max-width: 1279px)').matches
  );
  const { pathname } = useLocation();

  useEffect(() => {
    const query = window.matchMedia('(max-width: 1279px)');
    const onChange = () => setBelowWide(query.matches);
    onChange();
    query.addEventListener('change', onChange);
    return () => query.removeEventListener('change', onChange);
  }, []);

  // A rail request (the Learn sidecar is open) shows the rail below 1280px without changing
  // the remembered choice.
  const collapsed = isSidebarCollapsed || (railRequested && isBelowWide);

  const rememberSidebarCollapsed = useMemo(
    () => (collapsed: boolean) => {
      setSidebarCollapsed(collapsed);
      saveSidebarPreference(collapsed);
    },
    []
  );

  const shouldDisplaySidebar = useMemo(
    () => NO_NAVIGATION_ROUTES.every((path) => isNil(matchPath({ path }, pathname))),
    [pathname]
  );

  const isAuthRoute = useMemo(
    () => !NO_NAVIGATION_ROUTES.every((path) => isNil(matchPath({ path }, pathname))),
    [pathname]
  );

  const isWorkbenchRoute = useMemo(() => {
    const routePath = pathname.replace(/^\/[^/]+/, '') || '/';
    return [
      '/screens',
      '/charts',
      '/stock',
      '/watchlists',
      '/market',
      '/strategies',
      '/backtests',
      '/optimize',
      '/deploy',
      '/monitor',
    ].some((path) => routePath === path || routePath.startsWith(`${path}/`));
  }, [pathname]);

  const toggleSidebar = useMemo(
    () => () => {
      // Expanding the rail by hand wins over a rail request.
      if (railRequested && isBelowWide && !isSidebarCollapsed) {
        setRailRequested(false);
        return;
      }
      setRailRequested(false);
      setSidebarCollapsed((prev) => {
        const next = !prev;
        saveSidebarPreference(next);
        return next;
      });
    },
    [railRequested, isBelowWide, isSidebarCollapsed]
  );

  const value = useMemo(
    () => ({
      isSidebarAvailable: shouldDisplaySidebar,
      isSideMenuOpen,
      setSideMenuOpen,
      isSidebarCollapsed: collapsed,
      setSidebarCollapsed: rememberSidebarCollapsed,
      toggleSidebar,
      setRailRequested,
    }),
    [shouldDisplaySidebar, isSideMenuOpen, collapsed, toggleSidebar, rememberSidebarCollapsed]
  );

  const sidebarWidth = collapsed ? 'md:pl-16' : 'md:pl-72';

  return (
    <LayoutContext.Provider value={value}>
      <AppearancePreferenceSync />
      <div
        data-testid="application-layout-shell"
        className={`${shouldDisplaySidebar ? sidebarWidth : ''} flex flex-col ${
          isWorkbenchRoute ? 'h-screen supports-[height:100svh]:h-svh overflow-hidden' : 'min-h-[100dvh]'
        }`}
      >
        {!isAuthRoute && (isWorkbenchRoute ? <Header menuOnly /> : <Header />)}
        <main
          data-workbench-scroll-root={isWorkbenchRoute ? '' : undefined}
          className={
            isAuthRoute
              ? undefined
              : isWorkbenchRoute
                ? 'flex min-h-0 flex-1 flex-col overflow-x-hidden overflow-y-auto overscroll-y-contain [webkit-overflow-scrolling:touch]'
                : 'py-10'
          }
        >
          {children}
        </main>
      </div>
      {shouldDisplaySidebar && <Sidebar />}
      {shouldDisplaySidebar && <WelcomeModal />}
    </LayoutContext.Provider>
  );
};
