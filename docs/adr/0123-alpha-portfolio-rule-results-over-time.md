# 0123. Alpha and Portfolio rules show what each line admits on every session: before a run when the rule reads only market facts, from the run record otherwise

- **Status:** Accepted (2026-12-16, #1244), by the owner
- **Date:** 2026-12-15
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md) §4.2 (namespaces) and §4.6 (slots). Extends to Alpha and Portfolio what [0114](0114-condition-counts-every-session.md) gives the Universe query (per-line `left`, `alone` and `unknown` on every session) and what [0097](0097-universe-members-after-rules-preview.md) gives Universe rules (one evaluation function shared with the runtime). Uses [0054](0054-slot-authoring-facts.md) rule 3 (a rule's lines), [0062](0062-stored-condition-results.md) rules 1 and 5 (what can be known before a run, and how a preview is labelled), [0061](0061-run-facts-and-tab-readers.md) rules 1 and 4 (the run record and its one reader), [0040](0040-named-setups.md) (several Alpha rules per symbol, `also_true`), [0094](0094-portfolio-first-target-wins.md) (the first Portfolio target wins), [0095](0095-allocation-limits-read-market.md) (limits read market facts) and [0053](0053-bucket-aggregation.md) (buckets). Draws the `scr` fields of [0055](0055-screen-metric-facts.md), including the draft 0122's outcome components (#1243). Issues #1157, #1178, #1143, #439.
- **Need:** owner, #1157 (2026-12-13): "the per-condition history that stage 3 (#1143) gives Universe conditions is also wanted for Alpha insights, Portfolio targets and Risk rules … Rules that depend on the run's path must say they need a run, never an estimate." Owner, research channel, 2026-12-15: "I want to have some rendering in both the alpha slot and the PCM slot, along with the way that we've done the rendering in the universe slot, so we can see how those signals impact an overall metric of membership in that rule over time. There needs to be some way to express how that metric is impacting the population of insights or targets that is being selected from", and, on this design: "Yes, write it". Accepted by the owner on 2026-12-16.
- **Cost:** nothing stored. One preview reader for Alpha rules (0097's evaluation function over a range), one addition to the run reader (`runFacts`) that counts lines from the run record, each session's evaluated `scr` values kept in the run record, the answer shape of 0114, and the shared condition row in Studio (#1143, #1178) reused on Alpha and Portfolio rule rows. Risk and Execution are not in this record.
- **Issues:** [#1251](https://github.com/SigmaRail/sigmarail/issues/1251) (pre-run Alpha counts, rules 1–3), [#1252](https://github.com/SigmaRail/sigmarail/issues/1252) (`rule_counts` from a run, rule 4; its `scr` part waits on [#1248](https://github.com/SigmaRail/sigmarail/issues/1248), 0055 resumed) and [#1253](https://github.com/SigmaRail/sigmarail/issues/1253) (Studio rows, rules 5–6), all under #1157.

## Decision

### 1. What is counted

For each Alpha or Portfolio rule and each session, over the rows the rule evaluated that session:

- **Lines.** As 0054 rule 3 and 0114 rule 1: the items of the rule's top-level `all`, else the whole `when`. For each line, `left` (rows that pass it and every earlier line), `alone` (rows that only it removes) and `unknown` (rows where it is unknown, never folded into false, 0003).
- **The rule.** `evaluated` (rows it saw) and `matched` (rows where the whole `when` is true and the rule acted).
- **The slot's outcome**, which rules 3 and 4 name per source.

The answer has 0114 rule 5's shape: a summary over the range (mean, least and most of every count), then a series in the request's 0053 bucket, each count as `{mean, least, most}` over the bucket's sessions. Studio asks for `session`, and the shared condition row draws both slots as it draws Universe lines.

### 2. What can be counted before a run

A rule is **market-only** when every line reads only `row`, `param`, `def`, `mkt`, `regime` and `scr`: 0062 rule 1's per-ticker and per-date kinds, with `scr` per-date (0055 rule 3). Its counts can be computed before a run.

A rule that reads `cand`, `pos`, `sym`, `acct`, `order` or `grp`, or has `once`, is counted only from a run (rule 4). Before a run its row says **"Known only in a run: this rule reads `pos`, `order` and `sym`"**, naming what it reads, and shows no number (#1157: never an estimate). Lines before its first run-state line are not counted on their own either, because `alone` and `matched` need every line.

Every Portfolio rule evaluates candidates, which are insights the run made (`cand`), so Portfolio is counted only from a run. In the example [`trend-template-breakout.json`](../../packages/sigmarail-spec/examples/v3/trend-template-breakout.json), `p1` also reads `pos.is_open`, `order.is_pending` and `sym.cooldown_active`.

### 3. Before a run: Alpha

- **Population.** Each session's Universe members after the Universe rules, from 0097's evaluation. Where 0097 refuses (a Universe rule with `once`), this view refuses with 0097's reason. Holdings are not in the population, because which symbols are held is run state; the view says "members only; holdings depend on the run".
- **Evaluation.** Each market-only Alpha rule runs through the function the runtime's `decide` calls, as 0097 rule 1 does for Universe rules, with `regime` replayed from the window's first session (0097 rule 2) and `scr` read from 0055's capture over the window. Every session is evaluated and none sampled; the window follows 0097's limit of 260 sessions until a record makes longer ranges affordable.
- **Outcome.** Per session, the symbols any Alpha rule matched. They are called **matched**, never insights or entries (0062 rule 5): a run also evaluates holdings, and insight lifetimes (0081) depend on its history.
- **Served.** One GraphQL query, `sigmarailRuleCounts(tenantId, document, slot: alpha, start, end, bucket)`, called by Studio and by one MCP tool, `GetSigmaRailRuleCounts` (principle 8). It takes the edited document, as 0097 does, so an unsaved edit shows its effect before a backtest.

### 4. From a run: Alpha and Portfolio

- **Source.** The run record (0061 rule 1, read from the blob until 0061 rules 2–3 are built) already keeps, per session, symbol and rule: the status, unknown paths, the values of every `row` field and state path the condition read, `also_true`, and for Portfolio the allocation `Decision` (status, weight, requested, limit, reason) and the evaluated limits. Checked in `runtime.py` and `allocation.py` on main (fb4f157).
- **Lines are re-evaluated, not recorded.** Each line is evaluated on the rule's recorded values plus that session's `param`, `def`, `mkt` (from the capture, 0014), `regime` (from the record) and `scr`. The run record gains each session's evaluated `scr` values, as it keeps `regime`; that is this record's only addition to the run. A test checks, on synthetic runs, that the re-evaluated lines give the recorded rule status on every traced row; a mismatch fails the reader, never a silent count.
- **Alpha outcome.** Population: members and holdings, as the run evaluated them. Per session: `matched` per rule, **insights** (rows whose effects set an insight; now they are insights, because the run made them), and `also_true` (rows a terminal effect of an earlier rule shadowed, 0040).
- **Portfolio outcome.** Population: live insights and holdings. Per rule: lines, `matched`, and `targeted` (the first matching target wins, 0094). Then allocation, per session, counted by `Decision` status: `added`, `kept`, `increased`, `retargeted`, `scaled`, `capped_max_weight`, `capped_room`, `clipped`, `exited`, and `skipped` split by its cause (`max_positions`, `overflow`, a group limit), beside the evaluated limits. This is where a metric that sizes rather than gates shows its effect: a `max_positions` that reads `def.positions_level` (0095, as the draft 0122 extends it) is drawn as its value per session over the targets it skipped.
- **Served.** `runFacts(run, view: alpha | portfolio, …)` (0061 rule 4) gains `rule_counts` in this record's shape, within its 260 sessions per call; the MCP tool that reads run facts gains it too.

### 5. The metric is drawn beside the counts

When a line reads a per-date value (`mkt`, `regime` or `scr`), its row's second lane draws that value on the same sessions, with the line's threshold where the line compares it with one. A per-date line has one value per session, so it passes every row that session or none: the chart shades the sessions it closes, and its `alone` there is the rows it alone removed. A `def` or allocation limit used by a rule's actions, when it reads only per-date values, is drawn the same way under the rule.

Example, `trend-template-breakout.json` with 0122's rates:

| Row | Line or value | Lane 1 (counts per session) | Lane 2 (per-date value) |
|---|---|---|---|
| Alpha `a1`, line 1 | `row.breakout_signal` | members with a breakout (`left`) | none |
| Alpha `a1`, line 2 | `scr.breakouts_follow_through_rate_20 >= 0.8 * scr.breakouts_follow_through_rate_250` | breakouts left after the gate; `alone`: breakouts it alone removed | the ratio of the two rates, with 0.8 marked; closed sessions shaded |
| Portfolio `p1` | its three run-state lines | from a run only | none |
| Allocation | `max_positions` = `def.positions_level` | `added`, `skipped (max_positions)` | the evaluated limit per session |

### 6. Same component, same words

The rows use 0114's names (`left`, `alone`, `unknown`, `matched`), the shared condition row of #1143 and the editor of #1178, so Universe, Alpha and Portfolio read alike. A per-session count is never called a trade or a position. The run funnel of #439 (#522) is unchanged and remains the overview of stages; this record is the per-rule view under it.

## Why

The owner wants to see, before trusting a backtest, how each Alpha and Portfolio condition changes the population it selects from, the way the Universe page now shows each query line on every session. Market-only Alpha rules can be counted before a run exactly as Universe rules are, through the same function the runtime uses, so the counts equal the run's for those rows. Portfolio rules and Alpha rules that read run state cannot: candidates, positions and orders exist only in a run. #1157 asks for those to say so, and the run already records enough to count them without new storage.

Rejected:
- **Estimating run-state rules before a run** (for example, treating every insight as a candidate with no positions): #1157 forbids an estimate, and the numbers would differ from the run in exactly the sessions that matter.
- **Storing per-line results** (0062's `condition_results`, deferred by 0064): a per-session count of a market-only rule is cheap to compute, and run-state lines are recomputed from the record.
- **Recording every line's result in the run record:** the record already holds the values each condition read; re-evaluating with the Spec's evaluator gives the same answer, checked by a test, without growing every session's blob.
- **Counting Alpha in ClickHouse SQL as 0114 does:** Alpha's population is the Universe members after the Universe rules, which 0097 evaluates in the runtime's function; a second SQL implementation would be a second definition (principle 6). 0097's 260-session limit applies until measured otherwise.
- **Including Risk and Execution now:** the owner asked for Alpha and Portfolio. Risk rules mostly read `pos` and follow rule 4 unchanged when a need names them.

## Consequences

- **Pre-run Alpha excludes holdings** and is labelled so; the run view includes them.
- **The run record grows** by each session's `scr` values, a few numbers per session.
- **A rule with `once`, or any run-state read,** shows "Known only in a run" before a run, never a number.
- **#1157** is answered for Alpha and Portfolio by this record; Risk stays open on it. **#1178**'s editor draws these rows.
- **0122** depends on this record only for display; neither blocks the other.
