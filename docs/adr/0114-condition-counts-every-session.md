# 0114. One reader counts each condition's rows left and rows removed alone on every session of a range, computed in ClickHouse

- **Status:** Accepted (2026-12-13, #1140), by the Lead (ADR 0065 rule 8); removals approved by the owner (#1139 outcomes 4–5)
- **Date:** 2026-12-13
- **Context doc:** [slot-authoring.md §3](../architecture/slot-authoring.md#3-condition-evaluation-adr-0054-rule-3). Builds on 0003, 0051 rule 4, 0054 rule 3, 0071 rule 2, 0104 and 0113. Issue #1140, part of #1139.
- **Need:** the owner's request of 2026-12-13 ([#1139](https://github.com/SigmaRail/sigmarail/issues/1139)), outcome 2: "Each condition row shows left and alone for the selected date, and a chart of both over every session of the backtest period, on both screens." It lifts the part of 0064's deferral named in rule 3.
- **Cost:** no table, column, backfill or populate step; nothing stored. One core function, one GraphQL field and one MCP tool. History range lowering in `query_range_sql.py`, with its range-equals-per-date tests. A chart request scans the range's screener rows, in chunks.

## Decision

1. **What it counts.** For a version 3 query, its params and a session range, SigmaRail core returns, for every session in the range: `scanned`, `matched`, `members` (`matched` capped by `limit`), `cut` (the rows the `limit` removes, `matched` less `members`), and for each line (0054 rule 3: the items of a top-level `all`, else the whole `where`) `left`, the rows that pass it and every earlier line, `alone`, the rows that only it removes, and `unknown`, the rows where it is unknown. Unknown is not true (0003), and is counted, never folded into false. The definitions are today's `count_funnel`; one session is the selected date.
2. **Computed in ClickHouse, bounded.** Each line is a column of one range statement over the screener and its siblings (0071 rule 2), aggregated by date with `countIf`; no row reaches Python. The range runs as consecutive chunks of at most 260 sessions, each one statement under a per-query memory cap set in backend settings; the whole request shares the screen time limit (#420), as the backend's deadline client already applies to every query it sends. A chunk that stops refuses the whole answer with `query_time_limit` or `query_memory_limit`; no partial series is returned.
3. **History nodes over a range.** 0051 rule 4's range lowering of history nodes is lifted from 0064's deferral: on every date, a history node equals what `query_to_sql` returns for that `as_of`, and is unknown where that date's warm-up window holds too few sessions. Tests compare the two on every date of a synthetic fixture. Stored membership (0051) still skips masks with history nodes, so no new backfill starts; that, the 504-session refresh tail and `condition_results` (0062) stay deferred.
4. **One operation.** The backend adds `sigmarailQueryConditionCounts(tenantId, query, params, start, end, bucket, base, groupBy)`, served by Apollo MCP as `GetSigmaRailQueryConditionCounts`. Invalid queries are refused as 0104 rule 4 says. The `document` form of `PreviewSigmaRailScreen` (0054 rule 3) is unchanged.
5. **Every session counts; the answer is sized to the question.** No session is sampled. The answer opens with a summary over the range: per line, the mean, least and most of `left`, `alone` and `unknown`, and the sessions where `cut` is above zero. Then the series, in the request's 0053 bucket (`session` … `year`; when none is named, the finest with at most 260 points). A bucket gives each count's mean, least and most over its sessions, and its `sessions`. Studio asks for `session`. An optional `base` query is answered on the same sessions beside the edited one, so an agent compares the two without a second call.
6. **Per sector.** With `groupBy: sector`, `matched` and `members` are also counted per sector on each session, sector being the point-in-time spine field (0047). This replaces `GetSigmaRailScreenSectorRange` (0113 rule 7). `universe_history` is not changed by this record.

## Why

Today's funnel counts one date and pulls every row into Python, and the Universe history samples 60 sessions, so a condition's effect over a backtest period can't be seen. Counting in ClickHouse returns a few numbers per session, and chunking keeps each statement inside the warehouse's memory limit. Storing results (0062) would add tables and backfills that a computed count doesn't need. The MCP tool is principle 8: a capability Studio has, an agent reaches through the MCP.

## Consequences

- A test asserts that this reader's `left` and `alone` equal the `document` funnel's `after` and `removes_alone` on every date of a fixture.
- `range_supported` no longer decides what stored membership registers; `screen_store` keeps its own skip of masks with history nodes.
- A long range costs one scan per chunk, and a range that doesn't finish within the screen time limit is refused, not shortened. The chunk size and memory cap are measured on staging before the chart ships.
