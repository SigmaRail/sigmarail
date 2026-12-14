# 0119. In the Expression editor, each word of a condition is a Learn topic shown with its siblings

- **Status:** Proposed
- **Date:** 2026-12-14
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md) section 4.4; [contracts.md](../architecture/contracts.md), "Expression nodes and evaluation". Builds on [0082](0082-field-and-action-text.md) (field text), [0088](0088-expression-node-text.md) (node text, `node:<type>` topics), [0107](0107-expression-text-form.md) (the dialog edits text; its rule 8 left Learn out) and [0054](0054-slot-authoring-facts.md) rule 2 (`FieldSpec.group`, unbuilt).
- **Need:** the owner, 2026-12-14: "when showing the Learning section for a field or a operator or condiftion (anything thats a dropdown once these are ported they should be in the expression dialog as Learn topics, once there, they should be in context of sibling learn topics such that if you mousing over fields or operators, the learn topic gets context for the field or operator". Once rule `when`s move into the dialog (#1096), the field, operator and `all` dropdowns become words in text, and the dialog, a modal, hides the page's Learn sidecar.
- **Cost:** none stored. One `family` key on about 335 fields and 30 node classes, a families table of about 30 rows, one Spec test; one list on the parse answer; a Learn pane in the dialog.

## Decision

1. **Families are Spec data.** Every `FieldSpec` and every node class carries `family`, an id in one table `{id, kind, title, meaning, group}` (`kind` is `field` or `node`). A family holds 1 to 15 members, in catalog order. `group` is 0054 rule 2's group, so `FieldSpec.group` is read from the family and not written twice. `v3_authoring()` serves the table and each item's `family`; MCP's authoring answer carries them unchanged.
2. **Topic tree.** `namespace:<ns>` (row splits by source prefix: `px`, `fd`, `rt`, `st`, `ow`) › `family:<id>` › `field:<ns>.<name>` or `node:<type>`. A family topic lists its members; a member's topic shows its siblings.
3. **The parse answer names its words.** `sigmarailExpressionParse` adds `words: [{span, kind, ns?, name?, type?, path}]`, one per word that means something: a field reference (`px.high`), a param or def, each operator symbol or keyword (`>=`, each `and`, `not`, `in`), each function name (`lag`), each literal. Brackets and commas have none. The Spec parser makes it from the tokens it already reads; Studio holds no tokenizer (0107 rule 6).
4. **What the pane shows** (topic text unchanged from 0082 and 0088): title, unit and basis, meaning, example; "In this condition:" the item's place, such as the left side of *is at least*; then the family's other members, each as title and unit, the current one marked. Hovering a sibling shows its meaning in its row; clicking it opens it. A breadcrumb gives the family and namespace topics.
5. **What drives it,** first match wins: the highlighted suggestion; the word under the pointer after 300 ms (#689's dwell); the word at the caret; else `glossary:condition`. Leaving a word returns to the caret's word after the same dwell. The pane changes only when the topic id changes. Previews don't enter Back/Forward; clicking in the pane does. F1 moves focus into the pane and gives it back at the same caret.
6. **Where.** With Learn on, the dialog is two columns from 900 px, text left and the pane right; below that, the pane is a section under the check, closed to its title line. With Learn off, the dialog is as today, with the suggestion's one-line meaning.
7. **No topic text.** The pane names the item and its family and says there is no explanation yet; it never leaves an old topic showing. The 0082 and 0088 completeness tests and rule 1's family test keep this to new or unparsed text.

## Why

A word in text has no element to hover, so the Spec, which parses it, says where each word is. Siblings need a grouping no catalog has: 119 price and technical fields in one list is not context. One `family` per item, tested like titles, keeps grouping beside the field and serves agents too. Rejected: grouping by unit and basis (puts 30-day high beside 200-day average); grouping written in Studio (drifts, MCP never sees it); a Studio tokenizer for hover (a second grammar, 0107 rule 6).

## Consequences

- Build order: #728 (node text) first; Spec families and the test; `words` on the parse answer; then Studio with #730 and #1096. Additions only: no document field, hash or behaviour changes.
- The inline field and operator selects that remain read the same topics, so their Learn shows siblings too.
