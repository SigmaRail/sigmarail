"""Size limits of a version 3 run's records (#206, #208). Pure Python: the LEAN harness reads them."""

#: Peak memory a report takes per byte of the session record it reads, at most. Building a
#: report decodes the whole record. Measured with tracemalloc at about 9.5 for records of
#: 6 to 23 MB (Baseline's 43.5 MB record took about 410 MB more in production).
#: ``tests/test_session_record_scale.py`` measures it and fails above this bound; re-measure
#: with that test after changing how a report reads the record.
REPORT_MEMORY_PER_RECORD_BYTE = 12

#: Memory a single report may take: about a quarter of the local Docker VM's 8 GB, which
#: also runs the live stack and LEAN.
REPORT_MEMORY_BUDGET_BYTES = 2_400_000_000

#: Largest session record stored as one plain JSON text, and largest other artifact, in bytes of
#: JSON: the report memory budget over the memory a report takes per record byte. Paper runs and
#: records from before #1669 have that form, and reading one decodes all of it.
SESSION_RECORD_MAX_JSON_BYTES = REPORT_MEMORY_BUDGET_BYTES // REPORT_MEMORY_PER_RECORD_BYTE

#: Largest session record of a backtest (``session_record_file``), in bytes of its file, which is
#: also what is stored. Its readers decode only the parts they use, so what bounds it is moving the
#: whole file: storing it, and the first read, which copies it to disk.
#: ``docs/adr/0061-run-facts-and-tab-readers.md`` has the measurements behind it (#1669).
SESSION_RECORD_MAX_STORED_BYTES = 200_000_000

#: Bytes of plain JSON counted as one stored byte for what a backtest keeps to the end (orders and
#: their events, benchmark). Low on purpose: a test holds real-shaped orders to it.
SESSION_RECORD_KEPT_JSON_PER_STORED_BYTE = 3

#: The LEAN harness projects the record's final size once this many sessions are recorded,
#: and again after every later session. Each projection uses the faster of the average rate
#: so far and the rate over the last this-many sessions, so a record that grows faster later
#: in the run (holdings building up, turnover rising) is caught as it does.
SESSION_RECORD_PROJECTION_AFTER = 20

#: Most sessions one ``runFacts`` read returns (ADR 0061 rule 4). A run's first read copies the
#: whole record; the page bounds the reads after it, and every response (ADR 0064, #1594).
RUN_FACTS_PAGE = 260
