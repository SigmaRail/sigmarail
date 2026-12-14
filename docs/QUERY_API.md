# Core query API

SigmaRail core exposes read-only queries over its SQL-declared datasets. The generated
`spec/module-manifest.json` registers the core tables, field schema reference, and the
reviewed same-session joins among the five daily screening outputs. The SQL-derived
`spec/lineage-manifest.json` remains authoritative for table and column definitions.

Callers use `sigmarail_spec.DataQueryV1` with a stable dataset ID, stable field IDs,
and join relationship IDs from the module catalog. `sigmarail.query` validates those
references against the packaged manifests, compiles parameterized SELECT statements,
and executes only through ClickHouse's query method. It does not accept arbitrary SQL,
DDL, or caller-supplied join keys. Reads are limited to 1,000 rows and must include a
reviewed as-of/date range or a predicate.

Query-local computed fields use the versioned `sigmarail-spec` AST and compile to
parameterized ClickHouse expressions. Supported forms are boolean predicates,
arithmetic expressions, prior computed aliases, sums of prior aliases, and
`mean_available` over registered fields. `post_where` filters projected and computed
results. Caller-provided SQL is never accepted. Field offsets remain in the Spec AST,
but this executor rejects non-zero offsets until their temporal join semantics are
implemented.

The initial queryable table relationships are daily exact-grain joins on `(ticker, date)`.
Other SQL tables are registered as single-dataset sources, but their frequency and
as-of meaning remain `unspecified` unless separately reviewed. The API rejects
`as_of_date` queries for those tables; callers can still specify explicit predicates
on declared columns. No cross-frequency or provider-module joins are inferred.

An optional data module offers a table to this API by listing it under `datasets` in its
`manifest.json` (time key, as-of semantics, source IDs and a classification for each
column); column names, types and comments come from the module's generated `contract.json`.
Its dataset ID is `sigmarail.<module>.<table>` and a query names `module_id`
`sigmarail.<module>`. `list_datasets` lists core and module datasets, each row with its own
`module_id`. A query reads the datasets of its own module only; module datasets declare no
joins. The macro module offers `sigmarail.macro.ext_macro_rates_daily`, for example `date` and
`value` for `series_id = 'DGS2'` over a date range. Its values are published after the close
of their `available_date`, so the API refuses `as_of_date` on this dataset. A point-in-time
read for session D adds `available_date` before D to its filter.

ClickHouse grants remain the read/write security boundary. Configure the Studio/core
query connection with a read-only ClickHouse account. `sigmarail-load`, `sigmarail-populate`,
and schema reconciliation remain separate core operations and are not invoked by this API.

## LEAN compatibility API

Studio exposes the LEAN service contract at `/v1/meta`, `/v1/schema/sources`,
`/v1/schema/sources/{prefix}/fields`, and `/v1/universe/run`. These routes use the same
SigmaRail field registry and ClickHouse query compiler. The old `universe_query_v1`
request envelope is translated into stable Spec field IDs before execution. The initial
universe scope is the daily price/technical spine plus its four declared daily joins:
fundamentals, ratings, stage, and ownership. Unknown fields, undeclared joins, raw
`where_sql`, unsupported modes, and non-core source requests receive explicit validation
errors.

Universe runs accept date windows, deterministic ordering, computed fields, post-filters,
up to 5,000 rows per date, and a 500,000-row total cap. Responses echo the registry digest,
selected fields, computed aliases, ordering, and required frame fields so LEAN can fail
closed if the returned frame does not match its request. The metadata route keeps the
current dialect ID for wire compatibility while SigmaRail Spec becomes the canonical
query contract. Set `SIGMARAIL_QUERY_API_KEY` to require `X-API-Key`; during migration,
`SIGMARAIL_API_KEY` remains an accepted fallback.
