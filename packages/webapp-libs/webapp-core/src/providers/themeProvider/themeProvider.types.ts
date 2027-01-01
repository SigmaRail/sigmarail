import { ReactNode } from 'react';

export const THEME_DEFAULT_STORAGE_KEY = 'theme';
export const THEME_PRESET_STORAGE_KEY = 'themePreset';

export enum Themes {
  LIGHT = 'light',
  DARK = 'dark',
}

export enum ThemeMode {
  LIGHT = 'light',
  DARK = 'dark',
  SYSTEM = 'system',
}

/** The colour themes. Their colours are the `data-theme-preset` blocks of the app's stylesheet. */
export enum ThemePreset {
  OCEAN = 'ocean',
  FOREST = 'forest',
  PLUM = 'plum',
  COPPER = 'copper',
  NEUTRAL = 'neutral',
}

export type ThemeAction =
  | { type: 'SET_THEME'; payload: ThemeMode }
  | { type: 'SET_THEME_PRESET'; payload: ThemePreset }
  | { type: 'TOGGLE_THEME'; payload: undefined }
  | { type: 'SYSTEM_THEME_CHANGED'; payload: Themes };

export interface ThemeState {
  preference: ThemeMode;
  theme: Themes;
  preset: ThemePreset;
}

export type ThemeProviderProps = {
  children: ReactNode;
  storageKey?: string;
};
