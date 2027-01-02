import { RadioGroup, RadioGroupItem } from '@sb/webapp-core/components/ui/radio-group';
import { ThemeMode, ThemePreset } from '@sb/webapp-core/providers/themeProvider';
import { FormattedMessage } from 'react-intl';

import { useAppearancePreference } from '../../hooks/useAppearancePreference';
import { MODES, PRESETS, ThemeSwatch } from './appearanceOptions';

const OPTION =
  'flex min-h-11 cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm hover:bg-accent-soft has-[[data-state=checked]]:border-heading';

/** The person's light or dark mode and colour theme. Each choice applies at once and is saved on the profile. */
export const AppearanceSettings = () => {
  const { theme, themePreference, themePreset, setTheme, setThemePreset } = useAppearancePreference();

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <h4 id="appearance-mode" className="text-sm font-semibold text-heading">
          <FormattedMessage defaultMessage="Light or dark" id="Appearance settings / Mode" />
        </h4>
        <RadioGroup
          aria-labelledby="appearance-mode"
          className="grid-cols-1 sm:grid-cols-3"
          value={themePreference}
          onValueChange={(mode) => setTheme(mode as ThemeMode)}
        >
          {MODES.map(({ mode, Icon, label }) => (
            <label key={mode} htmlFor={`appearance-${mode}`} className={OPTION}>
              <RadioGroupItem id={`appearance-${mode}`} value={mode} />
              <Icon aria-hidden className="h-4 w-4 shrink-0" />
              {label}
            </label>
          ))}
        </RadioGroup>
      </div>
      <div className="space-y-2">
        <h4 id="appearance-theme" className="text-sm font-semibold text-heading">
          <FormattedMessage defaultMessage="Color theme" id="Appearance menu / Color theme" />
        </h4>
        <RadioGroup
          aria-labelledby="appearance-theme"
          className="grid-cols-2 sm:grid-cols-5"
          value={themePreset}
          onValueChange={(preset) => setThemePreset(preset as ThemePreset)}
        >
          {PRESETS.map(({ preset, label }) => (
            <label key={preset} htmlFor={`appearance-${preset}`} className={OPTION}>
              <RadioGroupItem id={`appearance-${preset}`} value={preset} />
              <ThemeSwatch preset={preset} theme={theme} />
              {label}
            </label>
          ))}
        </RadioGroup>
      </div>
    </div>
  );
};
