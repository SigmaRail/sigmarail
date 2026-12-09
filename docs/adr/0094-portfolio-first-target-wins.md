# 0094. In Portfolio, the first matching target wins

- **Status:** Accepted (2026-12-09), by the Lead (ADR 0065 rule 8), with the owner's yes as the ADR 0066 approval to redefine existing behaviour. The owner, 2026-12-09, answering the Lead's proposal on #771 that Portfolio become first-wins like Alpha and Execution, with a trace note when a lower rule is shadowed: "the whole thing was 771 ... let's just go with yes".
- **Date:** 2026-12-09
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.6 (slots); `rules/rule.py` (terminal effects), `runtime.py` (the Portfolio step). Follows [0040](0040-named-setups.md) rule 2 (Alpha: the first insight wins) and Execution's first order (#637). Redefines the Portfolio part of [0005](0005-rules-return-effects.md)'s effect ordering as built. Issues #771 and #770, under #673 (#748).
- **Need:** the owner's teaching priority (#673). As built, every matching Portfolio rule applies and the **last** one wins, while Alpha and Execution keep the first. A person who learns "the first matching rule decides" in two slots is wrong in the third, and no record decided Portfolio's order.
- **Cost:** none stored. A terminal flag on three effects, the shadow note reused from Alpha, and focused runtime tests. Documents whose Portfolio rules overlap can size differently on a re-run.

## Decision

1. **Every Portfolio action is terminal.** `target_weight`, `target_quantity` and `exit` end Portfolio's rules for that symbol at this decision. The first matching rule, in priority order and then written order, sets the symbol's one target. Later rules don't run for it. `exit` is already terminal, and these are all of Portfolio's actions.
   - This includes `target_weight` 0. It still sets the target, and it still counts as the symbol's target for allocation, as today.
   - An action with unknown inputs produces nothing and isn't terminal, as in every slot (0005, `rule.py`). The next rule then runs.
2. **The trace notes shadowed rules.** As in Alpha (0040), the Portfolio trace lists in `also_true` each rule that the terminal target stopped and whose condition was also true. Only its condition is evaluated, for the record. A non-empty list marks a decision where a run made before this record could have kept a different target.
3. **One target per symbol.** A symbol has one desired target per decision, from the winning rule. A share count is kept only when that target is `target_quantity`. This closes #770, where a share count from one rule survived a later weight or exit.
4. **Teaching states one rule for three slots:** in Alpha, Portfolio and Execution, the first matching rule decides. Rules that should all apply go in Risk, where effects accumulate.

## Why

The owner chose first-wins. It gives authors one mental model across the deciding slots, where priority means preference. The shadow note keeps any overlap visible instead of silent. The F1 trap is unchanged. A re-matching target still sells a winner down to its weight, so recipes still guard entries with `not pos.is_open`. What changes is that the guard decides which rule wins, not which rule runs last.

Rejected:
- **Recording last-wins:** it keeps today's behaviour, but leaves Portfolio the odd one out and makes priority mean the reverse of what it means in Alpha.
- **Merging targets** (largest weight, or a sum): it would invent sizing the author didn't write, against principle 3, facts not defaults.

## Consequences

- **Runtime:** the three Portfolio effects become terminal in the Spec's effect table. The Portfolio step builds `also_true` as Alpha does, and keeps one desired target per symbol. Focused tests:
  - two matching weights: the first wins and the second is listed in `also_true`;
  - a share target followed by a matching weight: no stale share count (#770);
  - a first rule with unknown inputs: the next rule sets the target.
- **Spec:** the action text for the three actions says it ends the slot's rules for the symbol (0082). Generated documents and the LEAN subset are regenerated.
- **Examples and ports:** the build re-runs the served examples and the 0033 legacy ports. It reports any decision with a non-empty `also_true` and any change in final targets, so a shift is seen before merge.
- **Teaching:** the Portfolio profile (0090) and Learn's "How rules run" state first-wins. #771 and #770 close when this is built.
