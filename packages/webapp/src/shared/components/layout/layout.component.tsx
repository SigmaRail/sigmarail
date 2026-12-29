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
  // Below 1280px the menu is always the icon rail, whatever page you came from; expanding it
  // opens over the page (#704). The remembered choice applies from 1280px up.
  const [overlayOpen, setOverlayOpen] = useState(false);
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

  // Moving to another page closes the overlay.
  useEffect(() => setOverlayOpen(false), [pathname, isBelowWide]);

  const collapsed = isBelowWide ? !overlayOpen : isSidebarCollapsed;
  const isSidebarOverlay = isBelowWide && overlayOpen;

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
      '/dashboard',
      '/accounts',
      '/monitor',
    ].some((path) => routePath === path || routePath.startsWith(`${path}/`));
  }, [pathname]);

  const toggleSidebar = useMemo(
    () => () => {
      if (isBelowWide) {
        setOverlayOpen((open) => !open);
        return;
      }
      setSidebarCollapsed((prev) => {
        const next = !prev;
        saveSidebarPreference(next);
        return next;
      });
    },
    [isBelowWide]
  );

  const value = useMemo(
    () => ({
      isSidebarAvailable: shouldDisplaySidebar,
      isSideMenuOpen,
      setSideMenuOpen,
      isSidebarCollapsed: collapsed,
      setSidebarCollapsed: rememberSidebarCollapsed,
      toggleSidebar,
      isSidebarOverlay,
    }),
    [shouldDisplaySidebar, isSideMenuOpen, collapsed, toggleSidebar, rememberSidebarCollapsed, isSidebarOverlay]
  );

  // The overlay sits over the page, so the page keeps the rail's width.
  const sidebarWidth = collapsed || isSidebarOverlay ? 'md:pl-[4.5rem]' : 'md:pl-72';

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
