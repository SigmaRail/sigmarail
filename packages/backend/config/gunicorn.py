"""gunicorn WSGI server configuration."""

import logging
import os
from multiprocessing import cpu_count

import environ

env = environ.Env(
    # set casting, default value
    DJANGO_DEBUG=(bool, False)
)

DEBUG = env("DJANGO_DEBUG")


def max_workers():
    """
    Calculate the number of workers.

    Priority:
    1. WEB_CONCURRENCY env var (explicit override)
    2. Debug mode: 2 workers
    3. Production: min(cpu_count() * 2 + 1, 4) - capped at 4 for memory efficiency
    """
    # Allow explicit override via environment variable
    web_concurrency = os.environ.get("WEB_CONCURRENCY")
    if web_concurrency:
        return int(web_concurrency)

    if DEBUG:
        return 2

    # Cap workers at 4 for memory-constrained environments (Render starter plans)
    # Each uvicorn worker can use 100-200MB+ of RAM
    return min(cpu_count() * 2 + 1, 4)


# Use PORT env var for Render/cloud deployments, default to 80 for local Docker
port = os.environ.get("PORT", "80")
bind = f"0.0.0.0:{port}"
max_requests = 1000
max_requests_jitter = 50  # Prevent all workers from restarting at once
accesslog = "-"
errorlog = "-"
workers = max_workers()
worker_class = "uvicorn.workers.UvicornWorker"
timeout = 120  # Increase timeout for slow requests
# #882: load Django once in the master and fork workers from it. Each worker used to import
# the whole app itself (80 s each on a loaded host, past the timeout once), and again on every
# max_requests recycle; see when_ready for the routes and schema loaded before the fork.
preload_app = env.bool("GUNICORN_PRELOAD", default=True)


class HealthCheckFilter(logging.Filter):
    def filter(self, record):
        return not record.args["a"].startswith("ELB-HealthChecker")


def on_starting(server):
    server.log.access_log.addFilter(HealthCheckFilter())


def when_ready(server):
    """Load what a first request would load lazily, once, before the workers fork (#882).

    The URL routes import every view, and the GraphQL schema builds every type; without this,
    each worker's first requests took 14-18 s. Database connections opened while loading are
    closed so no worker inherits a socket.
    """
    if not preload_app:
        return
    import time

    started = time.monotonic()
    from django.db import connections
    from django.urls import get_resolver

    get_resolver()._populate()
    from config.schema import schema  # noqa: F401

    connections.close_all()
    server.log.info("Loaded routes and GraphQL schema before forking in %.1fs", time.monotonic() - started)


def post_worker_init(worker):
    """Dump every thread's stack when the arbiter aborts this worker for its timeout (#484).

    ``UvicornWorker.init_signals`` resets SIGABRT to its default, so gunicorn's ``worker_abort``
    below never runs for it and a WORKER TIMEOUT logged nothing. ``faulthandler`` writes the
    stacks from C, even while a thread holds the GIL or the event loop is blocked, then lets the
    default action end the worker as before (``chain``).
    """
    import faulthandler
    import signal
    import sys

    faulthandler.register(signal.SIGABRT, file=sys.stderr, all_threads=True, chain=True)


def worker_abort(worker):
    """Log every thread's stack when the arbiter aborts a worker that missed its timeout (#882).

    A WORKER TIMEOUT otherwise says nothing about the request that held the worker. Sync workers
    only: see ``post_worker_init`` for the uvicorn workers this server runs.
    """
    import sys
    import traceback

    stacks = []
    for thread_id, frame in sys._current_frames().items():
        stacks.append(f"--- thread {thread_id}\n" + "".join(traceback.format_stack(frame)))
    worker.log.critical("Worker %s aborted; thread stacks:\n%s", worker.pid, "\n".join(stacks))
