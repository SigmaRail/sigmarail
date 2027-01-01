import { Alert, AlertDescription, AlertTitle } from '@sb/webapp-core/components/ui/alert';
import { render, screen } from '@testing-library/react';
import type { Config } from 'tailwindcss';
import resolveConfig from 'tailwindcss/resolveConfig';

import * as tailwindConfig from '../../../tailwind.config';
import { THEMES, tokenContrast } from '../../tests/utils/tokenContrast';

/**
 * #1491: an error or info notice can be read (4.5:1) in both themes, on the page and on a card. The colours
 * are read from the shared alert's own classes and followed through Studio's Tailwind theme to the token each
 * one paints with, so a class that names a fixed colour, or a token that is too dim, fails here.
 */
const textColors = resolveConfig(tailwindConfig as unknown as Config).theme.textColor as Record<string, unknown>;

const token = (className: string, pattern: RegExp) => {
  const name = className.match(pattern)![1];
  const entry = textColors[name] as string | { DEFAULT: string } | undefined;
  const value = typeof entry === 'string' ? entry : entry?.DEFAULT;
  return /^hsl\(var\(--([\w-]+)\)/.exec(value ?? '')?.[1] ?? `${name} is not a theme token`;
};

const colors = (variant: 'destructive' | 'info') => {
  render(
    <Alert variant={variant}>
      <AlertTitle>Title</AlertTitle>
      <AlertDescription>Description</AlertDescription>
    </Alert>
  );
  const alert = screen.getByRole('alert');
  return {
    alert,
    text: token(alert.className, /(?:^| )text-([\w/-]+)/),
    icon: token(alert.className, /\[&>svg\]:text-(?!foreground)([\w/-]+)/),
  };
};

describe.each(['destructive', 'info'] as const)('a %s notice', (variant) => {
  it('sets no colour or opacity of its own on its title or description', () => {
    const { alert } = colors(variant);
    const inner = `${screen.getByText('Title').className} ${screen.getByText('Description').className}`;
    expect(`${alert.className} ${inner}`).not.toMatch(/opacity-|dark:text-/);
    expect(inner).not.toMatch(/(?:^| )text-(?!sm\b|inherit\b)/);
  });

  describe.each(THEMES)('in %s', (theme) => {
    it.each(['background', 'card'])('has text and an icon that read at 4.5:1 or better on %s', (fill) => {
      const { text, icon } = colors(variant);
      expect(tokenContrast(theme, text, fill)).toBeGreaterThanOrEqual(4.5);
      expect(tokenContrast(theme, icon, fill)).toBeGreaterThanOrEqual(4.5);
    });
  });
});

it('measures error text on the page at 6.82:1 in the light theme and 8.03:1 in the dark', () => {
  const { text } = colors('destructive');
  expect(text).toBe('negative');
  expect(tokenContrast(':root', text, 'background')).toBeCloseTo(6.82, 2);
  expect(tokenContrast('.dark', text, 'background')).toBeCloseTo(8.03, 2);
});

it('measures info text on the page at 6.41:1 in the light theme and 7.58:1 in the dark', () => {
  const { text } = colors('info');
  expect(text).toBe('info-text');
  expect(tokenContrast(':root', text, 'background')).toBeCloseTo(6.41, 2);
  expect(tokenContrast('.dark', text, 'background')).toBeCloseTo(7.58, 2);
});
