import { createContext } from 'react';

type LayoutContextData = {
  isSideMenuOpen: boolean;
  isSidebarAvailable: boolean;
  isSidebarCollapsed: boolean;
  setSideMenuOpen: (isOpen: boolean) => void;
  setSidebarCollapsed: (isCollapsed: boolean) => void;
  toggleSidebar: () => void;
  /**
   * Asks for the icon rail below 1280px while something needs the width, e.g. the Learn
   * sidecar (#684). It doesn't change the remembered choice.
   */
  setRailRequested: (requested: boolean) => void;
};

export const LayoutContext = createContext<LayoutContextData>({
  isSideMenuOpen: false,
  setSideMenuOpen: () => null,
  isSidebarAvailable: false,
  isSidebarCollapsed: false,
  setSidebarCollapsed: () => null,
  toggleSidebar: () => null,
  setRailRequested: () => null,
});
