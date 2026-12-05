"""Every service built from this checkout states the revision it was built from (#202)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REVISION = "${SIGMARAIL_BUILD_REVISION:-unknown}"


def test_every_built_service_is_labelled_with_its_build_revision():
    services = yaml.safe_load((ROOT / "deploy" / "compose.primary.yml").read_text())["services"]
    built = [name for name, service in services.items() if "build" in service]
    assert {"backend", "backtest-worker", "data-updater"} <= set(built)
    for name in built:
        labels = services[name].get("labels") or {}
        assert labels.get("org.sigmarail.source.revision") == REVISION, name
        assert labels.get("org.sigmarail.source.branch") == "main", name


def test_the_data_updater_carries_its_build_revision_in_its_environment():
    service = yaml.safe_load((ROOT / "deploy" / "compose.primary.yml").read_text())["services"]["data-updater"]
    assert service["environment"]["SIGMARAIL_BUILD_REVISION"] == REVISION


def test_the_data_updater_script_passes_the_checkout_revision():
    script = (ROOT / "scripts" / "data-updater.sh").read_text()
    export = script.index('export SIGMARAIL_BUILD_REVISION="${SIGMARAIL_BUILD_REVISION:-$(git -C "$REPO_ROOT" rev-parse HEAD')
    up = script.index("\n  up)\n")
    build = script.index("compose build data-updater", up)
    recreate = script.index("compose up -d --no-build data-updater", up)
    assert export < build < recreate, "the revision is exported before up builds, and up recreates the image it built"
