import { createContext } from 'react';

type LayoutContextData = {
  isSideMenuOpen: boolean;
  isSidebarAvailable: boolean;
  isSidebarCollapsed: boolean;
  setSideMenuOpen: (isOpen: boolean) => void;
  setSidebarCollapsed: (isCollapsed: boolean) => void;
  toggleSidebar: () => void;
  /**
   * Below 1280px the menu is an icon rail; expanding it opens the full menu over the page,
   * not beside it (#704). True while that overlay is open.
   */
  isSidebarOverlay: boolean;
};

export const LayoutContext = createContext<LayoutContextData>({
  isSideMenuOpen: false,
  setSideMenuOpen: () => null,
  isSidebarAvailable: false,
  isSidebarCollapsed: false,
  setSidebarCollapsed: () => null,
  toggleSidebar: () => null,
  isSidebarOverlay: false,
});
