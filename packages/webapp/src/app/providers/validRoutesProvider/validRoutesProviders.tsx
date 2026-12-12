import { TooltipProvider } from '@sb/webapp-core/components/ui/tooltip';
import { Locale } from '@sb/webapp-core/config/i18n';
import { ResponsiveThemeProvider, DynamicIntlProvider } from '@sb/webapp-core/providers';
import { Toaster } from '@sb/webapp-core/toast';
import { CurrentTenantProvider } from '@sb/webapp-tenants/providers';
import { Helmet } from 'react-helmet-async';
import { useIntl } from 'react-intl';
import { Outlet } from 'react-router-dom';

import { Layout } from '../../../shared/components/layout';
import { useRouteLanguage } from './useRouteLanguage';

/**
 * Component to render the page title using useIntl (must be inside IntlProvider)
 */
const PageTitle = () => {
  const intl = useIntl();
  const pageTitle = intl.formatMessage({
    defaultMessage: 'SigmaRail Studio',
    id: 'App / Page title',
  });

  return <Helmet titleTemplate={`%s - ${pageTitle}`} defaultTitle={pageTitle} />;
};

/**
 * Provides validated routes context with locale, theme, and tenant providers.
 */
export const ValidRoutesProviders = () => {
  // Null until the address starts with a language the app offers; an address that does not is
  // moved to the default language first (#1087).
  const activeLanguage = useRouteLanguage();
  if (!activeLanguage) {
    return null;
  }

  return (
    <DynamicIntlProvider locale={activeLanguage as Locale}>
      <>
        <PageTitle />

        <ResponsiveThemeProvider>
          <CurrentTenantProvider>
            <TooltipProvider>
              <Layout>
                <Outlet />
              </Layout>
            </TooltipProvider>
          </CurrentTenantProvider>
        </ResponsiveThemeProvider>

        <Toaster />
      </>
    </DynamicIntlProvider>
  );
};
