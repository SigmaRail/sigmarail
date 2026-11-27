#!/bin/bash
set -e

echo "Starting app server..."
# The Docker image runs `uv sync --frozen` during its build. Do not resolve or
# install dependencies again at container startup: production/dev containers
# must start from the exact environment baked into their image, even without
# outbound package-index access.
uv run --no-sync gunicorn -c python:config.gunicorn config.asgi:application
