import { readFileSync } from 'fs';
import { join } from 'path';

/** WCAG contrast between two of Studio's theme colours, read from `styles.css`. */
const CSS = readFileSync(join(__dirname, '../../styles.css'), 'utf-8');
type Rgb = [number, number, number];

const PRESETS = ['forest', 'plum', 'copper', 'neutral'];

/** Every theme in light and dark, as its selector. `:root` and `.dark` are the default theme, ocean. */
export const THEMES = [':root', '.dark'].flatMap((mode) => [
  mode,
  ...PRESETS.map((preset) => `${mode === '.dark' ? mode : ''}[data-theme-preset='${preset}']`),
]);

/** The token as the theme paints it: its own value, or the one it takes from the light or dark default. */
function color(theme: string, name: string): Rgb {
  const base = theme.startsWith('.dark') ? '.dark' : ':root';
  const value = [theme, base].map((selector) => {
    const start = CSS.search(new RegExp(`\n  ${selector.replace(/[.[\]]/g, '\\$&')}(,| \\{)`));
    if (start < 0) throw new Error(`styles.css has no ${selector} block`);
    const block = CSS.slice(start, CSS.indexOf('\n  }', start));
    return block.match(new RegExp(`--${name}: ([\\d.]+) ([\\d.]+)% ([\\d.]+)%;`));
  });
  const match = value[0] ?? value[1];
  if (!match) throw new Error(`styles.css has no --${name} in ${base}`);
  const [, h, s, l] = match.map(Number);
  const a = (s / 100) * Math.min(l / 100, 1 - l / 100);
  const channel = (n: number) => {
    const k = (n + h / 30) % 12;
    return l / 100 - a * Math.max(-1, Math.min(k - 3, 9 - k, 1));
  };
  return [channel(0), channel(8), channel(4)];
}

const luminance = (rgb: Rgb) => {
  const [r, g, b] = rgb.map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};

/** The token as painted; `positive/25` is that token at 25% over the page. */
function painted(theme: string, paint: string): Rgb {
  const [name, percent] = paint.split('/');
  const top = color(theme, name);
  if (!percent) return top;
  const under = color(theme, 'background');
  return top.map((channel, i) => under[i] + (channel - under[i]) * (Number(percent) / 100)) as Rgb;
}

/** `theme` is one of `THEMES`; `one` and `other` are token names without the leading `--`, or `token/percent`. */
export function tokenContrast(theme: string, one: string, other: string): number {
  const [low, high] = [luminance(painted(theme, one)), luminance(painted(theme, other))].sort((x, y) => x - y);
  return (high + 0.05) / (low + 0.05);
}
