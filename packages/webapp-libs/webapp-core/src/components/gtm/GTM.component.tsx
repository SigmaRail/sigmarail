import { useEffect } from 'react';

import * as analytics from '../../services/analytics';

/**
 * Loads Google's tag script only when a tracking id is explicitly configured
 * (VITE_GOOGLE_ANALYTICS_TRACKING_ID). With no id, Studio contacts no analytics host.
 */
export const GTM = () => {
  const trackingId = analytics.isAvailable() ? analytics.getTrackingId() : undefined;

  useEffect(() => {
    if (!trackingId) return;

    const script = document.createElement('script');
    const initScript = document.createElement('script');

    script.src = `https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(trackingId)}`;
    script.async = true;

    initScript.innerHTML = `
        window.dataLayer = window.dataLayer || [];
        function gtag(){window.dataLayer.push(arguments);}
        gtag('js', new Date());
        gtag('config', ${JSON.stringify(trackingId)});
      `;

    document.body.appendChild(script);
    document.body.appendChild(initScript);

    return () => {
      document.body.removeChild(script);
      document.body.removeChild(initScript);
    };
  }, [trackingId]);

  return null;
};
