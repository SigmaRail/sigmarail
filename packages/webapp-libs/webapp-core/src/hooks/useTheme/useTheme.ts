import { useCallback, useContext } from 'react';

import { ThemeContext, ThemeMode, ThemePreset } from '../../providers/themeProvider';

export const useTheme = () => {
  const context = useContext(ThemeContext);

  if (!context) throw new Error('ThemeContext used outside of Provider');

  const {
    themeState: { preference, theme, preset },
    dispatch,
  } = context;

  const setTheme = useCallback(
    (mode: ThemeMode) => {
      dispatch({ type: 'SET_THEME', payload: mode });
    },
    [dispatch]
  );

  const setThemePreset = useCallback(
    (next: ThemePreset) => {
      dispatch({ type: 'SET_THEME_PRESET', payload: next });
    },
    [dispatch]
  );

  const toggleTheme = useCallback(() => {
    dispatch({ type: 'TOGGLE_THEME', payload: undefined });
  }, [dispatch]);

  return { theme, themePreference: preference, themePreset: preset, setTheme, setThemePreset, toggleTheme };
};
