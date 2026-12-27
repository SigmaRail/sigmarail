"""deploy-on-merge stops when the App's gh and git are missing, never using a person's login (#1590)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy-on-merge.sh"


@pytest.mark.parametrize(("installed", "message"), [
    ((), "deploy: the SigmaRail App's gh and git are not in {bin}; refusing to run with a person's login\n"),
    (("gh",), "deploy: the SigmaRail App's gh and git are not in {bin}; refusing to run with a person's login\n"),
    (("gh", "git"), "unknown option: --stop-here\n"),
])
def test_it_runs_only_with_the_apps_helper(tmp_path, installed, message):
    folder = tmp_path / ".config" / "sigmarail-build" / "bin"
    folder.mkdir(parents=True)
    for name in installed:
        (folder / name).write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        (folder / name).chmod(0o755)
    # The unknown option ends the script before it takes the lock or touches a service, whatever
    # the helper check does. SIGMARAIL_DEPLOY_COPY keeps it from copying itself to /tmp.
    result = subprocess.run(["/bin/bash", str(SCRIPT), "--stop-here"], capture_output=True, text=True, timeout=10,
                            env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "SIGMARAIL_DEPLOY_COPY": "none"},
                            check=False)
    assert (result.returncode, result.stdout, result.stderr) == (2, "", message.format(bin=folder))
