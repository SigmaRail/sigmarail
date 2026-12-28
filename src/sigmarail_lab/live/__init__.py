"""Paper deployments of version 3 strategies: the ``paper-runner`` service (ADR 0100, #883).

The runner reads start and stop requests from the deployment record, launches and supervises
one LEAN live container per deployment, checks the host clock against a time server's, and writes
each session's capture file after the daily load (ADR 0099). The backend never launches
containers, and nothing in ``studio/`` launches a version 3 deployment.
"""
