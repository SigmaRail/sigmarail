# Primary Docker runtime

`deploy/compose.primary.yml` is the laptop runtime definition for the primary
SigmaRail checkout on `main`. It keeps the Django API, Apollo MCP, Postgres and
Redis as separate containers. Studio is the `frontend-dev` container: a Vite dev
server that serves the mounted work folder on port 4300 (see Ports below). ClickHouse runs on a
separate laptop, which services reach through the `clickhouse-route` container: over the cable, or
over the tailnet when the cable is out. `SIGMARAIL_CLICKHOUSE_ADDR` names another address instead.

This is the current development-machine setup, not a portable public installer.
It assumes machine-local environment files, existing Postgres and Redis Docker
volumes, the ClickHouse laptop, and a host checkout path. LEAN projects, temporary
files, and results live under the SigmaRail checkout at `.sigmarail/lean/`.

## Data ownership

- Postgres uses the existing external Docker volume
  `sigmarail-web-backend-db-data`.
- Redis uses the existing external Docker volume
  `sigmarail-studio-apptension_redis_cache`.
- Do not remove either external volume when updating or rebuilding services.
- ClickHouse data remains on the ClickHouse laptop; Docker services here
  connect to it but do not own its storage.

The private backend environment is stored outside the repository at
`../.sigmarail/backend.env` (relative to this repository). It is machine-local
and must not be committed. Storage is configured for local filesystem use and
email uses Django's console backend. Stripe and S3 are not enabled in this
runtime. AWS metadata credential discovery is disabled, and the old LocalStack,
Stripe mock, and Mailcatcher containers are not part of the active stack.

Before starting the full application, confirm that the backend and gateway env
files exist, the
external Postgres and Redis volumes already exist, and ClickHouse is running on
its laptop. Set `SIGMARAIL_HOST_REPO_ROOT` when the SigmaRail checkout is not at
`/Users/mdiggory/FinanceProjects/sigmarail`. Do not commit the env files or credentials.

## Build and update

From the SigmaRail repository root, use the current `main` revision when
building the backend identity into the image:

```sh
SIGMARAIL_BUILD_REVISION="$(git rev-parse HEAD)" \
  docker compose -f deploy/compose.primary.yml build backend backtest-worker mcp-server mcp-gateway
```

Then update only the app services:

```sh
SIGMARAIL_BUILD_REVISION="$(git rev-parse HEAD)" \
  docker compose -f deploy/compose.primary.yml up -d clickhouse-route backend backtest-worker mcp-server mcp-gateway
```

`clickhouse-route` has to be running before anything that uses ClickHouse. A start
with `--no-deps` does not start it. Take care with it:

- Recreating or restarting it cuts every open query, including a running populate. Do
  either only when no populate, backtest or paper run is using ClickHouse.
- `up -d <service>` without `--no-deps`, as in the commands here, also recreates the route
  if its definition in the Compose file changed, or if the command runs from another
  folder. To leave it alone, use `up -d --no-deps <service>` from the work folder.
- Its configuration is mounted from the work folder, so `deploy/clickhouse-route.cfg` must
  exist on the branch that folder holds whenever the route starts or restarts.
- Right after a start, one failed check marks a link down, not six. Check that the cable
  and ClickHouse answer before starting it.

The Compose project is named `sigmarail`. Its Postgres and Redis services mount
the existing data volumes. Do not run a second Postgres container against the
same data directory at the same time.

The optional `data-updater` profile is intentionally excluded from these
commands. Its `up` and one-off production run procedures are documented in
[`scripts/README.md`](../scripts/README.md).

## Development mode

The same `sigmarail` Compose project can run with automatic source rebuilds or
without them. Start the primary services normally for image-based mode:

```sh
SIGMARAIL_BUILD_REVISION="$(git rev-parse HEAD)" \
  docker compose -f deploy/compose.primary.yml up -d clickhouse-route backend backtest-worker mcp-server mcp-gateway
```

To enable development mode for the running primary stack, start Compose Watch
from the repository root:

```sh
docker compose -f deploy/compose.primary.yml watch --no-up
```

Watch rebuilds only the service affected by changes to its runtime source. It
uses the same Compose project, service names, ports, Postgres volume, and Redis
volume. Stop the watch process with Ctrl+C to turn automatic rebuilds off; the
services continue running. Running `up` without `watch` leaves the stack in
image-based mode.

Changes to backtest-worker source rebuild and gracefully replace that worker.
Do not edit worker or LEAN source while a backtest is running, because stopping
the worker can cancel its active LEAN job. Dependency and Dockerfile changes
also trigger rebuilds.

Check service status or stop the stack without deleting its data volumes with:

```sh
docker compose -f deploy/compose.primary.yml ps
docker compose -f deploy/compose.primary.yml down
```

## Ports

- **Studio, the primary build: `127.0.0.1:4300`**, served on the tailnet at
  `https://turnip.tail850cb1.ts.net:8445`. The `frontend-dev` container runs the Vite dev server on the shared
  work folder (`~/FinanceProjects/sigmarail`), mounted read-only, on whatever branch the current
  goal has checked out, against the backend container (#690, ADR 0085). A saved file shows at
  once. It is always running, and starts again with Docker: the owner and every role review
  there, on any device, regardless of branch. Nothing else may use this port. If 8445 answers
  with a connection error, start it from the work folder:

  ```bash
  SIGMARAIL_BUILD_BRANCH=$(git branch --show-current) SIGMARAIL_BUILD_REVISION=$(git rev-parse HEAD) docker compose -p sigmarail -f deploy/compose.primary.yml up -d --no-deps frontend-dev
  ```

  After a change to the frontend's dependencies, add `--build -V`, which installs them again.
- **Stories (Storybook): `127.0.0.1:5002`**, from the same container, on this Mac only.
- Backend: container port 80, published at `127.0.0.1:5001` for local API
  access; Studio's API calls go through the Vite dev server's `/api` proxy.
- Postgres and Redis remain loopback-only on ports 5432 and 6379.
- Apollo MCP listens on container port 4000 and is reachable only inside the
  Compose network. The Tailscale gateway targets the authenticated backend MCP
  adapter on loopback port 5001.

The UI publishes `/runtime/identity` with its built commit, branch, source tree,
container and host ports, and Tailscale route. The runtime panel compares this
served UI identity with the authenticated API identity at
`/api/runtime/identity`; it does not infer the running UI revision from a
separate compile-time value. The API route requires normal application
authentication.
