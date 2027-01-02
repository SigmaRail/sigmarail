# 0158. The per-date statement defines a capture's rows; how many statements read them is an implementation matter

- **Status:** Accepted (2026-12-28, [#1644](https://github.com/SigmaRail/sigmarail/pull/1644)). Rules 2 and 3 amended 2027-01-02 ([#1669](https://github.com/SigmaRail/sigmarail/issues/1669)): a `mean`, `sum` or `std` is read by month too
- **Date:** 2026-12-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.4. Supersedes [0041](0041-holding-ranks.md) rule 4 only. Extends [0051](0051-stored-screen-membership.md) rule 4 to the capture.
- **Need:** a backtest's data takes too long to read ([#1642](https://github.com/SigmaRail/sigmarail/issues/1642)). The owner agreed to the design on 2026-12-28: "I agree. Please proceed." ([comment](https://github.com/SigmaRail/sigmarail/issues/1642#issuecomment-8168582908)).
- **Cost:** no tables, rows or populate time. One more statement form to keep equal to the per-date one, which the tests check.

## Decision

1. **The per-date statement defines the result.** A date's `members` are the rows of the Universe query at that `as_of`. Its `others` are the rows of 0041 rules 1 to 3 at that `as_of`: each held ticker's own fields, its ranks placed against that date's population. How many statements compute them is an implementation matter.
2. **The capture doesn't change.** For the same data, a run's capture is the same to the byte however it was read, so its content hash, its `query_sql_hash` and its version stay as they are. A `mean`, `sum` or `std` over sessions meets this because both statements add its values one at a time, oldest session first: a float total depends on the order it is added in, and ClickHouse's own `avg` and `sum` add in groups that depend on the blocks they read.
3. **A query that could differ is read per date.** If a query's range statements can't be written, or a value could differ from the per-date one even in the last digit, the whole run uses the per-date statements. That is decided before anything is read, and the run's log says which way was used and why. A query is read by month only when everything it reads over sessions is on a list of what is known to be identical, so a node added to the language is read per date until it is put on the list. Today one thing is read per date: a history node that has another history node inside it beneath `all`, `any`, `if`, `coalesce` or `is_known`. These can be known when an input is not, so the per-date value can be known in fewer sessions than the range statement waits for ([0039](0039-history-functions.md)).
4. **Too little memory is not a failure of the run.** Dates that ClickHouse can't read in one statement within its memory limit are read in smaller pieces, down to the per-date statements for one date.
5. **A run is not one snapshot of the data.** A month's members and its fields are read by two statements. If the screener's data is loaded between them, a run can hold the members and order from before the load with field values from after it. A member whose row is gone ends the run; other changes are not noticed. Reading per date has the same limit between a date's members and its others, and between dates.

## Why

0041 rule 4 said "one query per decision date". That fixed how the rows are read, when what matters is which rows they are. A long run spends its time on thousands of small statements that read almost the same rows. 0051 rule 4 already defines a range statement by its per-date one.

Rejected alternatives:
- rounding the values, or comparing them loosely, so that averages could be read by month too: it would hide real differences;
- adding whole numbers (each value times 2^100) for `mean` and `sum`: the order then doesn't matter, but very large and very small values need limits, and `std` would still be read per date;
- collecting a window's values into an array and adding that: the same number as adding them one at a time, for several times the memory;
- having the field statement return the order as well, to notice a load between the two statements: it would sort every date's whole population a second time;
- choosing the way month by month: one run would then mix two ways of reading.

## Consequences

- `v3_capture.build_capture` reads a calendar month at a time. It reads every month's members first, because any ticker that is a member on any date of the run has a row on every date. A run with many tickers reads fewer dates in one statement.
- A paper session still reads its one date with the per-date statements ([0099](0099-live-session-inputs.md)).
- A change to the lowering must keep the range and per-date statements equal, value for value. The tests compare them on every date of their fixtures, and compare whole captures.
- A strategy whose Universe query is read per date under rule 3 reads no faster than before.
- The 2027-01-02 amendment changed the per-date statement of every query with a `mean` or `sum` over sessions, and of one with a `std`. Some values moved in their last digits, once, and the `query_sql_hash` changed. Finished runs keep the rows they captured. A paper deployment holds its statement's hash ([0099](0099-live-session-inputs.md)), so one with such a query, packaged before the change, refuses each later session until it is deployed again.
