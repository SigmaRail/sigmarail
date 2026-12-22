"""ADR 0074: the version 3 examples ship in the package, in the manifest's order (#430)."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples" / "v3"
IN_ORDER = [
    ("spy-buy-and-hold", "SPY buy and hold"),
    ("etf-momentum-rotation", "ETF momentum rotation"),
    ("liquid-rs-leaders", "Liquid relative-strength leaders"),
    ("pullback-in-uptrend", "Pullback in an uptrend"),
    ("trend-template-breakout", "Trend template breakout with a risk ladder"),
]


def test_every_example_file_has_a_manifest_entry_and_every_entry_a_file():
    manifest = json.loads((SOURCE / "manifest.json").read_text(encoding="utf-8"))
    assert [set(entry) for entry in manifest["examples"]] == [{"id", "description"}] * 5
    assert [entry["id"] for entry in manifest["examples"]] == [ir_id for ir_id, _ in IN_ORDER]
    files = {path.stem for path in SOURCE.glob("*.json")} - {"manifest"}
    assert files == {ir_id for ir_id, _ in IN_ORDER}


def test_the_loader_returns_each_example_in_order_with_its_document_unchanged():
    from sigmarail_spec.examples import list_v3_examples

    rows = list_v3_examples()
    assert [(row["id"], row["name"]) for row in rows] == IN_ORDER
    assert [set(row) for row in rows] == [{"id", "name", "description", "document"}] * 5
    assert rows[0]["description"] == "Buys the SPY ETF with 95% of equity and has no rule that sells it."
    for row in rows:
        assert row["document"] == json.loads((SOURCE / f"{row['id']}.json").read_text(encoding="utf-8"))


def test_changing_a_returned_example_does_not_change_the_next_read():
    from sigmarail_spec.examples import list_v3_examples

    list_v3_examples()[0]["document"]["params"]["target"]["value"] = 0.5
    assert list_v3_examples()[0]["document"]["params"]["target"]["value"] == 0.95


@pytest.fixture
def build(tmp_path, monkeypatch):
    """tools/build.py, writing to a copy of the package data."""
    spec = importlib.util.spec_from_file_location("sigmarail_spec_build", ROOT / "tools" / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    output = tmp_path / "data"
    shutil.copytree(ROOT / "src" / "sigmarail_spec" / "data", output)
    monkeypatch.setattr(module, "OUTPUT_ROOT", output)
    return module, output / "examples" / "v3"


def test_the_check_passes_on_the_committed_copy(build):
    module, copies = build
    assert module.main(["--check"]) == 0
    for path in SOURCE.glob("*.json"):
        assert (copies / path.name).read_bytes() == path.read_bytes()


@pytest.mark.parametrize("name", ["manifest.json", "spy-buy-and-hold.json"])
@pytest.mark.parametrize("damage", ["changed", "missing"])
def test_the_check_fails_on_a_changed_or_missing_copy(build, capsys, name, damage):
    module, copies = build
    if damage == "changed":
        (copies / name).write_bytes((copies / name).read_bytes() + b"\n")
    else:
        (copies / name).unlink()
    assert module.main(["--check"]) == 1
    assert capsys.readouterr().out.splitlines()[1:] == [f"  examples/v3/{name}"]


def test_a_leftover_copy_fails_the_check_and_a_build_removes_it(build, capsys):
    module, copies = build
    leftover = copies / "retired-example.json"
    leftover.write_text("{}\n", encoding="utf-8")
    assert module.main(["--check"]) == 1
    assert capsys.readouterr().out.splitlines()[1:] == ["  examples/v3/retired-example.json"]
    assert module.main([]) == 0
    assert not leftover.exists()
    assert module.main(["--check"]) == 0
