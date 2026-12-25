"""ADR 0054 rule 5: the method catalog ships in the package, as its files are written (#683)."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from sigmarail_spec import methods

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "methods"
PACKAGED = ROOT / "src" / "sigmarail_spec" / "data" / "methods"


def test_the_package_data_is_the_catalog_files_byte_for_byte():
    assert sorted(path.name for path in PACKAGED.iterdir()) == sorted(path.name for path in SOURCE.glob("*.json"))
    assert len(list(PACKAGED.iterdir())) == 17
    for path in SOURCE.glob("*.json"):
        assert (PACKAGED / path.name).read_bytes() == path.read_bytes(), path.name


def test_the_loader_reads_the_package_data_not_the_source_folder(tmp_path, monkeypatch):
    # With the source folder pointed at an empty directory, the catalog is still all there.
    monkeypatch.setattr(methods, "CATALOG_DIR", tmp_path)
    methods._served.cache_clear()
    try:
        catalog = methods.load_catalog()
    finally:
        methods._served.cache_clear()
    assert sorted(catalog) == sorted(path.stem for path in SOURCE.glob("*.json"))
    assert catalog["dd_pause"].title == "Drawdown pause"
    assert catalog["dd_pause"].operations == json.loads((SOURCE / "dd_pause.json").read_text())["operations"]


@pytest.fixture
def build(tmp_path, monkeypatch):
    """tools/build.py, writing to a copy of the package data."""
    spec = importlib.util.spec_from_file_location("sigmarail_spec_build", ROOT / "tools" / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    output = tmp_path / "data"
    shutil.copytree(ROOT / "src" / "sigmarail_spec" / "data", output)
    monkeypatch.setattr(module, "OUTPUT_ROOT", output)
    return module, output / "methods"


def _check(module, monkeypatch, capsys) -> tuple[int, list[str]]:
    """The exit code of ``build.py --check`` and the files it names as stale, missing or left over."""
    monkeypatch.setattr("sys.argv", ["build.py", "--check"])
    code = module.main()
    return code, [line.strip() for line in capsys.readouterr().out.splitlines()[1:]]


def test_the_build_check_passes_on_the_committed_package_data(build, monkeypatch, capsys):
    assert _check(build[0], monkeypatch, capsys) == (0, [])


def test_the_build_check_fails_when_a_packaged_method_differs_from_its_file(build, monkeypatch, capsys):
    module, packaged = build
    edited = json.loads((packaged / "dd_pause.json").read_text())
    edited["title"] = "Another title"
    (packaged / "dd_pause.json").write_text(json.dumps(edited))
    assert _check(module, monkeypatch, capsys) == (1, ["methods/dd_pause.json"])


def test_the_build_check_fails_on_a_missing_or_a_leftover_packaged_method(build, monkeypatch, capsys):
    module, packaged = build
    (packaged / "time_stop.json").unlink()
    assert _check(module, monkeypatch, capsys) == (1, ["methods/time_stop.json"])
    shutil.copy(SOURCE / "time_stop.json", packaged / "time_stop.json")
    shutil.copy(SOURCE / "time_stop.json", packaged / "removed_method.json")
    assert _check(module, monkeypatch, capsys) == (1, ["methods/removed_method.json"])


def test_the_build_removes_a_packaged_method_that_left_the_catalog(build, monkeypatch):
    module, packaged = build
    shutil.copy(SOURCE / "time_stop.json", packaged / "removed_method.json")
    monkeypatch.setattr("sys.argv", ["build.py"])
    assert module.main() == 0
    assert not (packaged / "removed_method.json").exists()
    assert (packaged / "time_stop.json").read_bytes() == (SOURCE / "time_stop.json").read_bytes()
