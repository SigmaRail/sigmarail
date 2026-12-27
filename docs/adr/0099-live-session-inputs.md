# 0099. A paper deployment reads each session's inputs from a per-session capture file, written after the daily load

- **Status:** Accepted (2026-12-09), by the Lead (ADR 0065 rule 8)
- **Date:** 2026-12-09
- **Refined by:** [0150](0150-always-on-paper-container.md) (2026-12-27, #1543, the owner): rules 1, 2, 4 and 5: the session file also holds price bars, held tickers come from the saved account, cash and account type are stated at the start, and the broker is LEAN's own.
- **Amended:** 2026-12-10 (#883, the build's open points), accepted by the Lead 2026-12-10 (ADR 0065 rule 8). Each item fixes what the rule it names left to the build:
  - **Rule 5, `mode`.** Only a paper spec carries `mode`, and its one value is `paper`. A backtest spec has no `mode` field, and `mode: backtest` is refused, so each run has one spelling. Absence is a fixed meaning, not a fallback (0007). `parse_run_spec` gains a second, paper-only field set beside the backtest's, and every existing backtest spec keeps its hash.
  - **Rules 2–3, what the hash is checked against.**
    - The producer writes the date's file, then appends a line `{date, sha256}` to `capture/index.jsonl`, which is only ever appended to.
    - At the decision, the harness hashes the file and compares it with the index line for that date. A missing line, a second line for the date, or a mismatch skips the session (rule 3).
    - The decision records the hash it computed.
  - **Rule 1, the daily-load marker.** The producer starts for D only when a stored marker says every table that the deployment's Universe query, market row and cost rows read is loaded through D. The data area names the marker in its pull request, and the Architect reviews it. `build_state` date pieces ([0068](0068-lineage-fingerprints.md)) are the expected home, once the populate driver writes them. A timer or the load job's exit alone isn't enough. The producer records the marker's fingerprint (`fp`) for each table it read. If a later marker for D has a different `fp`, D was loaded again after the file was written: that is rule 2's correction case, an alert, and the file stays.
  - **Known limit of the marker** (2026-12-10, #896). The `fp` covers D's rows only. A reload of an earlier date changes D's derived columns, so it rewrites D's row and is caught. A reload of an earlier date that a history node (`lag`, `window`; 0039) reads directly is not caught: a later rebuild of stored data can then differ from the file without an alert. The file still records what the decision read. A strategy that reads the market refuses D (`NotLoaded`) when D is marked loaded but its market row is missing, so a rebuild race never becomes the regime's `missing` setting.
  - **Rules 2 and 5, the initial capture.** A paper package's initial capture holds the query's fields and no dates. Its hash is that empty capture's. Every date a deployment reads comes from the producer, so a deployment never reads a backtest's capture.
  - **Rule 7, the morning deadline.**
    - A closing sale held for its stop's confirmed cancel ([0028](0028-resting-session-orders.md) rule 6, as 0098 rule 5 says at the close) must be sent by 09:25 ET, three minutes before Alpaca stops taking `opg` orders (about 09:28).
    - If the cancel isn't confirmed by then, there is no sale, and the stop is re-placed if the cancel confirms later, so the position never opens unprotected. The next decision decides again. The trace records `cancel_unconfirmed`, which 0028 rule 6 gains beside `stop_filled_first`.
    - A resting stop doesn't trigger before the open, so `stop_filled_first` can't happen in the morning.
    - A reverse split takes effect before the open, so a held sale can round to nothing then. It is resolved with nothing sent, and the trace records `split_to_none`, which 0028 rule 6 gains beside `cancel_unconfirmed` and `stop_filled_first` (amended 2026-12-10, #896, accepted by the Lead).
- **Refined by:** [0098](0098-live-decisions-at-the-close.md) (2026-12-09, #819): a live `at_close` run spec also states `stand_in_source`, and a date may have a stand-in file, `capture/<D>.stand_in.json`, beside the nightly file.
- **Context doc:** [contracts.md](../architecture/contracts.md), "Run settings, costs and input capture"; `src/sigmarail/v3_capture.py` (`build_capture`, `market_rows`), `src/sigmarail_lab/v3/runtime.py` (`Capture`), `src/sigmarail_lab/v3/run_package.py` (`parse_run_spec`), `src/sigmarail_lab/v3/lean_algorithm.py` (`_decide_session`, `_check_record_size`, `_write_sessions_artifact`). Refines:
  - [0014](0014-run-input-capture.md): who appends a live session's inputs, when, and how it is hashed;
  - [0007](0007-explicit-run-settings.md): a live run spec's mode, end and brokerage, and that its cash is read from the broker.

  Builds on [0015](0015-timing-price-basis-stops.md) (live: skip a session whose data isn't loaded), [0012](0012-strategy-state.md) (live state), [0029](0029-application-boundaries.md) (the algorithm never calls the backend), [0041](0041-holding-ranks.md), [0047](0047-pit-classification.md) and [0061](0061-run-facts-and-tab-readers.md). Issue #883. Hosting is [0100](0100-paper-deployment-hosting.md).
- **Need:** #33 M3, paper trading of the all-slots MVP (#267). No version 3 strategy can run live: the harness reads Universe rows only from a fixed capture, so a live deployment would skip every new session (#883).
- **Cost:**
  - Stored: one capture file per session per deployment, about the size of one data date in a backtest's capture (tens of kB).
  - Build: one producer function and its scheduled job, the harness's per-session read, and the run spec's live form.

## Decision

1. **A producer writes each data date's inputs.**
   - After the daily load finishes for data date D, the deployment host (0100) runs the producer for each active deployment.
   - It runs the backtest's queries for that one date: the Universe query for the members, the held-rows query for the others, the market row, the classification counts (0047) and, for expression costs (0046), the cost rows. Each field keeps its one definition (principle 6).
   - **The others differ from a backtest's.** A backtest's others are every ticker that is a member on any date of the run, which includes future dates. Live, the others as of D are every ticker that was a member in any session of the deployment through D, plus every ticker it holds or has an open order in. They are ranked as 0041 ranks held rows.
   - The runner starts the producer when the daily update records D as loaded. The build names that marker. The producer reads ClickHouse with a read-only user.
   - The LEAN algorithm only reads the file; it never queries the warehouse or calls the backend (0029).
2. **One file per data date, hashed and never rewritten.**
   - The file is `capture/<data date>.json`, in the deployment's project. It holds one date of the version 2 capture format (members, others, market, classification and cost rows), under the deployment's query hash.
   - Live, the harness reads the cost rows and classification counts from that file, not from the package's initial capture.
   - The decision that reads it records the file's sha256 in its session record (0061).
   - A file for a date already written is never rewritten. A correction is an alert and a new deployment, not a silent change, so a deployment's record always says which inputs each decision read.
   - The run package keeps the hash of its initial capture, as 0014 says. The per-session hashes extend it.
3. **No file, no decision** (0015, live). If the file for the decision's data date is missing when the decision runs, or its hash doesn't match, the session is skipped and an alert names the date and the reason. Stale data is never used. Resting orders and stops keep working. An alert is written to the session record and the deployment's status, which Monitor shows.
4. **New tickers.** A ticker first seen in a session's file is subscribed at that decision. Its data date's daily bar comes from LEAN's own price data (`History`), which 0029 allows. Without the bar it reads as having no price (0042) that session.
5. **The live run spec** (0007, "live mode"):
   - **`mode: paper`**, and a start session. `end` is required for backtests and absent for `paper`.
   - **Cash:** the runner reads the broker account's cash when the deployment starts and writes it into the spec as `cash`. The spec stays complete, and live the broker is authoritative (0012).
   - **Benchmark and costs:** copied from the approval run, the run the promotion gate checked (0065 rule 8), so the deployment's report compares like with like. Stated costs size orders and appear in the report; the fills carry the broker's real fees, and the report shows both.
   - **Brokerage:** `alpaca`, added beside `default`, with the account type of the broker account.
   - **Data:** the per-session files of rules 1–2 stand in for a data snapshot.
   - The spec fails to parse without a field it needs. There are no fallbacks (0007).
6. **The record over an open-ended run.**
   - A live deployment writes its session record after every decision and fill, not only at the end, so the Monitor and the run facts (0061) can read it.
   - Each decision writes its own file, `sessions/<session>.json`, and appends a line to `sessions/index.json`. The 0061 reader reads the index. No file is rewritten, so the cost per decision stays flat.
   - Without an end there is no record-size projection; the check is already off when no session count is known.
7. **`before_open` only.** The file for D−1 must exist before the decision at 09:00 ET, and the nightly load finishes hours earlier. Live `at_close` stays refused (0096 rule 7) and waits for its own record, [0098](https://github.com/SigmaRail/sigmarail/pull/884) (proposed).

## Why

0014 already says live runs append each session's inputs. This record says who appends, when, and how a reader can tell which inputs a decision used. Running the backtest's own capture one date at a time keeps one definition from backtest to live. One immutable file per date with its hash in the decision's record makes a live record as reproducible as a backtest's.

Rejected:
- **The harness querying ClickHouse at decision time:** 0029 forbids it, and the result couldn't be reproduced afterwards.
- **One growing capture file:** each append changes the hash of everything already read.
- **Rewriting a date's file after a data correction:** a past decision's record would then name inputs it never read.

## Consequences

- **Data area:** a one-date producer (members, others as of D, market, classification, cost rows), with focused tests that its members, market and classification equal the backtest capture's entry for that date.
- **Deployment host (0100):** the scheduled job after the daily load, for each active deployment.
- **Runtime:**
  - a session-by-session `Capture` that adds a date and checks its hash (the frozen dataclass becomes one that accepts added dates), with cost rows and classification per date;
  - the live read in `_decide_session` and rule 3's skip;
  - rule 4's subscriptions;
  - rule 6's record writing;
  - the live run spec in `run_package.py`: `mode`, an optional `end` for paper, and the `alpaca` brokerage.
  - Tests are synthetic, with no broker.
- **contracts.md:** the "Run settings, costs and input capture" row adds 0099.
- **Additions only:** backtests, their capture and their hashes are unchanged.
