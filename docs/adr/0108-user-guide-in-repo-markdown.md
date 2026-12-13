# 0108. The user guide is Markdown in `docs/guide/`, and its glossary is generated from the Spec

- **Status:** Accepted, 2026-12-12 (#1117; the owner accepted it over the scope critic's LATER: "Accept and merge")
- **Date:** 2026-12-12
- **Context doc:** [contracts.md](../architecture/contracts.md), "Generated and copied files"; follows [0083](0083-served-glossary.md) (the served glossary). Issue #1116.
- **Need:** the owner, 2026-12-12 (#1116): "I want to start a user guide on a separate track, but I'm not convinced of using Docusaurus if we have github available." The repository documents the code but has no page that shows a person how to use SigmaRail.
- **Cost:** one generator script (standard library), one CI step, one generated page of 78 entries; each guide page is maintained by hand as Studio and MCP change. No stored data.

## Decision

1. **Where it lives.** The user guide is plain Markdown in `docs/guide/`, one page per task a person does (get started, screen, write a strategy slot by slot, run and read a backtest, paper trading, use SigmaRail MCP from an agent). GitHub renders it; it changes only by pull request, like code.
2. **Who reads it.** People using Studio or SigmaRail MCP. How the code works stays in `docs/architecture/` and the records; the guide links to them only where a reader needs to go deeper.
3. **Generated pages.** A page whose content the Spec already serves is generated, not written: `docs/guide/glossary.md` is written by `tools/generate_guide_glossary.py` from `packages/sigmarail-spec/glossary.json`, and CI fails when it drifts. It shows term, definition, example and related terms; `records` and `fields` stay in the served glossary.
4. **Publishing.** For now, GitHub's rendering is the site. A static site, when wanted, is MkDocs Material on GitHub Pages, built from the same files by a workflow; nothing moves.
5. **Not used:** the GitHub Wiki, and the Docusaurus site in `packages/internal/docs`.

## Why

The guide states what the runtime does, so it needs the same review and checks as the code and the served text (0082, 0083); a page Studio and the guide both show must not say two things. Rejected: the GitHub Wiki, a separate repository with no pull requests or CI; Docusaurus, a Node site to maintain whose existing pages are the boilerplate's, not SigmaRail's; Jekyll on Pages, weaker navigation and search than MkDocs for the same build.

## Consequences

- A guide page follows the served-text rules: no issue numbers, record numbers or raw field names in text a person reads, and no claim the runtime does not make.
- A change to `glossary.json` regenerates `docs/guide/glossary.md` in the same pull request.
- A later page that repeats served Spec text (slot profiles, 0090) is generated the same way, with its own row in contracts.md.
- Retiring `packages/internal/docs` is a separate issue.
