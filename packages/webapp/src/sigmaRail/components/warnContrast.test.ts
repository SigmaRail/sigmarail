import { THEMES, tokenContrast } from '../../tests/utils/tokenContrast';

/** #885, #1385: warning text is readable (4.5:1) in both themes, on every fill Studio puts it on. */
describe.each(THEMES)('warning text in %s', (theme) => {
  it.each(['background', 'card', 'muted', 'warn-soft'])('reads at 4.5:1 or better on %s', (fill) => {
    expect(tokenContrast(theme, 'warn-text', fill)).toBeGreaterThanOrEqual(4.5);
  });
});
