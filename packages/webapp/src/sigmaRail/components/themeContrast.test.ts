import { THEMES, tokenContrast } from '../../tests/utils/tokenContrast';

/** #885, #1385, #1691: text is readable in all ten theme and mode combinations, on every fill Studio puts it on. */
const SURFACES = ['background', 'card', 'popover', 'muted', 'secondary', 'accent'];
const SOFT = ['positive-soft', 'caution-soft', 'negative-soft'];

it('covers five themes in light and dark', () => {
  expect(THEMES).toHaveLength(10);
  expect(new Set(THEMES).size).toBe(10);
});

describe.each(THEMES)('in %s', (theme) => {
  describe.each(['foreground', 'heading', 'positive', 'caution', 'negative', 'info-text'])('%s text', (text) => {
    it.each([...SURFACES, ...SOFT])('reads at 4.5:1 or better on %s', (fill) => {
      expect(tokenContrast(theme, text, fill)).toBeGreaterThanOrEqual(4.5);
    });
  });

  it.each([...SURFACES, ...SOFT])('has muted text at 5.5:1 or better on %s', (fill) => {
    expect(tokenContrast(theme, 'muted-foreground', fill)).toBeGreaterThanOrEqual(5.5);
  });
});

it('keeps the neutral theme black and white: 17.94:1 in light and 18.96:1 in dark', () => {
  expect(tokenContrast("[data-theme-preset='neutral']", 'heading', 'background')).toBeCloseTo(17.94, 2);
  expect(tokenContrast(".dark[data-theme-preset='neutral']", 'heading', 'background')).toBeCloseTo(18.96, 2);
});
