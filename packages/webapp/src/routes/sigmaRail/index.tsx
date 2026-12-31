import { Helmet } from 'react-helmet-async';
import { useLocation } from 'react-router-dom';

import SigmaRailApplication from '../../sigmaRail/App';
import { tabForPath } from '../../sigmaRail/routes';
import { SECTION_NAMES } from '../../sigmaRail/tabs/tabModel';

/** Studio inside the application shell; the browser tab is named after the selected Studio tab. */
export const SigmaRailWorkbench = () => {
  const { pathname } = useLocation();
  return (
    <>
      <Helmet title={SECTION_NAMES[tabForPath(pathname)]} />
      <SigmaRailApplication />
    </>
  );
};

export default SigmaRailWorkbench;
