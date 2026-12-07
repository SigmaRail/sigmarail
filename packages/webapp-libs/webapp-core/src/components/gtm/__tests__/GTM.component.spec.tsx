import { render } from '@testing-library/react';

import { ENV } from '../../../config/env';
import { GTM } from '../GTM.component';

const analyticsScripts = () =>
  Array.from(document.querySelectorAll('script')).filter(
    (script) => script.src.includes('googletagmanager') || script.innerHTML.includes('gtag(')
  );

describe('GTM: Component', () => {
  const originalTrackingId = ENV.GOOGLE_ANALYTICS_TRACKING_ID;

  afterEach(() => {
    ENV.GOOGLE_ANALYTICS_TRACKING_ID = originalTrackingId;
  });

  it.each([undefined, '', '   ', 'undefined', 'null'])(
    'adds no analytics script when the tracking id is %p',
    (trackingId) => {
      ENV.GOOGLE_ANALYTICS_TRACKING_ID = trackingId;

      render(<GTM />);

      expect(analyticsScripts()).toHaveLength(0);
    }
  );

  it('adds the tag script for an explicitly configured tracking id and removes it on unmount', () => {
    ENV.GOOGLE_ANALYTICS_TRACKING_ID = 'G-TEST123';

    const { unmount } = render(<GTM />);

    const [script] = analyticsScripts();
    expect(script.src).toBe('https://www.googletagmanager.com/gtag/js?id=G-TEST123');
    expect(analyticsScripts()).toHaveLength(2);

    unmount();

    expect(analyticsScripts()).toHaveLength(0);
  });
});
