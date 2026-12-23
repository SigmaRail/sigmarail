# Studio's development container (the `frontend-dev` service in compose.primary.yml): Vite on 4300
# and Storybook on 5002, serving the work folder's files as they are now.
#
# The image holds only the installed Linux dependencies. The source is mounted at run time, and
# the image's node_modules cover the Mac's, whose native binaries don't run on Linux. Rebuild
# after a change to a package.json, pnpm-lock.yaml or patches/.
FROM node:22-slim

RUN apt-get update \
  && apt-get install -y --no-install-recommends git ca-certificates \
  && rm -rf /var/lib/apt/lists/* \
  && npm install -g pnpm@10.26.2 \
  && git config --system --add safe.directory /work \
  && mkdir /work && chown node:node /work

USER node
WORKDIR /work

# frontend-dev.Dockerfile.dockerignore lets in only the manifests, the lockfile and the patches.
COPY --chown=node:node . .
RUN pnpm install --frozen-lockfile --ignore-scripts \
      --filter . --filter 'webapp...' --filter './packages/webapp-libs/*' \
  && rm -rf "$(pnpm store path)"

WORKDIR /work/packages/webapp
EXPOSE 4300 5002
# Either server ending ends the container, so a dead one is restarted instead of going unnoticed.
CMD ["bash", "-c", "node_modules/.bin/storybook dev --port 5002 --host 0.0.0.0 --ci --disable-telemetry & ../../node_modules/.bin/vite --host 0.0.0.0 --port 4300 --strictPort --open false & wait -n; exit 1"]
