# 0112. SPY carries a rally-attempt day count and a follow-through day by rule, stored as a fold

- **Status:** Accepted (2026-12-13, owner's yes on [#1119](https://github.com/SigmaRail/sigmarail/pull/1119), trimmed to SPY; built after [#772](https://github.com/SigmaRail/sigmarail/issues/772))
- **Date:** 2026-12-13
- **Context doc:** [technical-facts.md](../architecture/technical-facts.md) sections 2–3. Applies [0059](0059-technical-fact-tables.md) rules 2, 6 and 7 and [0060](0060-folds-and-confirmed-facts.md) rules 1, 2, 5 and 6 (kept by [0064](0064-defer-unneeded-scope.md)). Related: [#790](https://github.com/SigmaRail/sigmarail/issues/790), #772.
- **Need:** [#1114](https://github.com/SigmaRail/sigmarail/issues/1114): a rule that waits for a follow-through day needs the rally attempt's day count, and the stored `ftd` has none; #790 lists it as a Universe limit. The owner accepted it on #1119 (2026-12-13), to be built after #772's distribution-day count.
- **Cost:** one fold table, `market_rally_attempt_daily`, keyed `(ticker, date)` for SPY only (about 7,500 rows), with internal state columns. It is projected into `market_context_daily` as two columns. One Python reference and a seeded-resume parity test (0060 rule 6).

## Decision

1. **Index:** SPY, on its split-adjusted daily bars (`daily_metrics`). Another index needs a later record.
2. **Version 1 definition,** fixed and named in the column comments (0059 rule 6). The owner confirmed these parameters on #1119.
   - **Correction low:** `H` is the highest close of the trailing 252 sessions. The correction low is the lowest `low` of the sessions after `H`'s session. A session that closes at a new `H` ends the correction: no low, no attempt.
   - **Rally attempt:** day 1 is the first session at or after the correction low whose close is above the prior session's close; the day that sets the low counts if it closes up. Each later session adds 1.
   - **Reset:** a session whose `low` is below the correction low becomes the new low and ends the attempt. That session is day 1 of a new attempt if it closes up, else the count is 0.
   - **Follow-through day:** the first session of an attempt, on day 4 or later, whose close is at least 1.7% above the prior close on `volume` above the prior session's. There is at most one per attempt.
3. **Fields:** `spy_rally_day_count`, the day of the current attempt (0 when there is none), and `spy_follow_through_day`, 1 on the attempt's follow-through day and else 0. Both are unknown until 252 sessions exist. Rules choose how late a follow-through may come from the count (principle 3).
4. **Facts only.** What a strategy does after a follow-through day is an author rule.
5. **`ftd` is kept unchanged** (owner, #1119). It stays SPY up at least 1.7% on volume above its 20-day average, with no rally attempt, and still drives `effective_allocation_fraction`'s full promote.

## Why

Both facts carry state from session to session, so 0059 rule 2 stores them as a fold. The table is keyed by ticker, so the facts are the per-ticker fact 0059 rule 7 describes, read on the benchmark's row. It is not a separate market table, only a fold computed for one ticker. A `tech_*` fold table would reopen the family 0064 deferred, for a fact only one ticker needs. `market_context_daily` is where Universe queries already read `ftd` and `distribution_count_25d`. Day 4 and 1.7% define the event. The 1.7% matches `ftd`'s threshold, so the two differ only by the rally attempt and the volume test. QQQ and a correction depth had no named consumer and were trimmed.

## Consequences

- State columns (`H`, its date, the correction low, whether an attempt is open, whether it has followed through) are tagged `internal` (0060 rule 2). Every fact uses only sessions through D (0060 rule 5). The Python reference covers these cases:
  - `H` rolling out of the 252-session window;
  - a reset;
  - a seeded resume equal to a full recompute.
  - a chunk boundary and a split restatement (0060 rule 6).
- Universe queries read the two columns. Reading them in `mkt` rules needs its own record (0033); #772's data record is the place. #790's limit points here.
- Live `at_close` follows 0098: a field the 15:45 stand-in row can't compute is refused at deploy.
