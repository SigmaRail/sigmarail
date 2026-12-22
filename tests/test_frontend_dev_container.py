"""The frontend-dev container covers every installed package's node_modules (deploy/compose.primary.yml).

The work folder is mounted over the image, so a package missing from the list would run on the Mac's
native binaries, or on nothing.
"""

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _workspace_packages() -> dict[str, tuple[str, dict]]:
    packages = {}
    for manifest in (ROOT / "packages").rglob("package.json"):
        if "node_modules" in manifest.parts:
            continue
        data = json.loads(manifest.read_text())
        if "name" in data:
            packages[data["name"]] = (str(manifest.parent.relative_to(ROOT)), data)
    return packages


def _installed_folders() -> set[str]:
    """The Dockerfile's filters: the root, webapp with its workspace dependencies, every webapp library."""
    packages = _workspace_packages()
    folders = {"."}
    folders |= {folder for folder, _ in packages.values() if Path(folder).parent == Path("packages/webapp-libs")}
    pending, seen = ["webapp"], set()
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        folder, data = packages[name]
        folders.add(folder)
        for kind in ("dependencies", "devDependencies", "optionalDependencies"):
            pending += [dep for dep in data.get(kind, {}) if dep in packages]
    return folders


def test_every_installed_package_has_its_own_node_modules_volume():
    compose = yaml.safe_load((ROOT / "deploy/compose.primary.yml").read_text())
    volumes = compose["services"]["frontend-dev"]["volumes"]
    covered = {
        str(Path(volume).parent.relative_to("/work")) for volume in volumes if volume.endswith("/node_modules")
    }
    assert covered == _installed_folders()


def test_the_dockerfile_installs_what_this_test_assumes():
    dockerfile = (ROOT / "deploy/frontend-dev.Dockerfile").read_text()
    assert "--filter . --filter 'webapp...' --filter './packages/webapp-libs/*'" in dockerfile
