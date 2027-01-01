import { useMutation } from '@apollo/client/react';
import { getFragmentData } from '@sb/webapp-api-client/graphql';
import { commonQueryCurrentUserFragment, useCommonQuery } from '@sb/webapp-api-client/providers';
import { useTheme } from '@sb/webapp-core/hooks/useTheme/useTheme';
import { ThemeMode, ThemePreset } from '@sb/webapp-core/providers/themeProvider';
import { useToast } from '@sb/webapp-core/toast/useToast';
import { useCallback, useEffect } from 'react';

import { authUpdateUserProfileMutation } from '../components/auth/editProfileForm/editProfileForm.graphql';

export const useAppearancePreference = () => {
  const { data } = useCommonQuery();
  const profile = getFragmentData(commonQueryCurrentUserFragment, data?.currentUser);
  const { theme, themePreference, themePreset, setTheme, setThemePreset } = useTheme();
  const [updateUserProfile] = useMutation(authUpdateUserProfileMutation);
  const { toast } = useToast();

  useEffect(() => {
    const savedPreference = profile?.appearance;
    if (savedPreference && Object.values(ThemeMode).includes(savedPreference as ThemeMode)) {
      setTheme(savedPreference as ThemeMode);
    }
  }, [profile?.id, profile?.appearance, setTheme]);

  useEffect(() => {
    const savedPreset = profile?.themePreset;
    if (savedPreset && Object.values(ThemePreset).includes(savedPreset as ThemePreset)) {
      setThemePreset(savedPreset as ThemePreset);
    }
  }, [profile?.id, profile?.themePreset, setThemePreset]);

  const save = useCallback(
    (input: { appearance: ThemeMode } | { themePreset: ThemePreset }) => {
      if (!profile) return;

      void updateUserProfile({ variables: { input } }).catch((error: unknown) => {
        toast({
          title: 'Appearance was not saved',
          description: error instanceof Error ? error.message : 'Please try again.',
          variant: 'destructive',
        });
      });
    },
    [profile, toast, updateUserProfile]
  );

  const updateAppearance = useCallback(
    (mode: ThemeMode) => {
      setTheme(mode);
      save({ appearance: mode });
    },
    [save, setTheme]
  );

  const updateThemePreset = useCallback(
    (preset: ThemePreset) => {
      setThemePreset(preset);
      save({ themePreset: preset });
    },
    [save, setThemePreset]
  );

  return { theme, themePreference, themePreset, setTheme: updateAppearance, setThemePreset: updateThemePreset };
};

export const AppearancePreferenceSync = () => {
  useAppearancePreference();
  return null;
};
