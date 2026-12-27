# 0100. Paper deployments run in their own Compose service, which launches and supervises one LEAN live container per deployment

- **Status:** Accepted (2026-12-09), by the Lead (ADR 0065 rule 8)
- **Date:** 2026-12-09
- **Refined by:** [0149](0149-paper-without-sign-off.md) (2026-12-27, #1543, the owner): rule 6: a paper start needs the gate without its Risk check.
- **Refined by:** [0150](0150-always-on-paper-container.md) (2026-12-27, #1543, the owner): rules 2, 4 and 5: the maximum becomes a measured number, and paper uses an Alpaca key for prices only.
- **Amended:** 2026-12-10 (#883), accepted by the Lead 2026-12-10 (ADR 0065 rule 8); its CLI route is superseded by the later 2026-12-10 amendment below. **Rule 5, how keys reach LEAN.**
  - *(Superseded 2026-12-10, below.)* The LEAN CLI takes Alpaca keys as command-line flags (`--alpaca-api-key`, `--alpaca-api-secret`) or from its config file (`--lean-config`). It has no environment-variable route.
  - Flags show in the host's process list, so the runner never passes keys as flags. For each start, it writes a config file and passes it with `--lean-config`. **That file is the stack's `lean.json` plus the keys and `alpaca-environment: paper`**, because `--lean-config` replaces the whole `lean.json` and the CLI reads every other setting from it. The stack's `lean.json` holds no secrets. The file is mode 600, in the deployment's own folder (mode 700) under the runner's `TMPDIR`, and is deleted with that folder when the container stops (2ec8e37d, refining this rule on 2026-12-10).
  - *(Superseded 2026-12-10, below.)* **The CLI's copy.** The CLI writes the merged config, keys included, to `config.json` in a `lean-cli-*` temp directory and bind-mounts it into the container. With `--detach` that file stays for the container's life. The runner talks to the host's Docker, so the file has to be on a host path; a tmpfs inside the runner won't do. The backtest worker solves the same problem with a `TMPDIR` on a host directory mounted at the same path.
  - **The key directory.** The runner's `TMPDIR` and its input config files live in one host directory outside the repository, beside the key file, mode 700, mounted into the runner at the same path and into no other service. The runner deletes a deployment's `lean-cli-*` directory when its container stops, and removes any stale ones at its own start.
  - *(Superseded 2026-12-10, below.)* The runner never passes `--verbose`, which logs the config. Its `--output` and the staged project are never in the key directory.
  - The keys exist only in the key directory and in the LEAN container, which carries the `live` label.
  - *(Superseded 2026-12-10, below.)* Before the first start, the build checks that the CLI's output, the staged project, the runner's logs and the copied `output/code` hold no key.
- **Amended:** 2026-12-10 (#883, the no-broker staging check on #896), accepted by the Lead 2026-12-10 (ADR 0065 rule 8). **Rules 2 and 5: the runner starts the engine itself.** It supersedes the 2026-12-10 amendment's route through the LEAN CLI. The staging check found that `lean live deploy` with Alpaca needs three things from QuantConnect: an OAuth authorization, an organization id, and a licensed module download (product 347). Our image also has no Alpaca brokerage library.
  - **Launch.**
    - The runner creates each deployment's engine container itself, through the Docker SDK, and starts the engine's own launcher (`QuantConnect.Lean.Launcher.dll`, the image's entrypoint) with `--config` pointing at its config file.
    - **The image.** It is one pinned LEAN fork image for backtests and live: the fork's image gains the Alpaca brokerage, and the single pin in `ci.yml` and `compose.primary.yml` moves with it, so backtests run the same engine. Live gets no separate pin.
    - **The config.** It is the stack's `lean.json` engine settings (data folder, the ClickHouse providers) plus:
      - the live environment block: Alpaca as the brokerage, the transaction handler and the data queue handler;
      - the Alpaca key, secret and paper setting under the names the brokerage reads;
      - the algorithm's location and language;
      - the run's `parameters` (`deployment-id`, the package and its sha256), which the engine reads from its own config. The CLI read them from the project's `config.json`.
      - The exact key names are the brokerage's, and are listed in the fork's pull request. The build checks each one against the brokerage's source, not the CLI's option names.
    - There is no LEAN CLI, no QuantConnect account, no OAuth and no module download for live. Backtests are unchanged.
  - **Name, labels and mounts.**
    - The name is `sigmarail-live-<first 8 of deployment id>`, with the labels `org.sigmarail.purpose=live` and `org.sigmarail.deployment=<deployment id>`.
    - The mounts are the paths the CLI gives a backtest: the project at `/LeanCLI` with `PYTHONPATH=/LeanCLI`, the output folder at `/Results`, the data folder at `/Lean/Data`, and the config file, read-only.
    - The project is writable, as in a backtest, because Python writes `__pycache__` there. The producer writes `capture/` inside it from the host, and files written after the start appear in the container; the check showed this.
    - It is on the stack's network, so it can reach ClickHouse, as backtests do. It has the backtests' memory limit.
    - The container has no restart policy of its own and no `auto_remove`: the runner supervises it (rule 2). After it stops, the runner reads its exit and log, then removes it, which frees the name for a restart. A stop gives the engine 60 seconds before it is killed.
    - The engine's log is the container's log plus `/Results`. The runner keeps it in the deployment's output folder.
  - **Keys.**
    - They go only into the engine's config file. That file is mode 600, in the deployment's mode-700 folder under the runner's root, outside the repository.
    - The root is a host directory mounted into the runner at the same path, because the runner talks to the host's Docker and the bind source is a host path. It is mounted read-only into that deployment's container alone.
    - The runner writes the file from the secret at every start, including rule 2's restarts, and deletes it when the container stops. At its own start, it removes a file only when its deployment has no running container. With no CLI, there is no other copy.
    - The engine's log and the runner's log never print the config. Before the first start, the build checks that the logs, the output folder and the project hold no key.
  - **The brokerage makes no QuantConnect call.**
    - The Alpaca brokerage in our image must not contact QuantConnect: no subscription check, no license read, no call to `api.quantconnect.com`.
    - A test proves it: the brokerage starts against a stubbed Alpaca, with its API address set by config to the stub and QuantConnect's hosts unreachable, and no request to them is made.
    - **The brokerage route** (owner's decision 2026-12-10, [#883](https://github.com/SigmaRail/sigmarail/issues/883#issuecomment-7608037515); it replaces this bullet's earlier rule, "We don't change or remove that check", and its either/or).
      - The fork carries upstream's Alpaca brokerage (`QuantConnect/Lean.Brokerages.Alpaca`, Apache 2.0), modified to remove its license check for product 347 (`ValidateSubscription`, `modules/license/read`), under the license's right to modify.
      - **Where it lives** (owner's addition 2026-12-10, through the Lead). The modified brokerage is its own clone of upstream's repository under the SigmaRail organization. It isn't vendored into `SigmaRail/Lean`. The fork's image build adds it at a pinned commit.
      - Apache 2.0's conditions apply (section 4): the fork keeps a copy of the license (4(a)); each modified file carries a prominent notice that we changed it (4(b)); upstream's copyright, patent, trademark and attribution notices are kept (4(c)); and if upstream has a `NOTICE` file, its notices are carried into the fork's own (4(d)).
      - The two bullets above still bind: no call to QuantConnect, proved by the test.
      - The live-broker requirements of [#900](https://github.com/SigmaRail/sigmarail/issues/900) still apply to this brokerage.
- **Context doc:** [contracts.md](../architecture/contracts.md), "GraphQL operations and SigmaRail MCP tools"; `deploy/compose.primary.yml`, `packages/backend/apps/sigmarail_bridge/promotion_gate.py` (`register_deployment_response`, which today writes ClickHouse `live_deployments` through `screens.live_promotion`), `models.py` (`WorkspaceDeploymentReference`, `WorkspaceBrokerAccountReference`), `studio/screens/live_runtime.py` (today's launcher, legacy only). The M3 hosting record that [0029](0029-application-boundaries.md) leaves to "its own record". Builds on [0012](0012-strategy-state.md), [0065](0065-two-issue-threads-and-owner-approvals.md) (who promotes), [0085](0085-standing-team-and-live-review.md) (this Mac is staging) and [0099](0099-live-session-inputs.md). Issues #883 and #872.
- **Need:** #33 M3, paper trading of the all-slots MVP (#267). Today's live launcher runs inside Studio's retiring `studio/` code, starts only the legacy algorithm and reads broker keys from the Mac's keychain, which the Compose stack can't reach (#883).
- **Cost:** one Compose service built from the backtest worker's image; no new stored data beyond the deployment rows that already exist. At most 2 deployments at once on this Mac, as today. Amended 2026-12-10: the Alpaca brokerage added to the LEAN fork image, with its no-QuantConnect-call test.

## Decision

1. **A `paper-runner` service launches and supervises deployments.**
   - It is a service in Compose project `sigmarail`, built from the backtest worker's image, with Docker access.
   - The backend never launches containers.
   - `WorkspaceDeploymentReference` in PostgreSQL is the canonical deployment record. It gains a requested action (`start`, `stop` or `stop_and_liquidate`), the runner's status, the container name and a heartbeat time. ClickHouse `live_deployments` is no longer written for version 3.
   - A GraphQL mutation records the request, and the runner acts on it. The MCP has an operation file for it, so Studio and the MCP call the same operations (0029, principle 8).
   - Nothing in `studio/` launches a version 3 deployment (#872).
2. **One LEAN live container per deployment.**
   - It is named `sigmarail-live-<first 8 of deployment id>` and labelled `org.sigmarail.purpose=live`, never `test`.
   - It doesn't take the shared LEAN slot: it runs for weeks, and the slot is for jobs that end. Test cleanup never matches it, because it carries no test label. The local test scripts never stop it.
   - Containers outlive the runner. Rebuilding or restarting `paper-runner` leaves them running, and the runner finds them again by name when it starts.
   - The runner restarts a container that stops unexpectedly. After a host restart it starts every deployment whose status is running. The deployment's state then restores as 0012 says, with the broker authoritative.
   - A stop request stops the container and leaves positions and orders at the broker as they are, unless the request says to liquidate.
   - At most 2 deployments run at once on this Mac.
3. **The runner also runs each deployment's capture job** (0099 rule 1) after the daily load. The data updater stays a loader and never writes into deployments.
4. **Clock.**
   - LEAN live schedules on the host's wall clock, which the operating system keeps in sync.
   - At start, and daily before the first decision, the runner compares the host clock with the broker's clock (Alpaca's `/v2/clock`). It refuses to start, or raises an alert, if they differ by more than 2 seconds.
5. **Broker credentials.**
   - The keys for a paper broker account are a file in a host directory outside the repository, which a person creates. It is mounted as a Compose secret (`file:`), unlike the data updater's secret, which comes from an environment variable. Agents never handle keys.
   - The secret is mounted only into the runner, which passes it to that deployment's container when it starts.
   - Keys never go into the run package, the database, logs, the session record or the repository. The backend keeps only the account's non-secret reference (`WorkspaceBrokerAccountReference`).
   - This record covers paper accounts only. Real money needs its own record.
6. **Who may start one is unchanged.**
   - A start request needs the version 3 promotion gate to pass for its approval run (`check_v3_promotion_gate`).
   - Who promotes to paper is 0065 rule 8's. This record adds no approval. #883's own Done when ("No live broker account is used before the owner approves promoting a strategy to paper") binds that issue's staging check.
7. **Staging first.** This Mac is staging (0085), and the service runs here first. A production host later runs the same service with its own secret files.

## Why

A paper deployment is a long-running job beside the stack. It needs Docker access, a restart policy and broker keys, none of which belong in the web backend. The backtest worker's image already stages and launches LEAN projects. A separate service keeps long-running deployments away from the backtest queue and its Docker slot, and keeps the keys out of every other container. Compose secrets are how the stack already holds the data updater's broker key.

Rejected:
- **The backtest worker launches deployments:** its queue and slot are for jobs that end; a deployment would hold the slot for weeks, or bypass it inside the same process.
- **The backend launches containers:** it would need Docker access, and a web request would own a process that lives for weeks.
- **The keychain, as today:** the containers can't reach it.

## Consequences

- **Platform:**
  - the `paper-runner` service in `deploy/compose.primary.yml`, with its secret;
  - the start and stop mutation;
  - the runner's supervise, restart, clock and capture jobs;
  - Monitor reads the status the runner writes.
- **#872:** moves the backtest runner out of `studio/`. The paper-runner is built outside `studio/` from the start.
- **[`working-rules.md`](../architecture/working-rules.md), "Test containers"** (moved from `AGENTS.md`, #1061): the live stack is Compose project `sigmarail` plus the runner's `sigmarail-live-*` containers, labelled `org.sigmarail.purpose=live`. Test cleanup and the local test scripts never stop them.
- **contracts.md:** the "GraphQL operations and SigmaRail MCP tools" row adds 0100.
- **Retired for version 3:** `studio/screens/live_runtime.py` and `live_promotion.py`. The legacy path stays until its strategies are ported.
