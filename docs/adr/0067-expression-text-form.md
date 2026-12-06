# 0067. Expressions have one canonical text form, parsed and formatted in the Spec

- **Status:** Proposed
- **Date:** 2026-12-05
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 3.1–3.2
- **Need:** principle 8 and #33 requirement 10. Agents can write expressions only as JSON trees, and Studio's one text box runs in the browser and emits the legacy `col`/`formula` nodes that 0004 removes. The scope critic found no M3-path gap (verdict `LATER`); see the PR.
- **Cost:** no tables or data. Adds a Spec parser and formatter, text spans on diagnostics, help text on every node class, two GraphQL operations and two MCP tools. Replaces the Studio text box, `formulaParser.ts`, and the four expression editors that use it.

## Decision

1. The JSON tree is still the only form that is stored, compiled and captured. Text is a view of it: `parse(text) → tree` and `format(tree) → text`. Each tree has exactly one canonical text, and `parse(format(t)) == t` for every valid tree.
2. The parser and formatter live in `sigmarail_spec.lang`, next to the nodes. A node class with no text spelling fails a coverage test.
3. `Diagnostic(code, path, message)` gains an optional `span` (start and end). The parser builds a map from path to span, so errors from `check` also point into the text.
4. Every node class declares `title`, `summary` and at least one text `example`. The authoring data serves them, and a test requires them.
5. The backend offers one operation that parses and checks (text, optional site, optional document `defs`/`params` → tree, result type, diagnostics) and one that formats (tree → text). Studio and SigmaRail MCP both call them, following 0038's validate-without-saving pattern. Studio keeps no parser of its own.
6. Spelling:
   - infix `+ - * / ^`;
   - comparisons `> >= < <= == !=`. A single `=` is read as `==` and always formatted as `==` (owner, 2026-12-05);
   - `and`, `or`, `not`. `not` binds tighter than `and`, and `and` binds tighter than `or`;
   - `x in (…)`;
   - function calls for `min max abs coalesce is_known if rank as_raw` and for the 0039 history nodes, such as `lag(px.close, 1)`;
   - `param.x` and `def.x`;
   - string literals in double quotes.
7. **Field names keep their source prefix** (owner, 2026-12-05). A field is written with the prefix of its source table, such as `px.close` or `rt.rs_rating`. There is no generic `row.` and no bare name. How a prefix maps to the tree is **open**. In this record, `px.` names version 1's one query source, `ref{ns:"row"}`. If the tree should name each source by its own prefix, that redefines 0004's namespaces and needs its own record and the owner's yes.
8. **Unary minus** adds no node. A minus sign directly before a number literal is part of the literal: `-5` is the constant `-5`. Before anything else, `-x` is stored as `sub(0, x)`, and the formatter writes `sub(0, x)` back as `-x`. When `x` is a number literal it writes `0 - 5` instead, so that `-5` keeps meaning the constant and every tree still has one text. `mul(-1, x)` was rejected because it gives `-0.0` when `x` is 0, which would then format as `-0`.

## Why

ADR 0004 gave SigmaRail one grammar, but only as JSON. Text that is a two-way view of that grammar keeps one stored form (principle 6), and gives people and agents the same parser and the same checks (principle 8). An error can point to the place in the text that caused it.

## Consequences

- Build order, as one `design` tracker issue once this record is accepted:
  - (a) the Spec parser, formatter, spans and help text, with a round-trip property test over `NODE_TYPES`;
  - (b) the GraphQL operations and MCP tools, verified live;
  - (c) a generated `EXPRESSIONS.md` for the unified grammar;
  - (d) the Studio editor, which replaces `formulaParser.ts`.
- Not decided here:
  - `let` bindings (document `defs` already cover them);
  - a library of expressions shared across documents (0039 promotes widely used expressions to stored metrics);
  - natural-language drafting;
  - a `date` result type.
