import { cn } from '@sb/webapp-core/lib/utils';
import { ThemeMode, ThemePreset, Themes } from '@sb/webapp-core/providers/themeProvider';
import { Laptop, Moon, Sun } from 'lucide-react';
import { FormattedMessage } from 'react-intl';

/** The light and dark choices and the colour themes, in the order the menu and the settings list them. */
export const MODES = [
  { mode: ThemeMode.LIGHT, Icon: Sun, label: <FormattedMessage defaultMessage="Light" id="Appearance menu / Light" /> },
  { mode: ThemeMode.DARK, Icon: Moon, label: <FormattedMessage defaultMessage="Dark" id="Appearance menu / Dark" /> },
  {
    mode: ThemeMode.SYSTEM,
    Icon: Laptop,
    label: <FormattedMessage defaultMessage="System" id="Appearance menu / System" />,
  },
];

export const PRESETS = [
  { preset: ThemePreset.OCEAN, label: <FormattedMessage defaultMessage="Ocean" id="Appearance menu / Ocean" /> },
  { preset: ThemePreset.FOREST, label: <FormattedMessage defaultMessage="Forest" id="Appearance menu / Forest" /> },
  { preset: ThemePreset.PLUM, label: <FormattedMessage defaultMessage="Plum" id="Appearance menu / Plum" /> },
  { preset: ThemePreset.COPPER, label: <FormattedMessage defaultMessage="Copper" id="Appearance menu / Copper" /> },
  { preset: ThemePreset.NEUTRAL, label: <FormattedMessage defaultMessage="Neutral" id="Appearance menu / Neutral" /> },
];

/**
 * A theme's heading colour on its own page colour. Naming the theme on the swatch gives it that
 * theme's tokens from the stylesheet, so the swatch can't differ from the theme.
 */
export const ThemeSwatch = ({
  preset,
  theme,
  className,
}: {
  preset: ThemePreset;
  theme: Themes;
  className?: string;
}) => (
  <span
    aria-hidden
    data-theme-preset={preset}
    className={cn(
      'flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-heading/40 bg-background',
      theme === Themes.DARK && 'dark',
      className
    )}
  >
    <span className="h-1/2 w-1/2 rounded-full bg-heading" />
  </span>
);
