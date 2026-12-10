"""Launch one paper deployment's LEAN live container (ADR 0100 rules 2 and 5).

``python -m sigmarail_lab.live.lean_live <lean live deploy arguments>`` runs ``lean live deploy``
with the container named ``sigmarail-live-<first 8 of the deployment id>`` and labelled
``org.sigmarail.purpose=live``, never ``test``, so test cleanup never matches it and the runner
finds it again by name after its own restart. The LEAN CLI chooses its own container name, so
the name and labels are set where it starts the container, as ``trading_lab``'s backtest
wrapper does for ``oom_score_adj``.

:func:`launch_command` and :func:`write_lean_config` build the call. The broker keys go only
into a mode-600 copy of the LEAN config, in a mode-700 temporary folder of the deployment's own
under the runner's ``TMPDIR`` (outside the repository); the LEAN CLI copies that config into a
``lean-cli-*`` folder there, which lives as long as the container. The runner deletes the
folder when the deployment stops. Never ``--verbose``: it prints the merged config.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sigmarail_lab.v3.run_package import LEAN_PARAMETER_PATH, LEAN_PARAMETER_SHA256

PURPOSE_LABEL = "org.sigmarail.purpose"
DEPLOYMENT_LABEL = "org.sigmarail.deployment"
NAME_ENV = "SIGMARAIL_LIVE_CONTAINER_NAME"
DEPLOYMENT_ENV = "SIGMARAIL_LIVE_DEPLOYMENT_ID"
#: The LEAN config keys the Alpaca brokerage reads its paper keys from.
ALPACA_KEY_FIELDS = ("alpaca-api-key", "alpaca-api-secret")


def container_name(deployment_id: str) -> str:
    return f"sigmarail-live-{deployment_id[:8]}"


def deployment_tmp(tmp_root: Path, deployment_id: str) -> Path:
    """The deployment's own temporary folder, mode 700; its contents go when it stops."""
    path = Path(tmp_root) / deployment_id
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def wipe_tmp(tmp_root: Path, deployment_id: str) -> None:
    shutil.rmtree(Path(tmp_root) / deployment_id, ignore_errors=True)


def write_lean_config(base_config: Path, tmp: Path, keys: Any) -> Path:
    """The LEAN CLI's whole config is the one ``--lean-config`` names: the stack's ``lean.json``
    (no secrets) with the paper account's keys, written mode 600 in the deployment's folder."""
    config = json.loads(Path(base_config).read_text(encoding="utf-8"))
    config.update(dict(zip(ALPACA_KEY_FIELDS, (keys.key_id, keys.secret_key))))
    config["alpaca-environment"] = "paper"
    path = tmp / "lean-live.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(config, handle)
    path.chmod(0o600)
    return path


def launch_command(*, python: str, project: Path, output: Path, image: str, lean_config: Path,
                   package_hash: str, package_file: str, deployment_id: str) -> list[str]:
    """argv for this module: paper Alpaca, detached, the run identity as the only parameters."""
    return [
        python, "-m", "sigmarail_lab.live.lean_live", str(project),
        "--brokerage", "Alpaca", "--data-provider-live", "Alpaca", "--alpaca-environment", "paper",
        "--image", image, "--no-update", "--detach",
        "--lean-config", str(lean_config),
        "--output", str(output),
        "--parameter", LEAN_PARAMETER_PATH, package_file,
        "--parameter", LEAN_PARAMETER_SHA256, package_hash,
        "--parameter", "deployment-id", deployment_id,
    ]


def launch_env(environ: Mapping[str, str], *, tmp: Path, deployment_id: str) -> dict[str, str]:
    """The ``lean`` call's environment: its temporary files in the deployment's folder."""
    return {**environ, "TMPDIR": str(tmp), NAME_ENV: container_name(deployment_id), DEPLOYMENT_ENV: deployment_id}


def _named(run_image: Any, name: str, deployment_id: str) -> Any:
    def wrapped(self, image, **kwargs):  # type: ignore[no-untyped-def]
        kwargs["name"] = name
        kwargs["labels"] = {**(kwargs.get("labels") or {}), PURPOSE_LABEL: "live", DEPLOYMENT_LABEL: deployment_id}
        return run_image(self, image, **kwargs)

    return wrapped


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    name, deployment_id = os.environ.get(NAME_ENV, ""), os.environ.get(DEPLOYMENT_ENV, "")
    if not name or not deployment_id:
        raise SystemExit(f"{NAME_ENV} and {DEPLOYMENT_ENV} are required")
    if "--verbose" in argv:
        raise SystemExit("--verbose prints the merged LEAN config, keys included; it is refused")
    from lean.components.docker import docker_manager

    docker_manager.DockerManager.run_image = _named(  # type: ignore[method-assign]
        docker_manager.DockerManager.run_image, name, deployment_id)
    sys.argv = ["lean", "live", "deploy", *argv]
    from lean.main import main as lean_main

    try:
        lean_main()
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else (0 if code is None else 1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
