"""Size limits of a version 3 run's records (#206). Pure Python: the LEAN harness reads them."""

#: Largest session record (``sigmarail-v3-sessions.json``) SigmaRail stores and reports, in
#: bytes of JSON. Stored, it is compressed to about a tenth (Baseline's 2-year record: 43.5 MB
#: to 3.9 MB). Building a report reads the whole record, which takes about ten times its size
#: in memory (Baseline: about 410 MB more), so this limit needs about 2 GB of the local Docker
#: VM's 8 GB.
SESSION_RECORD_MAX_JSON_BYTES = 200_000_000

#: The LEAN harness projects the record's final size once this many sessions are recorded,
#: and stops the run early if the projection is above the limit.
SESSION_RECORD_PROJECTION_AFTER = 20
