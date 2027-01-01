import {
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
} from '@sb/webapp-core/components/ui/dropdown-menu';
import { ThemeMode, ThemePreset } from '@sb/webapp-core/providers/themeProvider';
import { Laptop } from 'lucide-react';
import { FormattedMessage } from 'react-intl';

import { useAppearancePreference } from '../../hooks/useAppearancePreference';
import { MODES, PRESETS, ThemeSwatch } from './appearanceOptions';

export const AppearanceMenu = () => {
  const { theme, themePreference, themePreset, setTheme, setThemePreset } = useAppearancePreference();

  return (
    <DropdownMenuSub>
      <DropdownMenuSubTrigger className="cursor-pointer gap-2">
        <Laptop className="h-4 w-4 shrink-0" />
        <FormattedMessage defaultMessage="Appearance" id="Appearance menu / Label" />
      </DropdownMenuSubTrigger>
      <DropdownMenuSubContent className="w-44">
        <DropdownMenuRadioGroup value={themePreference} onValueChange={(mode) => setTheme(mode as ThemeMode)}>
          {MODES.map(({ mode, Icon, label }) => (
            <DropdownMenuRadioItem key={mode} value={mode} className="cursor-pointer gap-2">
              <Icon className="h-4 w-4 shrink-0" />
              {label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator />
        <DropdownMenuLabel id="appearance-menu-themes">
          <FormattedMessage defaultMessage="Color theme" id="Appearance menu / Color theme" />
        </DropdownMenuLabel>
        <DropdownMenuRadioGroup
          aria-labelledby="appearance-menu-themes"
          value={themePreset}
          onValueChange={(preset) => setThemePreset(preset as ThemePreset)}
        >
          {PRESETS.map(({ preset, label }) => (
            <DropdownMenuRadioItem key={preset} value={preset} className="cursor-pointer gap-2">
              <ThemeSwatch preset={preset} theme={theme} className="h-4 w-4" />
              {label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuSubContent>
    </DropdownMenuSub>
  );
};
