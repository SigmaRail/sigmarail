# Production coordinator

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
     starts. It is redeployed through `scripts/data-updater.sh up`, which builds the image first
     and checks again just before it recreates the container, so a job that started during the
     build is not killed.
   - A production job of several steps (a backfill in windows, a load then a populate) holds
     the updater for its whole length, so a deploy can't land between two steps:
     `scripts/data-updater.sh hold "<issue>, <who>"` before the first step and
     `scripts/data-updater.sh release` after the last. While held, the coordinator defers the
     updater, and `up`, `stop` and `run` refuse.
5. Verifies each recreated service: running, no restarts, the new revision, and an HTTP answer
   where it publishes a port (backend 5001, frontend 4300, MCP gateway 8003). A service that
   fails is rolled back to its previous image and verified again.
6. Posts one line on #121 for each deploy, failure or rollback. A deferral is printed to the
   log once, when it starts, not on every run.

It prints nothing when there is nothing to do. Exit codes: 0 done or nothing to do, 1 a
service failed, 2 a usage or checkout problem, 3 something was deferred.

## By hand

```bash
scripts/deploy-on-merge.sh --dry-run            # what it would do now, changing nothing
scripts/deploy-on-merge.sh backend frontend     # check only these services
scripts/deploy-on-merge.sh --force backend      # redeploy even if unchanged (busy checks still apply)
scripts/install-operator-agent.sh status        # is the agent loaded, and its last exit code
tail -f ~/Library/Logs/sigmarail-operator.log
```

A hand run shares the lock with the agent, so the two never overlap. To stop automatic
deploys, run `scripts/install-operator-agent.sh uninstall`.

## What it doesn't do yet

Data jobs (backfills, registrations) and the nightly still run outside the coordinator; they
are the next things to move into it, so that one process decides everything that runs on the
production machine. Known gaps are listed on #361.
