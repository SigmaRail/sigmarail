# SigmaRail scripts

Every file in this folder has one row here; a test (`tests/test_scripts_index.py`) fails when
a script has no row or a row has no script. "Paused" means the script is kept but nothing runs
it today.

| Script | What it does | Who runs it | State |
| --- | --- | --- | --- |
| `status.sh` | One read-only report: the work folder's branch and the promotion pull request (`staging` to `main`), the count of unmerged branches past two days, the staging containers and their revisions, running data jobs, the updater hold. | Anyone, first thing in a session | live |
| `merge-to-staging.sh` | Merges finished branches into `staging`, pushes it, and removes each branch and its worktree (ADR 0163 rule 8). | The Lead, from the work folder | live |
| `agent-board.py` | Shows work in flight and claims an issue by creating its branch, cut from `staging`. | The Lead | live |
| `data-dev.sh` | Runs the work folder's data code against staging in the development container (ADR 0133). | The Lead | live |
| `data-rebuild.sh` | Runs a long staging rebuild (a full populate) in its own container, from a checkout of its own beside the work folder (ADR 0163). | The Lead, with the owner's yes and reason for that run | live |
| `data-updater.sh` | Builds, starts, stops and holds the nightly updater container, always from `origin/main`. | The Lead | live; the nightly run is suspended while a staging fix is in development |
| `data-secrets.sh` | The Keychain reads, Compose settings and `clickhouse-route` check the data and paper scripts share. | Sourced by `data-dev.sh`, `data-rebuild.sh`, `data-updater.sh` and `paper-runner.sh` | live |
| `paper-runner.sh` | Starts or replaces the paper runner's container with its price key from the Keychain, and shows it and the paper deployments' containers. It never stops a paper deployment, and `up` refuses while `clickhouse-route` is not running. | The Lead | live |
| `daily-update.sh` | The nightly job itself: the Sharadar load, a populate of the recent dates, the audit, rates and minute bars, then a populate of the stale history. Before it would pass `SIGMARAIL_HISTORY_PIECE_LIMIT` pieces (100,000 unless set), at its start or partway, and counting what unapproved history runs rebuilt since the last complete one, the history populate is held for the owner's approval. It stays held on later nights until an approved one of the whole schedule completes, or nothing is stale; the night still counts as updated. | The updater container's scheduler | live |
| `check-part-files.sh` | Read-only check that every active ClickHouse part has the files its checksums name. | The Lead, after a ClickHouse host problem | live |
| `compare-screener-components.py` | Runs a screen, a look-back and a query over all three component tables on the present screener table and on the components; prints whether the results are equal, and each way's time and memory; read-only (#1682). | The Lead, before queries switch to the component tables | live |
| `compare-compiled-statements.py` | Compiles every screener query in the repository, and one for each field, with two commits' code (or a commit's and this checkout's) and lists each statement whose text or values differ; reads no database (#1682). | A developer or reviewer of a change to how queries compile | live |
| `list-scaled-closes.py` | Lists the `sep`/`sfp` tickers whose `close` differs from `closeunadj` with no recorded action to explain it; read-only, on a sample or every ticker (#1682). | The Lead, before and after repairing them | live |
| `measure-minute-bars.py` | Measures how soon a finished minute's bar appears at Alpaca, through one live regular session; read-only, no orders (#1577). | The Lead, once, in a session | live |
| `docker-slot.sh` | The one Docker slot that LEAN backtests and LEAN or end-to-end test runs share. | The backtest worker and the local test scripts | live |
| `docker-test-cleanup.sh` | Removes every test container and its network; never touches the staging stack. | Anyone, after a local test run | live |
| `e2e-local.sh` | Builds this checkout's end-to-end stack and runs the Playwright tests against it. | A developer, only when the Lead asks | live |
| `lean-smoke-local.sh` | Runs CI's lean-smoke tests on this checkout against a local LEAN image. | A developer, only when the Lead asks | live |
| `ci_changed_areas.py` | Decides which CI jobs a pull request needs from its changed paths. | CI (`changes` job) | live |
| `check_changed_lines.py` | Warns about likely Python mistakes (ruff `F` and `E9`) on the lines a change adds or edits. It never stops a merge or fails CI (#1688). | `merge-to-staging.sh`, on each branch, and CI (`changes` job) | live |
| `check_hook_citations.py` | Checks that each rule a hook cites is a real heading in the file it names. | CI | live |
| `check_pr_authorship.py` | Checks that a pull request the App opened holds only the App's commits. One a person or a cloud session opened passes. | CI (`authorship` job) | live |
| `sdlc-measures.py` | Rework and CI measures for merged goal pull requests. | The Lead, weekly | live |
| `deploy-on-merge.sh` | Rebuilds the services whose source changed on `main` and fast-forwards the work folder. | Nobody: the Lead rebuilds staging by hand | paused; it moves the work folder to `main`, but the work folder stays on `staging` (ADR 0163) |
| `install-operator-agent.sh` | Installs the launchd agent that would run `deploy-on-merge.sh` every two minutes. | Nobody | paused; the agent is not installed |

## The data containers

Three containers share one image, `sigmarail/data-updater:main`, and one volume for logs, input
files and the populate lock:

- `data-updater` is the nightly run. It is built only from `origin/main`, mounts no source, and
  runs its own schedule: weekdays at 20:00 `America/New_York`, the Sharadar load, a
  populate of the recent dates, then a populate of the stale history. A failed load stops both,
  and a failed recent populate stops the history one. History over the limit waits for the
  owner's yes: run it with `data-rebuild.sh start -- --mode prod --history --metrics all`.
- `data-dev` is for development. It has no schedule and mounts the work folder's code
  read-only, so a job there runs exactly what the work folder holds.
- `data-rebuild` is for a long rebuild (a full populate). One container is one populate. Its
  code is a git worktree beside the work folder, on a branch `data-rebuild.sh start` cuts from
  `staging` (or from the branch named), so a branch switch, merge or deploy in the work folder
  does not change a running rebuild.

None starts, stops, migrates or optimizes ClickHouse. All are separate from the LEAN
backtest worker, which needs Docker socket access.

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

## Nightly updater commands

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

`up` builds and starts only the `data-updater` service. `up` and `run` refuse while
`clickhouse-route`, the updater's way to ClickHouse, is not running (unless
`SIGMARAIL_CLICKHOUSE_ADDR` names another address). The updater waits for the next scheduled
weekday time; it does not start an update at once. `run` is the explicit one-off update of
staging, in the image as built from `main`. Both require acknowledgement. `hold <reason>`
keeps the container from being recreated, stopped or run during a job of several steps, and
`release` removes the hold; a hold does not stop the schedule inside a running container. The
updater's input CSVs and logs persist in the `sigmarail_data_updater` Docker volume.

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
rebuilt. `up` starts only this container, and refuses while `clickhouse-route`, its way to
ClickHouse, is not running (unless `SIGMARAIL_CLICKHOUSE_ADDR` names another address). `run`
refuses from a secondary worktree, while `origin/main` holds work the branch lacks, and
while a load or populate runs in this container, the nightly updater or a rebuild container.
The containers share the `sigmarail_data_updater` volume, and so the populate lock and the
logs. The image holds the installed dependencies: after a dependency change on `main`, run
`data-updater.sh build` and `data-dev.sh up` again.

A module that reads standard input is told so with `-`, and `run` passes the input on. The
container sees no other host folder.

## Rebuild container

A full populate runs for hours. It runs in a third container, `data-rebuild`, so that the work
folder is free meanwhile (ADR 0163). A rebuild needs the owner's yes for that run, with the
reason; a retry is a new ask.

```bash
SIGMARAIL_LEAD_DATA_STEP=1 SIGMARAIL_OWNER_APPROVED_REBUILD="<the owner's reason>" \
  ./scripts/data-rebuild.sh start -- --mode prod --metrics
./scripts/data-rebuild.sh status
./scripts/data-rebuild.sh logs
SIGMARAIL_LEAD_DATA_STEP=1 ./scripts/data-rebuild.sh stop
```

- `start` runs `python -m sigmarail.populate` with the arguments after `--`, detached. It cuts
  a new branch, `rebuild/<UTC time>`, from `staging`, or from the branch given with
  `--branch NAME`, into a git worktree at `SIGMARAIL_REBUILD_CHECKOUT` (by default
  `sigmarail-rebuild` beside the repository). The container mounts that checkout's
  `src/sigmarail` and Spec package read-only. Rows are stamped `rebuild-<commit>`.
- `start` refuses without the reason, from a secondary worktree, when the branch lacks work on
  `origin/main`, when the checkout holds uncommitted files, and while another writer is up: a
  rebuild container, any nightly updater container (stop it first), or a data job in the
  development container. It also refuses while `clickhouse-route` is not running, as `up` does
  above. The reason is the first line of the container's log.
- While a rebuild runs, `data-dev.sh run` and `data-updater.sh up` and `run` refuse: one writer
  at a time. Merges, deploys, reads of staging and code work in the work folder go on. Leave
  the rebuild's checkout alone until it finishes.
- `status` prints the branch and commit, the reason, how long it has run and the log's last
  line. `stop` stops only the rebuild container. A finished container is kept for its log
  until the next `start` removes it. Old `rebuild/*` branches are not deleted.

### Broker accounts

`python -m sigmarail.broker_sync` brings the `broker_*` tables, except `broker_trades`, up to date in
two steps:

- `fetch --out DIR` reads the linked accounts from SnapTrade and saves them in one owner-only file,
  `DIR/broker-sync.json`. It needs SnapTrade's key and no ClickHouse, so it runs on the machine that
  holds the key.
- `load --from DIR [--write] [--new-accounts N]` adds a saved fetch to the tables. Without `--write`
  it only prints the counts. The Lead runs it, through `data-dev.sh run`.

`DIR` must be a new folder outside any git checkout. From the work folder:

```bash
PYTHONPATH=src uv run --no-project --with snaptrade-python-sdk==13.5.12 \
  python -m sigmarail.broker_sync fetch --out DIR
SIGMARAIL_LEAD_DATA_STEP=1 ./scripts/data-dev.sh run sigmarail.broker_sync load --from - < DIR/broker-sync.json
```

Both exit with 1 when any request failed; `load` then leaves out that account's rows for that
table and adds the rest. Loading one file twice adds nothing the second time. SnapTrade gives at
most 90 days of orders, so a longer gap between fetches loses orders.

An account whose connection is disabled, or whose holdings SnapTrade last read before the last
completed weekday, has its positions, its balances and the day's own equity value left out. Its
activities, orders and past equity values still load. Its stored account row stays as it is, and a
new account is stored without a balance.

A write is refused when the fetch holds accounts that are not stored yet, unless `--new-accounts`
gives their exact number. An account that was connected again has a new id, and its history would
be stored twice.

While a staging fix is in development the nightly run is suspended: `data-updater.sh stop`.
It is started again with `data-updater.sh up` when the owner and the Lead agree the tables
are stable. `scripts/data-secrets.sh` holds the Keychain reads both scripts use.
