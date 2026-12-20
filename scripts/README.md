# SigmaRail Docker data updater

The data refresh runs in one `data-updater` Compose service. The container owns its
weekday 20:00 `America/New_York` schedule and sequentially runs the SigmaRail Sharadar
load followed by derived-metrics population. A failed load prevents populate. The job
connects to the already-running ClickHouse service; it does not start, stop, migrate,
or optimize ClickHouse. It is separate from the LEAN backtest worker, which requires
Docker socket access.

## Credentials

The Mac-side control script reads the existing ClickHouse credential entry and the
Sharadar API key from the local macOS Keychain. Compose grants those values only to the
updater service as files at `/run/secrets/clickhouse_password` and
`/run/secrets/sharadar_api_key`; they are not ordinary container environment variables
or image contents. For local Compose these are host-sourced secret mounts, not Docker
Swarm's encrypted-at-rest secret store. Keep Docker Desktop access restricted to the
trusted local user.

Store the Sharadar key in Keychain once:

```bash
.venv/bin/python -m sigmarail.credentials set-sharadar
```

ClickHouse credentials can be stored or replaced interactively with:

```bash
.venv/bin/python -m sigmarail.credentials set-clickhouse
```

No secret is entered on a command line or written to a SigmaRail YAML file by these
commands. The SigmaRail loader also accepts mounted secret-file paths through
`SIGMARAIL_SHARADAR_API_KEY_FILE` and `SIGMARAIL_DATABASE_PASSWORD_FILE`.

## Control commands

```bash
./scripts/data-updater.sh status
./scripts/data-updater.sh build
./scripts/data-updater.sh up
./scripts/data-updater.sh logs
./scripts/data-updater.sh run
./scripts/data-updater.sh stop
```

`build` and `up` build the image from a clean export of `origin/main` (`git fetch`, then
`git archive` into a temporary folder), never from this checkout, and stamp it with that
commit. Whatever branch, uncommitted or untracked files the work folder holds never reach the
updater. Both refuse while an update runs or a hold is set (#708).

`up` builds and starts only the `data-updater` service. It waits for the next scheduled
weekday time; it does not launch a production update immediately. `run` is the explicit
one-off production update. Both require acknowledgement. The updater's input CSVs and
logs persist in the `sigmarail_data_updater` Docker volume.

Start the container schedule only after confirming its ClickHouse database target and
retiring any old schedule that writes to the same datasets. Do not run the old VeraBase
schedule and this updater against the same production tables after cutover.

## Development container

Development work never runs in the nightly `data-updater` container. The Lead runs the work
folder's data code against staging in a second container, `data-dev` (ADR 0133):

```bash
SIGMARAIL_LEAD_DATA_STEP=1 ./scripts/data-dev.sh up
SIGMARAIL_LEAD_DATA_STEP=1 ./scripts/data-dev.sh run sigmarail.populate --mode prod --plan
SIGMARAIL_LEAD_DATA_STEP=1 ./scripts/data-dev.sh stop
./scripts/data-dev.sh status
```

It is the updater's image, settings and secrets with no scheduler. The work folder's
`src/sigmarail` and Spec package source are mounted read-only and come first on the import
path, so a job runs exactly what the work folder holds; nothing is copied and no image is
rebuilt. `up` starts only this container. `run` refuses from a secondary worktree, while
`origin/main` holds work the branch lacks, and while a load or populate runs in either
container. Both containers share the `sigmarail_data_updater` volume, and so the populate
lock and the logs. The image holds the installed dependencies: after a dependency change on
`main`, run `data-updater.sh build` and `data-dev.sh up` again.

While a staging fix is in development the nightly run is suspended: `data-updater.sh stop`.
It is started again with `data-updater.sh up` when the owner and the Lead agree the tables
are stable. `scripts/data-secrets.sh` holds the Keychain reads both scripts use.
