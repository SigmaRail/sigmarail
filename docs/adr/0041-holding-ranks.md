# 0041. A holding outside the universe is ranked against the universe's population

- **Status:** Accepted (2026-12-01, #145); rule 4 superseded by [0158](0158-a-run-reads-its-universe-by-month.md)
- **Date:** 2026-12-01
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.4. Refines 0034 rule 1 for symbols that are held but not members. Builds on 0003 and 0014. Audit #142, row 3.

## Decision

1. **One population per date.** A `rank`'s population is still the rows that pass the Universe query's `where` on the decision date (0034), within each `within` group if one is given.
2. **A held non-member gets the rank it would have in that population.** For a held symbol that fails `where`, every query field is computed from its own row. Each `rank` field gives the percentile it would have if it were added to the population, using 0034's formula and tie rule. It doesn't change any member's rank. If its `of` is unknown, its rank is unknown (0003).
3. **Only held symbols.** These are the rows the runtime already supplies with `row.in_universe` false. Rows that the Universe rules leave out passed `where`, so they are already in the population.
4. **Lowering and capture:** one query per decision date ranks the population and places the held rows against it. The capture's held rows (0014) store these values. Runs captured earlier are unchanged.
5. **Hold-buffer recipe:**
   - `where` and `limit` decide entry eligibility, for example the top 10% by `rs_pct`;
   - a Portfolio rule exits a holding when `row.rs_pct < param.hold_rank`, for example 0.70;
   - so a name is bought near the top and kept until it falls well below.

## Why

The capture reads a held non-member's fields with a second query filtered to `ticker IN (held)` (`v3_capture._others_query`). Its `rank` is therefore a percentile among the held symbols, not the market, and 0034 rule 4's rank-based exits are wrong for exactly the names they are meant to judge. The composite and Kullamägi ports (#114) replaced the legacy `hold_buffer_rank` with "left the universe" for this reason. Rejected alternatives:
- widening `where` and filtering entries in rules, which changes the population every rank is measured against, and with it what every rank means;
- a separate rank-pool query, which adds a second population to configure and explain.

## Consequences

- SigmaRail core lowering and `v3_capture` change, and the capture's format version increases. The Spec node is unchanged; its description and generated documents state rule 2.
- The composite and Kullamägi ports can restore a hold buffer. That is a new version, which needs a new Risk sign-off (0036).
- Displacement (audit row 7) can build on comparable holding ranks.
