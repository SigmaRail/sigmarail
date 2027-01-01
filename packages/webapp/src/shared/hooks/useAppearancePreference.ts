import { useApolloClient } from '@apollo/client/react';
import { getFragmentData } from '@sb/webapp-api-client/graphql';
import { commonQueryCurrentUserFragment, useCommonQuery } from '@sb/webapp-api-client/providers';
import { useTheme } from '@sb/webapp-core/hooks/useTheme/useTheme';
import { ThemeMode, ThemePreset } from '@sb/webapp-core/providers/themeProvider';
import { useToast } from '@sb/webapp-core/toast/useToast';
import { useCallback, useEffect } from 'react';

import { authUpdateUserProfileMutation } from '../components/auth/editProfileForm/editProfileForm.graphql';

type Appearance = { appearance: ThemeMode; themePreset: ThemePreset };

/**
 * One app's choices on their way to the profile. They are sent one at a time, so the last one made is the last one
 * the server saves. Every copy of the hook shares it, because the menu closes before its choice is saved.
 */
type Saving = { saved: Appearance; waiting: Partial<Appearance>; sending: Partial<Appearance> | null };
const savings = new WeakMap<object, Saving>();

export const useAppearancePreference = () => {
  const client = useApolloClient();
  const { data } = useCommonQuery();
  const profile = getFragmentData(commonQueryCurrentUserFragment, data?.currentUser);
  const { theme, themePreference, themePreset, setTheme, setThemePreset } = useTheme();
  const { toast } = useToast();

  /** A newer choice made here is not yet saved, so the profile's value is behind it. */
  const isUnsaved = useCallback(
    (field: keyof Appearance) => {
      const saving = savings.get(client);
      return !!saving && (field in saving.waiting || field in (saving.sending ?? {}));
    },
    [client]
  );

  useEffect(() => {
    if (isUnsaved('appearance')) return;
    const savedPreference = profile?.appearance;
    if (savedPreference && Object.values(ThemeMode).includes(savedPreference as ThemeMode)) {
      setTheme(savedPreference as ThemeMode);
    }
  }, [profile?.id, profile?.appearance, isUnsaved, setTheme]);

  useEffect(() => {
    if (isUnsaved('themePreset')) return;
    const savedPreset = profile?.themePreset;
    if (savedPreset && Object.values(ThemePreset).includes(savedPreset as ThemePreset)) {
      setThemePreset(savedPreset as ThemePreset);
    }
  }, [profile?.id, profile?.themePreset, isUnsaved, setThemePreset]);

  const save = useCallback(
    async (choice: Partial<Appearance>) => {
      if (!profile) return;

      const current = savings.get(client);
      if (current) {
        current.waiting = { ...current.waiting, ...choice };
        return;
      }

      // Before the first choice, the screen shows what the profile holds.
      const saving: Saving = {
        saved: { appearance: themePreference, themePreset },
        waiting: choice,
        sending: null,
      };
      savings.set(client, saving);

      while (Object.keys(saving.waiting).length > 0) {
        const input = saving.waiting;
        saving.sending = input;
        saving.waiting = {};
        try {
          await client.mutate({ mutation: authUpdateUserProfileMutation, variables: { input } });
          saving.saved = { ...saving.saved, ...input };
        } catch {
          // A newer choice of the same kind is still to be saved, so it stays on screen.
          const undoMode = 'appearance' in input && !('appearance' in saving.waiting);
          const undoPreset = 'themePreset' in input && !('themePreset' in saving.waiting);
          if (undoMode) setTheme(saving.saved.appearance);
          if (undoPreset) setThemePreset(saving.saved.themePreset);
          if (undoMode || undoPreset) {
            toast({
              title: 'Appearance was not saved',
              description: 'SigmaRail went back to your last saved choice. Please try again.',
              variant: 'destructive',
            });
          }
        }
      }
      savings.delete(client);
    },
    [client, profile, setTheme, setThemePreset, themePreference, themePreset, toast]
  );

  const updateAppearance = useCallback(
    (mode: ThemeMode) => {
      setTheme(mode);
      void save({ appearance: mode });
    },
    [save, setTheme]
  );

  const updateThemePreset = useCallback(
    (preset: ThemePreset) => {
      setThemePreset(preset);
      void save({ themePreset: preset });
    },
    [save, setThemePreset]
  );

  return { theme, themePreference, themePreset, setTheme: updateAppearance, setThemePreset: updateThemePreset };
};

export const AppearancePreferenceSync = () => {
  useAppearancePreference();
  return null;
};
