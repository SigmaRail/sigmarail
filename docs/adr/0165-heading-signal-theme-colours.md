# 0165. One heading colour, three signal colours and five colour themes

- **Status:** Accepted (2026-12-31, after the Architect's review, #1691)
- **Date:** 2026-12-31
- **Context doc:** [System architecture](../architecture/system-architecture.md)
- **Need:** the owner's request of 2026-12-31, quoted and decided in [#1691](https://github.com/SigmaRail/sigmarail/issues/1691): "We need a single heading color", "some basic theming available", and "some clear understanding of when things are negative or positive"
- **Cost:** one short text column on the user profile, and its migration. No ClickHouse tables and no populate time.

## Decision

1. **Headings have one colour.** Every Studio heading uses `text-heading` (the `--heading` token), semibold and at least 12 pixels.
2. **Good, take care and bad have one colour each.** `--positive`, `--caution` and `--negative` each have a text colour and a soft fill (`bg-positive-soft`), with values for light and dark. Gains and losses use the same text colours. The `Signal` component shows one with an icon and words, never the colour alone.
3. **A colour that names something is not a signal.** Chart series, sectors, buy and sell sides, watchlist flags and the query builder's AND, OR and NOT keep their own colours. `studioColours.test.ts` lists the files allowed to use raw greens, reds and ambers.
4. **There are five themes:** Ocean (the default), Forest, Plum, Copper and Neutral. A theme changes the heading, page, card, border and input-border colours, for light and dark, and nothing else. Signal colours are the same in every theme.
5. **The theme is an attribute beside the mode.** The document root carries `data-theme-preset` next to the `dark` class. `styles.css` is the only place that holds the colours.
6. **The profile holds the choice.** `UserProfile.themePreset` is read and written through GraphQL, and the server refuses any other name. The browser keeps a copy and applies it before the first render, as it does for light and dark.
7. **Every pair stays readable.** Headings, signals and body text reach 4.5:1 on each surface they are used on, and muted text reaches 5.5:1, in all ten combinations. `themeContrast.test.ts` reads the values from `styles.css`.

## Why

Headings had the body text's colour and dozens of separate styles, and about 50 files wrote good and bad as raw Tailwind colours, some with no dark value. A fixed list of themes can be checked for contrast in a test; a free colour picker can't. Keeping the signal colours out of the themes means a loss looks the same to everyone.

## Consequences

- New Studio code uses these tokens for headings and for good, caution and bad. A raw green, red or amber fails the test unless the file is on its list with a reason.
- A new theme needs its light and dark blocks in `styles.css`, a name in `ThemePreset` on the server and in `webapp-core`, and a passing contrast test.
- The Market page uses these colours ([#1654](https://github.com/SigmaRail/sigmarail/issues/1654)).
- Chart series colours, fonts and free colour pickers are not part of this.
