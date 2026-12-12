import { useAvailableLocales, useLocales } from '@sb/webapp-core/hooks';
import { useEffect, useMemo } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

import { STUDIO_PAGE_SEGMENTS } from '../../../../sigmaRail/routes';
import { RoutesConfig } from '../../../config/routes';
import { languageRedirect, pageSegmentsOf } from './languageRedirect';

const PAGE_SEGMENTS: ReadonlySet<string> = new Set([...pageSegmentsOf(RoutesConfig), ...STUDIO_PAGE_SEGMENTS]);

/**
 * The language the app renders in: the address's first segment when it is a language the app
 * offers, otherwise null while the address is checked or moved.
 *
 * While the available-locales list loads, a built-in language renders at once and anything else
 * waits. Nothing is redirected or stored until the list has loaded (or failed, which leaves the
 * built-in list). Then an address whose first segment is not an available language goes to the
 * same page under the default language, keeping its query and hash (#1087), and only an
 * available language is stored.
 */
export const useRouteLanguage = (): string | null => {
  const location = useLocation();
  const navigate = useNavigate();
  const { setLanguage } = useLocales();
  const { locales, defaultLocale, isLoading } = useAvailableLocales();

  const available = useMemo(
    () => new Set([...locales.map((locale) => locale.code), defaultLocale]),
    [locales, defaultLocale]
  );

  const segment = location.pathname.split('/')[1] ?? '';
  // While loading, `locales` is the built-in list.
  const isAvailable = available.has(segment);
  const isConfirmed = !isLoading && isAvailable;
  const target = isLoading ? null : languageRedirect(location, available, defaultLocale, PAGE_SEGMENTS);

  useEffect(() => {
    if (isConfirmed) setLanguage(segment);
  }, [isConfirmed, segment, setLanguage]);

  useEffect(() => {
    if (target) navigate(target, { replace: true });
  }, [target, navigate]);

  return isAvailable && !target ? segment : null;
};
