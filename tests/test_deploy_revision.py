"""Every service built from this checkout states the revision it was built from (#202)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REVISION = "${SIGMARAIL_BUILD_REVISION:-unknown}"
#: The branch a build came from; main unless the Lead builds another (#745).
BRANCH = "${SIGMARAIL_BUILD_BRANCH:-main}"


def test_every_built_service_is_labelled_with_its_build_revision():
    services = yaml.safe_load((ROOT / "deploy" / "compose.primary.yml").read_text())["services"]
    built = [name for name, service in services.items() if "build" in service]
    assert {"backend", "backtest-worker", "data-updater"} <= set(built)
    for name in built:
        labels = services[name].get("labels") or {}
        assert labels.get("org.sigmarail.source.revision") == REVISION, name
        assert labels.get("org.sigmarail.source.branch") == BRANCH, name


def test_the_data_updater_carries_its_build_revision_in_its_environment():
    service = yaml.safe_load((ROOT / "deploy" / "compose.primary.yml").read_text())["services"]["data-updater"]
    assert service["environment"]["SIGMARAIL_BUILD_REVISION"] == REVISION


def test_the_data_updater_script_stamps_origin_main_before_it_builds():
    """up and build export origin/main and stamp its commit before building (#708)."""
    script = (ROOT / "scripts" / "data-updater.sh").read_text()
    body = script[script.index("\nexport_main() {"):]
    body = body[: body.index("\n}\n")]
    assert "export SIGMARAIL_BUILD_REVISION=" in body
    up = script.index("\n  up)\n")
    exported = script.index("export_main", up)
    build = script.index("compose_main build data-updater", up)
    recreate = script.index("compose_main up -d --no-build --no-deps data-updater", up)
    assert exported < build < recreate, "up exports main before it builds, and recreates the image it built"
