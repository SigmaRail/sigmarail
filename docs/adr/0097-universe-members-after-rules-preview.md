# 0097. The Universe page previews members after the Universe rules, for the document as edited

- **Status:** Accepted (2026-12-09), by the Lead (ADR 0065 rule 8)
- **Date:** 2026-12-09
- **Context doc:** [contracts.md](../architecture/contracts.md), "The five slots" and "GraphQL operations"; `src/sigmarail_lab/v3/runtime.py` (`decide`, the Universe step), `sigmarail_spec/rules/rule.py` (`RuleSet.evaluate`), `src/sigmarail_lab/v3/regime.py` (`RegimeState`), `src/sigmarail/universe_v3_results.py`. Builds on [0006](0006-slot-no-match.md), [0081](0081-slot-fixed-behaviours.md) rule 2 (a matched exclude wins), [0003](0003-three-valued-logic.md), [0033](0033-market-regime-and-drawdown-pause.md) (regime), [0053](0053-bucket-aggregation.md) (buckets, no sampling) and [0029](0029-application-boundaries.md). Issue #812, part of #810.
- **Need:** #33 M3, and the owner's teaching priority of 2026-12-08 (#673). The Universe page (#810, re-spec on #750) must show who the strategy as edited would hold as members. Today the live endpoints run only the query, so a person writing a Universe rule sees nothing change until they run a backtest. [0062](0062-stored-condition-results.md) keeps previews "before Universe rules", and [0064](0064-defer-unneeded-scope.md) defers 0062, so no record serves this.
- **Cost:** none stored. One shared Universe-step function in the runtime, a core function, one GraphQL query with its MCP tool and REST route, and focused tests. Each request runs the Universe query once for every session of its window, at most 260, plus one market query when a Universe rule reads `regime`. The query-only history still samples 60 sessions; that is the gap 0053 rule 4 already orders removed, not a precedent.

## Decision

1. **The same Universe step as a run.**
   - For a session's data date, the preview runs the edited document's Universe rules on each query row, through one function that the runtime's `decide` also calls. There is no second implementation.
   - A rule reads what it reads in a run: `row` (with `row.in_universe` true), `param` (the document's values), `def`, `mkt` (that data date's market row) and `regime`.
   - `RuleSet.evaluate` runs every Universe rule: `include` and `exclude` are not terminal, so no rule stops another.
   - A row is a member when some rule's effects include it and none exclude it (0081 rule 2), as `decide` computes it from the trace's effects. No match means not a member (0006). An unknown condition doesn't match (0003). A rule can match with no effect, when an action's input is unknown; it then decides nothing.
   - The view needs the document's Universe part to pass Check (for example, `regime` is readable only when the document declares a regime block). Otherwise it shows Check's problems.
   - The view's date axis is the data date, the session whose data the rules read, not the decision session. Under `before_open`, data date D feeds the decision before D+1's open. Under `at_close`, it feeds the decision at D's close (0015, 0096 rule 3).
2. **Regime from the window's first session.**
   - When a Universe rule reads `regime`, directly or through a `def`, the regime state is replayed over every session of the requested window. It starts off with zero counters at the window's first session, as a backtest over that window starts.
   - A session with no market row follows the block's `missing` setting, as in a run (0033).
   - A paper or live deployment restores its saved regime state instead, so the preview matches a backtest, not a deployment.
   - A run that started earlier can differ during the first `confirm_on` or `confirm_off` sessions, and the view says so.
   - Without a `regime` read, nothing is replayed.
3. **`once` rules: no preview.** If any Universe rule has `once`, the after-rules view is refused with a plain reason: *"A Universe rule here acts only once per run, so its members depend on the run's history; run a backtest to see them."* Whether a rule has already fired is run state, which a preview can't know.
4. **The served shape.** One new GraphQL query beside the universe facts query (`sigmarail_universe_facts`), which Studio and the MCP tool both call, with no REST route (0029, principle 8). It takes the edited document, because an unsaved document has no stored facts:
   - **History.** Each point is a 0053 bucket, with its `bucket_start`, `bucket_end`, last session and `sessions`. Its `members_after_rules` is the mean over the bucket's sessions, with `members_after_rules_min` and `members_after_rules_max`, beside the query's member counts. The chart labels it "mean over sessions" (0053 rule 5).
     - Every session of the window is evaluated, and none is sampled (0053 rule 4).
     - For this series only, a window over 260 sessions is refused with a plain reason, *"Members after the rules are shown for up to 260 sessions; choose a shorter range."*, until a record makes long ranges affordable. The query's own member counts stay bucketed over any range.
   - **Members on one data date** in the window:
     - Each query row's `included`.
     - Its `matched` rules: those with at least one effect, each with its effect (`include` or `exclude`).
     - Each rule's status as the run trace records it (`matched`, `false`, `unknown`).
   - **No "deciding rule".**
     - The runtime picks none. Every matched rule applies, and any exclude wins.
     - The page words the outcome from `matched`: *"Kept by: <include rules>"*, *"Left out by: <exclude rules>"* or *"No rule matched: not a member"*.
5. **Labelled as a preview.**
   - The view says these are members for the document as edited, read on each data date, before Alpha. Held symbols that leave the universe aren't in it.
   - It is not a run: a run's own Universe trace (0061) stays the record of what a run did.

## Why

A person writing a Universe rule needs to see its effect at once. Sharing the runtime's Universe step keeps the preview exact (principles 2 and 6). Universe rules read no position or account state, so the only run state to rebuild is the regime counters and `once`. Replaying the regime from the window's start is what a run over that window does. `once` can't be rebuilt without a run, so the view says so rather than show members no run would have.

Rejected:
- **Sampled sessions,** as the query-only history still does. 0053 rule 4 forbids one session standing for a bucket.
- **A "deciding rule" (the first matched exclude, else the first matched include):** it names a pick the runtime doesn't make, and "first" needs an order that changes no result. The matched rules and their effects are the facts.
- **Evaluating `once` rules as if never fired:** it shows members a run wouldn't have.
- **Stored after-rules results per session (0062):** they are deferred by 0064, and a document being edited has nothing stored.

## Consequences

- Build (Spec and backend developer, with the runtime developer reviewing the shared step in `runtime.py`):
  - the shared Universe step;
  - the core function;
  - one GraphQL query and its MCP tool, which Studio also calls;
  - focused tests, including one where the preview and a run's Universe trace agree on the same document, data date and rows.
- Studio's Universe page shows the after-rules series and the per-row outcome in the words of rule 4. It falls back to the latest run's trace only when the view is refused, saying why.
- Additions only: no document field, hash or behaviour changes.
