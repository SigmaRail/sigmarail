# 0158. The per-date statement defines a capture's rows; how many statements read them is an implementation matter

- **Status:** Accepted (2026-12-28, [#1644](https://github.com/SigmaRail/sigmarail/pull/1644)). Rules 2 and 3 amended 2027-01-02 ([#1669](https://github.com/SigmaRail/sigmarail/issues/1669)): a `mean`, `sum` or `std` is read by month too. Rules 1 and 5 amended the same day ([#1669](https://github.com/SigmaRail/sigmarail/issues/1669)): a month's members come with their fields, in one statement
- **Date:** 2026-12-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.4. Supersedes [0041](0041-holding-ranks.md) rule 4 only. Extends [0051](0051-stored-screen-membership.md) rule 4 to the capture.
- **Need:** a backtest's data takes too long to read ([#1642](https://github.com/SigmaRail/sigmarail/issues/1642)). The owner agreed to the design on 2026-12-28: "I agree. Please proceed." ([comment](https://github.com/SigmaRail/sigmarail/issues/1642#issuecomment-8168582908)).
- **Cost:** no tables, rows or populate time. One more statement form to keep equal to the per-date one, which the tests check.

## Decision

1. **The per-date statement defines the result.** A date's `members` are the rows of the Universe query at that `as_of`. The row of a stock it doesn't list is the one 0041 rules 1 to 3 give at that `as_of`: the stock's own fields, its ranks placed against that date's population. A backtest reads those for the stocks it asks for ([0159](0159-a-backtest-reads-one-file-per-date.md) rule 8). How many statements compute them is an implementation matter.
2. **The capture doesn't change.** For the same data, a run's capture is the same to the byte however it was read, so its content hash, its `query_sql_hash` and its version stay as they are. A `mean`, `sum` or `std` over sessions meets this because both statements a backtest reads with add its values one at a time, oldest session first: a float total depends on the order it is added in, and ClickHouse's own `avg` and `sum` add in groups that depend on the blocks they read. Only a backtest's statements add in order. A stored screen, a preview and a paper session keep the plain statement.
3. **A query that could differ is read per date.** If a query's range statements can't be written, or a value could differ from the per-date one even in the last digit, the whole run uses the per-date statements. That is decided before anything is read, and the run's log says which way was used and why. A query is read by month only when everything it reads over sessions is on a list of what is known to be identical, so a node added to the language is read per date until it is put on the list. Today one thing is read per date: a history node that has another history node inside it beneath `all`, `any`, `if`, `coalesce` or `is_known`. These can be known when an input is not, so the per-date value can be known in fewer sessions than the range statement waits for ([0039](0039-history-functions.md)).
4. **Too little memory is not a failure of the run.** Dates that ClickHouse can't read in one statement within its memory limit are read in smaller pieces, down to the per-date statements for one date.
5. **A run is not one snapshot of the data.** One statement reads a month's members, their order and their fields, so these agree. A month with many members is read in several statements, and a query under rule 3 in one per date; the same then holds for each statement. If the data is loaded between two statements, a run can hold some months, prices or requested stocks from before the load and some from after it, and this is not noticed, except that an answer read after a load stops the run ([0159](0159-a-backtest-reads-one-file-per-date.md) rule 8). Reading per date has the same limit between dates.

## Why

0041 rule 4 said "one query per decision date". That fixed how the rows are read, when what matters is which rows they are. A long run spends its time on thousands of small statements that read almost the same rows. 0051 rule 4 already defines a range statement by its per-date one.

Rejected alternatives:
- rounding the values, or comparing them loosely, so that averages could be read by month too: it would hide real differences;
- adding whole numbers (each value times 2^100) for `mean` and `sum`: the order then doesn't matter, but very large and very small values need limits, and `std` would still be read per date;
- collecting a window's values into an array and adding that: the same number as adding them one at a time, for several times the memory;
- choosing the way month by month: one run would then mix two ways of reading.

## Consequences

- `v3_capture.build_capture` reads a calendar month at a time. A statement returns each date's members in order with their fields. A Universe with many members reads fewer dates in one statement.
- A paper session still reads its one date with the per-date statements ([0099](0099-live-session-inputs.md)).
- A change to the lowering must keep the range and per-date statements equal, value for value. The tests compare them on every date of their fixtures, and compare whole captures.
- A strategy whose Universe query is read per date under rule 3 reads no faster than before.
- The 2027-01-02 amendment changed the statement a backtest reads with, for a query with a `mean`, `sum` or `std` over sessions. Some of its values moved in their last digits, once, and the run's `query_sql_hash` changed. Finished runs keep the rows they captured. A paper session's statement and a stored screen's did not change, so neither is deployed or built again. For such a query, a paper session and a backtest of the same date can differ in a value's last digits.
