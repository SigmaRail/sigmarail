# 0082. Every field a rule reads and every action it returns carries a title, a unit and a meaning in the Spec

- **Status:** Accepted (2026-12-08, #676), by the Lead (ADR 0065 rule 8)
- **Date:** 2026-12-08
- **Amended:** 2026-12-08 (#680), rule 1: adds the units `percent`, `percentile` and `dollars_millions`, which `row` fields already use (#605). An addition only; accepted by the Lead (ADR 0065 rule 8)
- **Context doc:** `sigmarail_spec/lang` (`FieldSpec`), `document.py` (`STATE_FIELDS`, `MARKET_FIELDS`), `authoring_v3.py`. Builds on [0012](0012-strategy-state.md), [0015](0015-timing-price-basis-stops.md), [0021](0021-source-field-names.md), [0033](0033-market-regime-and-drawdown-pause.md), [0054](0054-slot-authoring-facts.md) rule 2 (`FieldSpec.group`). Issue #664.
- **Need:** #33 M3, the all-slots MVP (#267), and the owner's teaching priority of 2026-12-08 (#673): a person reading its rules meets `pos.r`, `acct.cash_pct` or `exit_fraction` with no meaning. None of the 46 state fields has one; `mkt` and `regime` text is written in the backend (`authoring_guide.py:99-105`); #605's plain `row` titles stop at Screens.
- **Cost:** none stored; three optional `FieldSpec` attributes and one Spec test. First build: text for about 60 entries (state, `mkt`, `regime`, actions and their fields, namespaces). Second build: about 40 model and run-setting fields. The test then makes every new field carry text, a few lines each.

## Decision

1. **`FieldSpec` gains `title`, `unit` and `meaning`.** `title` is a short plain name ("Return since entry"); `meaning` one or two sentences for a person, with no record numbers or code names; `unit` is one of `fraction`, `dollars`, `price` (raw, 0015), `shares`, `sessions`, `calendar_days`, `count`, `ratio`, `bool`, `text`, `date`, and, for `row` fields whose source uses them (#605), `percent` (105 means 105%), `percentile` (a 0–100 rank) and `dollars_millions` (USD millions). A `price` field's `basis` says which adjustment it carries. `basis` is unchanged.
2. **Where the text lives.** State, `mkt` and `regime` text is written beside the `FieldSpec` in `document.py`; the backend's copy is removed. `row` fields take `title` from `fields.json` `metadata.title` (#605) and `meaning` from its `description`; `unit` is added there.
3. **Actions, their fields and the other readable models carry the same three.** Each action class has `title` and `meaning` beside `describe()`; each field of an action, `Allocation`, `GroupLimit`, `Schedule`, `ParamSpec`, `Rule` and the run settings (`run_costs.py`) carries them in its Pydantic field `description`/`json_schema_extra`. Developer docstrings stay for developers. Namespaces get a `title` and `meaning` too ("Position: the open holding of this symbol").
4. **Served by the existing reader.** `v3_authoring()` emits `title`, `unit` and `meaning` on every field, action, action field, model field and namespace; `GetSigmaRailStrategyAuthoring` passes them through. Validate's `describe()` sentences may use titles; their wording is not part of this record.
5. **Text states what runs.** Where a record and the code disagree (for example whether `pos.days_held` counts sessions or calendar days), the text says what the code does and the build lists the gap in contracts.md; text never settles it.
6. **Complete by test.** A Spec test fails when a field, action or model field a rule or document can name has no `title`, `unit` or `meaning`.

## Why

Principle 8 rules out Studio-written labels, and 0054's Why already chose Spec text over UI copy. Text beside the `FieldSpec` is reviewed with the field and can't drift from it. Rejected: a separate text file keyed by field name (it drifts when a field is added); serving only `row` titles (state fields are what rules about positions read).

## Consequences

- Build issues (to queue), split by the scope critic: (1) BUILD NOW: rules 1, 2, 4–6 and rule 3 for actions, their fields and namespaces, which the rules-as-sentences walk reads; remove the backend's `mkt`/`regime` text; Studio's pickers and hovers show `title` and `meaning`. (2) LATER: rule 3 for `Allocation`, `GroupLimit`, `Schedule`, `ParamSpec`, `Rule` and run settings; until then the test covers only the first build's entries. Expression nodes are not covered; `docs/EXPRESSIONS.md` stays the source until a need names them.
- Additions only: no document field, hash or behaviour changes.
