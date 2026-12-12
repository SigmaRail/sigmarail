type Address = { pathname: string; search: string; hash: string };

/**
 * Where an address goes when its first segment is not an available language, or null when it
 * already starts with one.
 *
 * A first segment that names a page (`/strategies/abc`) means the address has no language, so
 * the default language goes in front of it. Any other first segment (`/false/strategies`) sits
 * where the language goes, so the default language replaces it. Query and hash are kept.
 */
export function languageRedirect(
  { pathname, search, hash }: Address,
  available: ReadonlySet<string>,
  defaultLocale: string,
  pageSegments: ReadonlySet<string>
): string | null {
  const [, first = '', ...rest] = pathname.split('/');
  if (available.has(first)) return null;
  const page = pageSegments.has(first) ? [first, ...rest] : rest;
  return `/${defaultLocale}/${page.join('/')}${search}${hash}`;
}

/** The first path segment of every page in a routes config (nested configs included). */
export function pageSegmentsOf(config: object): string[] {
  const segments = new Set<string>();
  const visit = (value: unknown) => {
    if (typeof value === 'string') {
      const first = value.replace(/^\/+/, '').split('/')[0];
      if (first && !first.startsWith(':') && first !== '*') segments.add(first);
    } else if (value && typeof value === 'object') {
      Object.values(value).forEach(visit);
    }
  };
  visit(config);
  return [...segments];
}
