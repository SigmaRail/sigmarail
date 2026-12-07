import { readFileSync } from 'fs';
import { join } from 'path';

// The installed Studio app (#477): manifest and home-screen tags in public/ and index.html.
const webappRoot = join(__dirname, '..', '..', '..');
const manifest = JSON.parse(readFileSync(join(webappRoot, 'public', 'manifest.json'), 'utf8'));
const indexHtml = readFileSync(join(webappRoot, 'index.html'), 'utf8');

const metaContent = (name: string) =>
  indexHtml.match(new RegExp(`<meta name="${name}" content="([^"]*)"`))?.[1];

describe('Studio app manifest (#477)', () => {
  it('names the installed app SigmaRail Studio, short name Studio', () => {
    expect(manifest.name).toBe('SigmaRail Studio');
    expect(manifest.short_name).toBe('Studio');
  });

  it('asks for tabbed mode and falls back to a standalone window', () => {
    expect(manifest.display_override).toEqual(['tabbed', 'standalone']);
    expect(manifest.display).toBe('standalone');
  });

  it('opens at the app root and owns every Studio address', () => {
    expect(manifest.id).toBe('/');
    expect(manifest.start_url).toBe('/');
    expect(manifest.scope).toBe('/');
  });

  it("matches the page's theme colour, so a regular browser's toolbar is unchanged", () => {
    expect(manifest.theme_color).toBe(metaContent('theme-color'));
  });

  it('lists icons that exist in public/', () => {
    expect(manifest.icons.length).toBeGreaterThan(0);
    for (const icon of manifest.icons) {
      expect(() => readFileSync(join(webappRoot, 'public', icon.src))).not.toThrow();
    }
  });

  it('carries the Apple home-screen tags', () => {
    expect(metaContent('apple-mobile-web-app-capable')).toBe('yes');
    expect(metaContent('apple-mobile-web-app-title')).toBe('Studio');
    const touchIcon = indexHtml.match(/<link rel="apple-touch-icon"[^>]*href="([^"]+)"/)?.[1];
    expect(touchIcon).toBeDefined();
    expect(() => readFileSync(join(webappRoot, 'public', touchIcon as string))).not.toThrow();
  });

  it('keeps no template name', () => {
    expect(JSON.stringify(manifest)).not.toMatch(/Apptension/);
    expect(indexHtml).not.toMatch(/Apptension Boilerplate/);
  });
});
