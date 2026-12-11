# 0102. A number parameter may carry a unit, so its value reads correctly

- **Status:** Accepted (2026-12-11, by the Lead, ADR 0065 rule 8; scope check LATER overruled on the owner's teaching priority of 2026-12-08)
- **Date:** 2026-12-11
- **Context doc:** [contracts.md](../architecture/contracts.md), "Strategy document version 3"; `packages/sigmarail-spec/src/sigmarail_spec/document.py` (`ParamSpec`), `lang/schema.py` (`Unit`, ADR 0082). Builds on [0009](0009-strategy-document-v3.md), [0026](0026-shared-strategy-editing.md) and [0082](0082-field-and-action-text.md).
- **Need:** #33 M3, paper trading the all-slots MVP from the same document: the person promoting it reads its parameters in Studio, and a risk setting shown 100 times too small misleads that decision. The owner's teaching priority of 2026-12-08: Studio teaches the slots as a person walks them (#673). The Product designer's #671 check on 4300 ([comment](https://github.com/SigmaRail/sigmarail/issues/671#issuecomment-7611165533)) found that "parameter risk_pct (0.01)" reads as 0.01 percent when it is 1 percent. A parameter has no unit, so Studio shows a wrong value to the person reading the strategy.
- **Cost:** one optional field on `ParamSpec`, with no stored data and no runtime change. Documents that don't use it keep their hashes.

## Decision

1. **A number parameter may carry `unit`.** It takes one of these units that fields already use (`Unit`, ADR 0082 rule 1), with the same meaning: `fraction`, `percent`, `dollars`, `shares`, `sessions`, `calendar_days`, `count` or `ratio`. The other units don't apply to a number a person sets:
   - `bool`, `text` and `date` aren't numbers;
   - `price` needs an adjustment basis, which a parameter doesn't have;
   - `percentile` and `dollars_millions` describe data, not settings.

   A `unit` on a bool or string parameter is a validation error, checked in `ParamSpec`'s own validator beside `min` and `max`, so `set_param` enforces it too.
2. **Readers show the value in that unit.** A `fraction` of 0.01 reads "1%", and a `percent` of 1 reads "1%". When `unit` is absent, readers show the bare number, as today.
3. **It is text only.** It never changes what a strategy does. A rule reading `param.name` gets the stored number, whatever the unit says. The compiler, runtime, capture and run facts ignore it.
4. **The hash changes only when it is written.** `document_hash` hashes the document as stored, so documents without a `unit` keep their hashes. Writing it is an edit, which makes a new revision and a new hash (0026).

A named definition gets no new field. Studio already receives the description of each definition's expression (`describe_expressions`, path `defs.<name>`). Showing that description beside the definition's name is UI work on #671, not a contract change.

## Why

Only the author knows whether 0.01 means a fraction or a percent. Fields carry a unit for the same reason (0082). A parameter reuses those units, so every reader formats parameters and fields alike.

Rejected:
- **Guessing the unit from the name** (`_pct`): `risk_pct` holds a fraction, so the guess is wrong exactly where it matters.
- **Taking the unit from the field the parameter feeds:** `risk_pct` multiplies account equity, which is in dollars, so the field gives no unit for it. A parameter used in two places could also feed fields with different units.
- **Showing "(0.01 = 1%)" for every small number:** that guesses that small numbers are fractions, and it is wrong for a ratio or a percent.
- **A plain `label` on parameters, or labels on definitions:** the #671 check didn't ask for them. A definition's meaning comes from its expression's description. Add a label if a review shows the name isn't enough.

## Consequences

- **Spec area:**
  - `ParamSpec.unit` (`Unit`, number parameters only), with field text through `_text` (0082).
  - `set_param` already replaces the whole `ParamSpec`, so it carries the field with no new edit operation.
  - The inline value in a rule's sentence is formatted by its unit wherever it is added today: `describe_expressions` (`edits.py`) or the webapp's `DescribedText`. Nodes in `lang/nodes.py` keep naming a parameter by its name.
  - The `param` glossary entry and `ParamSpec`'s field text gain the unit.
  - The MCP's authoring read serves the stored document, so it carries the field with no new operation.
  - The generated documents are regenerated. `document.py` is not in `SOURCES`, so the lock is unchanged.
  - Examples gain a unit where one applies, `risk_pct` among them.
  - Tests cover:
    - formatting for each unit;
    - a unit on a non-number parameter, which is rejected;
    - an unchanged hash for a document without a unit.
- **UI area:**
  - The parameter list sets the unit.
  - Rules read as sentences show the formatted value.
  - Separately, under #671, a definition's name shows its expression's description.
- **contracts.md:** the "Strategy document version 3" row adds 0102.
- **An addition only** (0066): the field is optional, and no existing document, run or hash changes.
