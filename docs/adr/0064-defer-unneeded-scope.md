# 0064. Parts of 0051, 0054, 0055 and 0059–0062 that no MVP gap needs are deferred

- **Status:** Accepted (2026-12-05, #347), by the owner; its deferral of history range lowering lifted by [0114](0114-condition-counts-every-session.md) rule 3
- **Date:** 2026-12-05
- **Context doc:** none; applies 0063 (Accepted, #345) to records accepted before it. Issue #344.
- **Need:** product spec §7 and answers 9–10 (MVP first); the owner's yes on 2026-12-05 ("Yes, apply it") to the plan that included this record (#344)
- **Cost:** none; it removes planned tables and backfills

## Decision

1. **Deferred** means the part stays an accepted design, but no issue is built from it until the MVP (#267) paper trades under #33 M3, or the owner names a need. Built parts stay. Deferred parts are not rewritten (ADR process rule 4); resuming one needs only the owner's need, not a new record.
2. **What is kept and what is deferred:**

| Record | Kept, with its Need and Cost | Deferred |
|---|---|---|
| 0051 | What #280 built (rules 1–3 and 7, rule 4 without history nodes, rule 6 except the tail) and #339 builds: rule 5's three registration paths and their backfills. Cost: the masks of saved v3 screens, strategy revisions and runs, backfilled nightly; owner-approved on #121 | Range lowering of masks with history nodes (rule 4, refused today) and rule 6's 504-session tail; any registration path beyond rule 5's three |
| 0054 | Rule 5, the method catalog (G12), built in #274; verifying its sources is what remains. Cost: Spec files only. Rule 3's live scan for the Universe `where` and market-only Alpha rules (G9). Cost: one screener scan per preview request, nothing stored. Rule 4's `run` kind, which is today's diagnostics | Rules 1, 2 and 6; rule 3's run-supplied leaf values; rule 4's `coverage` kind and `requirements` on Validate |
| 0055 | Nothing | All. G3 stays open, with P4's `regime.on` substitute (#267 gap list). When resumed, `members`, `entries` and `exits` come first |
| 0059 | Rules 1–2, plus this test: a fact is stored only when a named consumer reads it, meaning an MVP rule or a linked owner request. Cost: none; recipes add no tables | Rules 3–7: the `tech_*` tables, `monthly_metrics` and the exchange universes |
| 0060 | Rules 1, 2, 5 and 6, applied when a fold is built. Cost: none until then; then one parity test per fold and rule 2's `internal` field tag. Rule 4's ticker batching, built in #336 (#238) and used by 0057's EMA fold. Need: #267 R5/R6 through 0057, and nightly reliability (#238). Cost: none added; it bounds populate memory | Rule 3's length table (no new EMA or Wilder ATR columns beyond 0022's `ema21d` and 0057's `ema50d`); rule 5's monthly facts, with `monthly_metrics` |
| 0061 | Rules 1, 4 and 6 (M3: "Studio shows the trace"; M4 for rule 6). Cost: a larger session blob per run; the reader decodes the blob (since #1669, only the sessions asked for of a backtest's), at most 260 sessions per call and without buckets | Rules 2, 3 and 5, the run-fact tables, until reading the blob is measured slow |
| 0062 | Nothing | All. Previews use 0054 rule 3's live scan until it is measured slow |

3. **Unchanged:** 0052 and 0053; their built parts and the 0052 rule 7 views are not deferred.
4. **Paper deployments** read their results through the same `runFacts` reader (0061 rule 4), so building it serves M3 twice.

## Why

The scope review of 2026-12-05 (#343) found that these records decide more than any #267 gap, #33 milestone or product-spec answer needs. Building them first would add production tables, backfills and Spec changes ahead of the paper-trading MVP. Deferring keeps the designs without a second round of records.

## Consequences

- The affected records and their index rows say "Partly deferred by 0064" or "Deferred by 0064". Their decisions are unchanged.
- Open issues built only from deferred parts are labelled LATER by the scope critic (0063) and not briefed.
