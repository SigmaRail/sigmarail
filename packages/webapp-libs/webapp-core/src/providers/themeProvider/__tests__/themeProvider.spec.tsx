import { fireEvent, screen } from '@testing-library/react';
import React from 'react';

import { useTheme } from '../../../hooks/useTheme';
import { render } from '../../../tests/utils/rendering';
import { ThemeProvider } from '../themeProvider';
import { THEME_DEFAULT_STORAGE_KEY, THEME_PRESET_STORAGE_KEY, ThemePreset, Themes } from '../themeProvider.types';

let localStorageMock: { [key: string]: string } = {};

describe('ThemeProvider', () => {
  const HelperComponent: React.FC = () => {
    const { theme, themePreset, setThemePreset, toggleTheme } = useTheme();
    return (
      <>
        <p data-testid="theme">{theme}</p>
        <button onClick={toggleTheme} data-testid="toggleTheme">
          toggle theme
        </button>
        <p data-testid="preset">{themePreset}</p>
        <button onClick={() => setThemePreset(ThemePreset.PLUM)} data-testid="choosePlum">
          plum
        </button>
      </>
    );
  };

  const Component: React.FC = () => {
    return (
      <ThemeProvider>
        <HelperComponent />
      </ThemeProvider>
    );
  };

  beforeAll(() => {
    global.Storage.prototype.getItem = jest.fn((key: string) => localStorageMock[key]);
    global.Storage.prototype.setItem = jest.fn((key: string, value: string) => {
      localStorageMock[key] = value;
    });
  });

  beforeEach(() => {
    localStorageMock = {};
  });

  describe('storage', () => {
    it('should save light theme', async () => {
      render(<Component />);

      expect(screen.getByTestId('theme').textContent).toBe(Themes.LIGHT);
      expect(global.localStorage.getItem(THEME_DEFAULT_STORAGE_KEY)).toBe(Themes.LIGHT);
    });

    it('should toggle and save dark theme', async () => {
      render(<Component />);

      fireEvent.click(screen.getByTestId('toggleTheme'));

      expect(screen.getByTestId('theme').textContent).toBe(Themes.DARK);
      expect(global.localStorage.getItem(THEME_DEFAULT_STORAGE_KEY)).toBe(Themes.DARK);
    });
  });

  describe('colour theme', () => {
    it('shows the chosen theme on the document and keeps a copy, whatever the light or dark mode', () => {
      render(<Component />);
      expect(screen.getByTestId('preset').textContent).toBe('ocean');
      expect(document.documentElement.getAttribute('data-theme-preset')).toBe('ocean');

      fireEvent.click(screen.getByTestId('choosePlum'));
      fireEvent.click(screen.getByTestId('toggleTheme'));

      expect(screen.getByTestId('preset').textContent).toBe('plum');
      expect(document.documentElement.getAttribute('data-theme-preset')).toBe('plum');
      expect(localStorageMock[THEME_PRESET_STORAGE_KEY]).toBe('plum');
    });

    it.each([
      ['forest', 'forest'],
      ['pink', 'ocean'],
      [undefined, 'ocean'],
    ])('opens the page with the kept copy %s as %s before anything renders', (kept, shown) => {
      if (kept) localStorageMock[THEME_PRESET_STORAGE_KEY] = kept;
      document.documentElement.removeAttribute('data-theme-preset');

      jest.isolateModules(() => require('../themeProvider.context'));

      expect(document.documentElement.getAttribute('data-theme-preset')).toBe(shown);
    });
  });
});
