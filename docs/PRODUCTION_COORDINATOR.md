# Production coordinator

> **Paused (2026-12-08, [ADR 0085](adr/0085-standing-team-and-live-review.md)).** This Mac is staging, not production. The launchd agent `org.sigmarail.operator` is unloaded, nothing deploys automatically, and the Lead rebuilds the staging services from the work folder. The rest of this page describes the paused coordinator, kept for the future production host.

The production machine deploys what merges to `main` by itself. No person, chat session or
GitHub workflow is involved: a launchd agent checks every two minutes and decides.

| Piece | Path |
| --- | --- |
| The coordinator | `scripts/deploy-on-merge.sh` |
| The launchd agent | `deploy/launchd/org.sigmarail.operator.plist` (label `org.sigmarail.operator`) |
| Install, reload, remove | `scripts/install-operator-agent.sh [install\|uninstall\|status]` |
| Log | `~/Library/Logs/sigmarail-operator.log` |
| Record of each deploy | one comment on the Operator issue, #121 |

## How it is called

launchd runs `scripts/deploy-on-merge.sh` from the primary checkout
(`~/FinanceProjects/sigmarail`) every 120 seconds, as the logged-in user, so it has Docker and
the Keychain. The script first copies itself to `/tmp` and runs the copy, because it
fast-forwards the checkout it lives in. A change to the script merged to `main` therefore takes
effect on the next run; a change to the plist takes effect after
`scripts/install-operator-agent.sh install` is run again.

## What one run does

1. Takes the lock `/tmp/sigmarail-deploy.lock`; if another run holds it, it leaves the work
   to that run.
2. Fetches `origin/main` and fast-forwards the primary checkout (only ever a fast-forward).
3. For each live service in Compose project `sigmarail`, compares the revision it runs
   (label `org.sigmarail.source.revision`) with `origin/main` over the paths its image is
   built from (`service_paths` in the script, taken from each Dockerfile's `COPY` sources).
   Unchanged services are left alone.
4. Defers a busy service to a later run instead of forcing it:
   - `backtest-worker`: the new image is built while the old container serves; the run then
     takes the Docker slot (#197) so no LEAN container can start, and checks Postgres for
     claimed runs. It recreates the worker only when none is claimed.
   - `data-updater`: deferred while it runs anything besides its scheduler (a load, populate
     or refresh), and from 19:45 to 20:15 America/New_York on weekdays, when the nightly
     starts. It is redeployed through `scripts/data-updater.sh up`, which builds the image from a clean
     export of `origin/main` (never the work folder, #708) first
     and checks again just before it recreates the container, so a job that started during the
     build is not killed.
   - A production job of several steps (a backfill in windows, a load then a populate) holds
     the updater for its whole length, so a deploy can't land between two steps:
     `scripts/data-updater.sh hold "<issue>, <who>"` before the first step and
     `scripts/data-updater.sh release` after the last. While held, the coordinator defers the
     updater, and `up`, `stop` and `run` refuse.
5. Verifies each recreated service: running, no restarts, the new revision, and an HTTP answer
   where it publishes a port (backend 5001, MCP gateway 8003). A service that
   fails is rolled back to its previous image and verified again.
6. Posts one line on #121 for each deploy, failure or rollback. A deferral is printed to the
   log once, when it starts, not on every run.
7. Prunes the Docker build cache, after every build and recreate above has finished and while
   it still holds the lock (see below).

It prints nothing when there is nothing to do.

## Build-cache cleanup

The deploy agent owns Docker build-cache cleanup (#657). No one prunes the build cache or
images by hand while a deploy runs: a hand prune on 2026-12-08 ran during a frontend deploy
and left `sigmarail-frontend-1` Dead until the prune finished. If the disk needs space sooner
than the agent gives it, run the prune only when `/tmp/sigmarail-deploy.lock` is absent.

At the end of a run, at most once every 6 hours, the script:

- skips, and tries again on the next run, while the Docker slot is held, a container labelled
  `org.sigmarail.purpose=test` runs, or a `lean_cli_*` container runs. It holds the Docker
  slot itself while pruning, so no backtest or slot-taking test run starts during it;
- runs `docker builder prune -f --max-used-space <cap>`, where the cap is
  `SIGMARAIL_BUILD_CACHE_CAP` (default `60GB`), then `docker image prune -f`, which removes
  dangling images only. It never prunes all images, containers or volumes;
- writes one line with the space reclaimed to the log. Only a failed prune is posted on #121.

The time of the last prune is in `/tmp/sigmarail-deploy.pruned`, next to the lock; delete it
to make the next run prune. `--dry-run` says whether it would prune or why it would skip, and
runs nothing. Exit codes: 0 done or nothing to do, 1 a
service failed, 2 a usage or checkout problem, 3 something was deferred.

## By hand

```bash
scripts/deploy-on-merge.sh --dry-run            # what it would do now, changing nothing
scripts/deploy-on-merge.sh backend mcp-server   # check only these services
scripts/deploy-on-merge.sh --force backend      # redeploy even if unchanged (busy checks still apply)
scripts/install-operator-agent.sh status        # is the agent loaded, and its last exit code
tail -f ~/Library/Logs/sigmarail-operator.log
```

A hand run shares the lock with the agent, so the two never overlap. To stop automatic
deploys, run `scripts/install-operator-agent.sh uninstall`.

## After a ClickHouse migration

Run the part-file check after every ClickHouse schema migration, table rebuild or `EXCHANGE
TABLES`, and after moving or restoring data directories, before releasing the data-updater
hold:

```bash
scripts/check-part-files.sh                      # production: ssh to the ClickHouse host
scripts/check-part-files.sh --database sigmarail # one database only
```

It checks that every file each active part's `checksums.txt` names is in the part's directory.
On 2026-12-08 135,968 entries named hashed file names that weren't on disk, and queries failed
with Code 107/228 (#618). It prints one line per table and each missing entry. It exits 0
when every part was read and no entry is missing, 1 when some are missing, and 2 when a part
still active couldn't be read (no `checksums.txt`, an unreadable or unknown format), nothing was
read, or the scan failed. Anything but 0 holds the migration until the tables it names are
repaired. A part dropped or merged away during the scan is counted, not failed.

The check is read-only and runs in one pass: one SELECT on `system.parts`, then a directory
listing and a read of `checksums.txt` per part inside the `sigmarail-db-clickhouse-1`
container, through ssh to `SIGMARAIL_CLICKHOUSE_ADDR` (default `10.77.0.2`). It checks every
non-system database by default. On 2026-12-08 it read 26,538 parts in 186 tables in about
five minutes. Use `--local` when the container runs on this machine, and `--help` for the
rest.

## What it doesn't do yet

Data jobs (backfills, registrations) and the nightly still run outside the coordinator; they
are the next things to move into it, so that one process decides everything that runs on the
production machine. Known gaps are listed on #361.
