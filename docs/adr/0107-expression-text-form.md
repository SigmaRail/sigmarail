# 0107. Version 3 expressions have one exact text form, parsed and printed in the Spec; the Expression editor edits conditions as that text

- **Status:** Accepted (owner, 2026-12-12)
- **Date:** 2026-12-12
- **Amended:** 2026-12-13 (#1093), rule 9, the wording of the refusal: it now reads "close needs its table name. Write it as px.close.", the designer's agreed text (#1095), shipped in #1131 (`_needs_table` in `lang/text.py`). It covers every unprefixed field and has no backticks. A correction of the example; the rule is unchanged.
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md) sections 3.1–3.2 and 4.4; [contracts.md](../architecture/contracts.md), "Expression nodes and evaluation". Builds on [0004](0004-one-expression-grammar.md), [0029](0029-application-boundaries.md), [0038](0038-v3-validate-in-mcp.md), [0088](0088-expression-node-text.md). Replaces the unaccepted [0067](https://github.com/SigmaRail/sigmarail/pull/372) (PR 372, closed).
- **Need:** the owner's decision of 2026-12-12 on [#1091](https://github.com/SigmaRail/sigmarail/issues/1091), "Owner decision needed" item 1, option (a): the expression dialog "uses a number of look-ups and validation to make sure that an expression is correct when you're editing it ... a way to express that syntax in the same AST as the expressions for the screener". Builds the Universe page (#1091) on the M3 path.
- **Cost:** none stored. One Spec module and its tests, two GraphQL fields and two MCP operations, a dialog mode. Retires the Universe tree editor (`UniverseTreeEditor.tsx`) for version 3 conditions. A new node type must carry its spelling in the same change.

## Decision

1. **The tree is stored; text is a view.** `parse_text(text) -> tree` and `print_text(tree) -> text` live in `sigmarail_spec/lang/text.py`, beside the nodes. Nothing else parses or prints expressions.
2. **Spelling** (one line, one space around binary operators; whitespace is otherwise free):

| Nodes | Text |
|---|---|
| `lit` | `5`, `5.0`, `1e-07` (an int and a float stay different), `"text"` (`\"`, `\\`, `\n`), `true`, `false`. A `-` directly before a number, where an operand is expected, belongs to the literal; after an operand it is subtraction (`x -3` is `x - 3`). |
| `ref` | A query-source field is written with its source table's prefix: `px.close`, `rt.<field>`, `fd.<field>`, `st.<field>`, `ow.<field>` (rule 9). There is no `row.` and no bare name. Every other namespace is written as the tree names it (`param.n`, `pos.entry_price`, `def.trend`). A `def` is never expanded. |
| `gt gte lt lte eq neq` | `> >= < <= == !=`; a single `=` is read as `==` and never printed. |
| `in` | `x in (1, 2, "a")`, literals only, as the node holds them. |
| `all`, `any`, `not` | `a and b and c`, `a or b`, `not a`. A chain is one node; a same-operator child in parentheses is a nested node and prints with them. One item: `all(a)`, `any(a)`. |
| `add sub mul div` | `+ - * /`, left-associative binary nodes. |
| `min max coalesce abs pow is_known if as_raw` | calls in field order: `pow(base, exponent)`, `if(when, then, otherwise)`. |
| `rank` | `rank(of, desc)`, `rank(of, asc, within=px.sector)` |
| `lag window count since value_at` | `lag(of, sessions)`, `window(mean, of, sessions)`, `count(when, sessions)`, `since(when, sessions)`, `value_at(when, of, sessions)` |

   Precedence, loosest first: `or`, `and`, `not`, comparison and `in`, `+ -`, `* /`. The printer parenthesizes only where the tree needs it. Unary minus has no node: `-x` is refused with "write 0 - x"; `sub(0, x)` prints `0 - x`.
3. **Exact, never silent.** `print_text` re-parses its own output and returns text only when it gives an equal tree. A tree it can't write (a future node with no spelling, a document value that isn't a valid node) returns `writable: false` and a reason. A client shows such a condition read-only, as its sentence (`describe()`) and the reason, with no Save. Nothing rewrites it.
4. **The Spec tests it.** Over every class in `NODE_TYPES` (a node with no spelling fails), over every Universe query and rule `when` in the shipped examples and templates, and over trees mixing any/all/not, `param`, `def` and nested history nodes: text → tree → text is identical for canonical text, and tree → text → tree is equal for every writable tree.
5. **Checking is the existing checking.** `check_text(text, site, document)` parses, then runs the check the document runs at that site: `check_query`'s for a Universe `where`, field, sort key or limit; `validate_rules`'s for a rule `when` in a slot (its namespaces, `FieldCatalog` and `check_expr`). It reuses those functions and adds no rule. `Diagnostic` gains an optional text span, carried through the sites that rebuild diagnostics (`_rebase` in `rules/validate.py`, `prefixed` in `document.py`, `_check` in `lang/query.py`); a parse error has one too. The answer is `{tree, result_type, diagnostics}`.
6. **Served, not ported (0029, principle 8).** The backend adds `sigmarailExpressionParse(text, site, document)` and `sigmarailExpressionPrint(expression)`, and the MCP one operation each. They read only and take `tenantId` with the tenant check every SigmaRail field applies (0104 rule 1). Studio holds no parser or printer: it debounces calls. Autocomplete and field help read what `sigmarailStrategyAuthoring` serves already (fields per namespace, node titles and examples from 0088, the slot's namespaces), plus the document's own `params` and `defs`.
7. **The dialog edits a version 3 condition as this text.** Opening prints the node; the dialog shows result type and diagnostics beside the text and keeps the text on an error. Save is enabled only when the text parses to a tree different from the opened one and has no diagnostics; then only the node at that path is replaced, by the document's existing edit. An unchanged or whitespace-only text writes nothing, so the document stays byte-identical. Cancel, Escape and the backdrop write nothing.
8. **Scope.** Rule settings (priority, `once`, actions, name) are a separate form and issue. Moving the Screener to version 3 is a later step (`screen_to_v3.py` stays one-way), not decided here; its dialog mode keeps screener text until then. Learn clicks (#689 vs #1002) are out of scope.
9. **Field prefixes are spelling, not storage** (owner, 2026-12-12, carrying 0067's answer of 2026-12-05). The tree keeps `ref{ns:"row", field}` (0004 is unchanged). The Spec holds one fixed map from prefix to source table: `px` `screener_price_tech_daily`, `fd` `screener_fundamentals_daily`, `rt` `screener_ratings_daily`, `st` `screener_stage_weekly_daily`, `ow` `screener_ownership_daily`, the prefixes the screener already uses. The printer writes a `row` field with the prefix of the table the catalog takes it from (`screener_field_tables()`; each field has exactly one). The parser reads `px.close` as `ref{ns:"row", field:"close"}` and refuses a prefix that isn't the field's table, naming the right one ("close needs its table name. Write it as px.close.", for any unprefixed field). A `row` field with no table in the catalog has no spelling and opens read-only (rule 3). The round-trip tests (rule 4) cover every catalog field. `src/sigmarail/universe.py`'s `LEGACY_PREFIX_TABLE` reads the Spec's map instead of keeping its own copy.

## Why

Principle 2 says one expression language serves every slot, and principle 6 says the AST is kept end to end. The dialog's lookups and checks belong to the author's text, so the text must be exact. The screener's parser (`formulaParser`) refuses mixed and/or and knows no `param`, `def`, `not` or non-row namespace, and its path goes through screener IR and compile, which normalizes the author's query.

Rejected: a TypeScript parser or generated grammar (a second grammar that can drift, and no single round-trip test); the tree editor inside the dialog (the owner chose text); text as the stored form (breaks principle 6).

## Consequences

- Build issues: (1) Spec parser, printer, spans and tests, and the stale `lang/__init__.py` docstring ("strategies do not consume it yet"; `document.py` does); (2) the two GraphQL fields, then their MCP operations last, as 0029 requires (UI developer regenerates types from `api.graphql`); (3) dialog wiring and retiring `UniverseTreeEditor` for version 3, after the #1091 page items; (4) the rule form.
- 0067's owner answers are carried: `=` for `==` (rule 2) and source-prefixed field names with no `row.` (rule 9). The prefix is spelling only; giving each source its own namespace in the tree would redefine 0004 and is not decided here.
- PR 372 is closed in favour of this record.
