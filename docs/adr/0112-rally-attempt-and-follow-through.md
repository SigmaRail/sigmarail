# 0112. SPY and QQQ carry a rally-attempt day count and a follow-through day by rule, stored as a fold

- **Status:** Proposed
- **Date:** 2026-12-12
- **Context doc:** [technical-facts.md](../architecture/technical-facts.md) sections 2–3. Applies [0059](0059-technical-fact-tables.md) rules 2, 6 and 7 and [0060](0060-folds-and-confirmed-facts.md) rules 1, 2, 5 and 6 (kept by [0064](0064-defer-unneeded-scope.md)). Related: [#790](https://github.com/SigmaRail/sigmarail/issues/790), [#772](https://github.com/SigmaRail/sigmarail/issues/772).
- **Need:** [#1114](https://github.com/SigmaRail/sigmarail/issues/1114): a rule that waits for a follow-through day needs the rally attempt's day count, and the stored `ftd` has none. #790 lists it as a Universe limit. Not labelled `mvp-path`; the scope critic rules on it (0063, 0066 rule 4).
- **Cost:** one fold table, `market_rally_attempt_daily`, keyed `(ticker, date)` for SPY and QQQ only (about 15,000 rows), with five internal state columns. It is projected into `market_context_daily` as six columns. One Python reference and a seeded-resume parity test (0060 rule 6).

## Decision

1. **Indexes:** SPY and QQQ, the same fold on each ETF's `split_adjusted` daily bars (`daily_metrics`). Projected as `spy_*` and `qqq_*` columns.
2. **Version 1 definition,** fixed and named in the column comments (0059 rule 6):
   - **Correction low:** `H` is the highest close of the trailing 252 sessions. The correction low is the lowest `low` of the sessions after `H`'s session. A session that closes at a new `H` ends the correction: no low, no attempt.
   - **Rally attempt:** day 1 is the first session at or after the correction low whose close is above the prior session's close; the day that sets the low counts if it closes up. Each later session adds 1.
   - **Reset:** a session whose `low` is below the correction low becomes the new low and ends the attempt. That session is day 1 of a new attempt if it closes up, else the count is 0.
   - **Follow-through day:** the first session of an attempt, on day 4 or later, whose close is at least 1.7% above the prior close on `volume` above the prior session's. There is at most one per attempt.
3. **Fields,** per index and session:

   | Field | Meaning |
   |---|---|
   | `spy_rally_day_count`, `qqq_rally_day_count` | day of the current attempt; 0 when there is none |
   | `spy_follow_through_day`, `qqq_follow_through_day` | 1 on the attempt's follow-through day, else 0 |
   | `spy_correction_depth`, `qqq_correction_depth` | 1 − correction low ÷ `H`; 0 with no correction |

   There is no depth threshold. Rules choose how deep a correction must be, and how late a follow-through may come, from these fields (principle 3). All three are unknown until 252 sessions exist.
4. **Facts only.** What a strategy does after a follow-through day is an author rule.
5. **`ftd` is kept unchanged.** It stays SPY up ≥ 1.7% on volume above its 20-day average, with no rally attempt, and still drives `effective_allocation_fraction`'s full promote. Renaming or retiring it needs the owner's yes (0066 rule 5).

## Why

Both facts carry state from session to session, so 0059 rule 2 stores them as a fold. Keying the table by ticker keeps them the per-ticker fact that 0059 rule 7 describes, read on the benchmark's row; it is not a separate market table, only a fold computed for two tickers. A `tech_*` fold table would reopen the family 0064 deferred, for a fact only two tickers need. `market_context_daily` is where Universe queries already read `ftd` and `distribution_count_25d`. A fixed depth threshold would choose behaviour for the author, while the depth itself is a fact. Day 4 and 1.7% define the event, matching `ftd`'s threshold so the two differ only by the rally attempt and the volume test.

## Consequences

- State columns (`H`, its date, the correction low, whether an attempt is open, whether it has followed through) are tagged `internal` (0060 rule 2). Every fact uses only sessions through D (0060 rule 5). The Python reference covers `H` rolling out of the 252-session window, a reset, and a seeded resume equal to a full recompute.
- Universe queries read the six columns. Reading them in `mkt` rules needs its own record (0033); #772's data record is the place. #790's limit points here.
- Live `at_close` follows 0098: a field the 15:45 stand-in row can't compute is refused at deploy.
