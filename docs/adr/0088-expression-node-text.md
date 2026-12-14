# 0088. Every expression node carries a title, a meaning and an example in the Spec

- **Status:** Accepted (2026-12-08), by the Lead (ADR 0065 rule 8)
- **Date:** 2026-12-08
- **Context doc:** `sigmarail_spec/lang/nodes.py`, `authoring_v3.py` (`_node`), `packages/sigmarail-spec/docs/EXPRESSIONS.md`. Extends [0082](0082-field-and-action-text.md) to nodes; that record's Consequences left nodes out "until a need names them". Builds on [0003](0003-three-valued-logic.md) (unknown) [0034](0034-factor-sizing-and-rank.md) (`rank`), [0039](0039-history-functions.md) (history nodes) and [0043](0043-as-raw-conversion.md) (`as_raw`). Issues #673 and #715.
- **Need:** #33 M3, the all-slots MVP (#267), and the owner's teaching priority of 2026-12-08 (#673): Studio must teach the rule language as you walk. The Learn content review (#715, A-2) found that no expression node has a Learn topic. The editor offers `rank`, `lag`, `window`, `since`, `value_at`, `as_raw`, `coalesce`, `is_known`, `if`, `in` and `count` by raw name. A newcomer can't build a condition past "field is above value", and an agent reading `GetSigmaRailStrategyAuthoring` gets only each node's field names. This is the need 0082 waited for.
- **Cost:** none stored. Three ClassVars on each of the 30 node classes and text on about 60 node fields, plus one Spec test. After that, a new node carries its text in the same change, a few lines each.
- **Amended:** 2026-12-14 (#1214), accepted by the owner 2026-12-14 ("Accept them"); rules 1 and 3, for Learn siblings; the owner, 2026-12-14: "when showing the Learning section for a field or a operator or condiftion ... they should be in context of sibling learn topics such that if you mousing over fields or operators, the learn topic gets context for the field or operator". Each node class also carries `group`, served by `_node()` with a table `{id, title, meaning}`: compare (`> >= < <= == != in`), combine conditions (`all any not`), arithmetic (`+ - * /`), math (`min max abs pow`), unknown values (`is_known coalesce if`), history (`lag window count since value_at`), rank, values (`lit ref as_raw`). A `node:<type>` topic shows its group's other members, so *is at least* sits beside *is above* and *is at most*, and *all* beside *any* and *not*. Rule 5's test also fails on a node with no group. Additions only.

## Decision

1. **Each node class gains `title`, `meaning` and `example`,** as action classes do (0082 rule 3).
   - `title` is a short plain name, such as "Value some sessions ago".
   - `meaning` is one or two sentences for a person, with no record numbers or code names. It says what the node returns, which basis the result keeps (0015), and when it is unknown (0003).
   - `example` is one sentence that shows the node as the editor writes it (its `describe()` sentence) and says what it reads. For example, `lag`: "*close 5 sessions ago* reads the close 5 sessions before the data date." It states only what the runtime does and cites no backtest result: no date, ticker or fill from a run, since those change when data is restated. Glossary examples follow the same rule (the 0083 amendment that lands with #682).
   - The existing operator word (`label`, from `word` or `symbol`) is unchanged; the editor still shows it in the expression.
2. **Each node field carries `title`, `unit` and `meaning`** (second build, LATER), in its Pydantic field, as action fields do (0082 rule 3). The unit comes from 0082 rule 1's list, such as `sessions` for a history node's `sessions`. Enum and expression fields have no unit, and their meaning says what they take (for `window.fn`: "mean, max, min, sum or std (population)").
3. **Served by the existing reader.** `_node()` in `authoring_v3.py` emits `title`, `meaning` and `example` on every node in `nodes`. Node fields pass through `_describe_field` as they already do. `GetSigmaRailStrategyAuthoring` returns them unchanged, and Studio's expression picker and Learn topics (`node:<type>`) read them. No new operation is added.
4. **Text states what runs** (0082 rule 5). Where a record and the code disagree, the text says what the code does, and the build lists the gap in contracts.md.
5. **Complete by test.** A Spec test fails when a node has no `title` or `meaning`, or when a node other than `lit` and `ref` has no `example`. When the second build lands, the test also requires `title` and `meaning` on every node field. `lit` and `ref` are taught as "a value" and "a field" (glossary and field text).

## Why

Nodes are the rule language, and today it is taught only in a developer document (`EXPRESSIONS.md`) that MCP and Studio never serve. Principle 8 and 0082's Why rule out labels written in Studio, and text beside the node class is reviewed with the node and can't drift from it. The example is required here, while it is optional in the glossary, because a node is used by writing it: a person learns `lag` from `lag(row.close, 5)` faster than from a definition.

Alternatives rejected:
- **Glossary entries per node (0083):** the glossary is for concepts that span fields and records. A node is one contract part with fields, like an action.
- **Generating text from the developer docstrings:** they cite records and code names, which 0082 rule 1 forbids for person text.
- **Text only for the history nodes:** a newcomer also meets `coalesce`, `is_known` and `if`, the nodes #715 found most needed to handle unknowns.

## Consequences

- Build issues, split by the scope critic:
  1. #728, Goal 3, BUILD NOW: rules 1, 3, 4 and 5 for all 30 nodes, which is the text #715 A-2 asked for.
  2. #729, LATER: rule 2, text on about 60 node fields, and the test's field check.
  3. #730, Studio: the expression picker and Learn `node:` topics read the served text.
  The Architect reviews every text item for runtime truth (0085).
- `EXPRESSIONS.md` stays the developer reference. Where it says more than the served text, such as edge cases and record history, it keeps that; it doesn't restate person text.
- Additions only: no document field, document hash or behaviour changes. The generated expression JSON schema (`tools/build.py`, `BoolExprItem` and `SpecExpr`) gains the field text, so the build regenerates the Spec documents and reviews that diff.
- Text on fields declared in shared base classes (`_Compare`, `_Arith`, `_NumberList`, `_BoolList`) applies to every subclass, so it must read true for each of them.
