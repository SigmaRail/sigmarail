import { readFileSync } from 'fs';
import { join } from 'path';

/** #885, #1385: warning text is readable (4.5:1) in both themes, on every fill Studio puts it on. */
const CSS = readFileSync(join(__dirname, '../../styles.css'), 'utf-8');
type Rgb = [number, number, number];

function color(theme: string, name: string): Rgb {
  const block = CSS.slice(CSS.indexOf(`${theme} {`));
  const [, h, s, l] = block.match(new RegExp(`--${name}: ([\\d.]+) ([\\d.]+)% ([\\d.]+)%;`))!.map(Number);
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

function contrast(one: Rgb, other: Rgb): number {
  const [low, high] = [luminance(one), luminance(other)].sort((x, y) => x - y);
  return (high + 0.05) / (low + 0.05);
}

describe.each([':root', '.dark'])('warning text in %s', (theme) => {
  it.each(['background', 'card', 'muted', 'warn-soft'])('reads at 4.5:1 or better on %s', (fill) => {
    expect(contrast(color(theme, 'warn-text'), color(theme, fill))).toBeGreaterThanOrEqual(4.5);
  });
});
