import { join } from 'path';

import { Config } from 'tailwindcss';

module.exports = {
  content: [
    './index.html',
    join(__dirname, 'src/**/*!(*.stories|*.spec).{js,ts,jsx,tsx}'),
    // AppTension's shared primitives (including Dialog) are imported directly from
    // sibling libraries. Include them explicitly so Tailwind emits their utility
    // classes even when Nx's dependency graph doesn't discover a library edge.
    join(__dirname, '../webapp-libs/*/src/**/*.{js,ts,jsx,tsx}'),
  ],
  theme: {
    extend: {
      colors: {
        surface: {
          DEFAULT: 'hsl(var(--background))',
          raised: 'hsl(var(--card))',
          sunk: 'hsl(var(--muted))',
        },
        ink: {
          DEFAULT: 'hsl(var(--foreground))',
          muted: 'hsl(var(--muted-foreground))',
          faint: 'hsl(var(--muted-foreground))',
        },
        line: {
          DEFAULT: 'hsl(var(--border))',
          strong: 'hsl(var(--ring))',
        },
        accent: {
          DEFAULT: 'hsl(var(--primary))',
          soft: 'hsl(var(--accent))',
          muted: 'hsl(var(--muted-foreground))',
          foreground: 'hsl(var(--primary-foreground))',
        },
        warn: {
          DEFAULT: 'hsl(38 92% 42%)',
          soft: 'hsl(var(--caution-soft) / <alpha-value>)',
        },
        danger: {
          DEFAULT: 'hsl(var(--destructive))',
          soft: 'hsl(var(--negative-soft) / <alpha-value>)',
        },
        heading: 'hsl(var(--heading) / <alpha-value>)',
        // Good, take care and bad. `warn` and `danger` above and below paint with the same colours (#1691).
        positive: {
          DEFAULT: 'hsl(var(--positive) / <alpha-value>)',
          soft: 'hsl(var(--positive-soft) / <alpha-value>)',
        },
        caution: {
          DEFAULT: 'hsl(var(--caution) / <alpha-value>)',
          soft: 'hsl(var(--caution-soft) / <alpha-value>)',
        },
        negative: {
          DEFAULT: 'hsl(var(--negative) / <alpha-value>)',
          soft: 'hsl(var(--negative-soft) / <alpha-value>)',
        },
        highlight: {
          DEFAULT: 'hsl(var(--ring))',
          soft: 'hsl(var(--ring) / 0.12)',
        },
      },
      // Text only: `bg-` and `border-` keep the fill, and a filled button its `-foreground` text.
      textColor: {
        danger: { DEFAULT: 'hsl(var(--negative) / <alpha-value>)' },
        warn: { DEFAULT: 'hsl(var(--caution) / <alpha-value>)' },
        info: { DEFAULT: 'hsl(var(--info-text) / <alpha-value>)' },
        destructive: { DEFAULT: 'hsl(var(--negative) / <alpha-value>)' },
      },
      boxShadow: {
        panel: '0 1px 0 rgb(15 23 42 / 0.06)',
      },
    },
  },
  plugins: [],
  presets: [require('../../tailwind.workspace-preset')],
} as Config;
