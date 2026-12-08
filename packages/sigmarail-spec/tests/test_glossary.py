"""The glossary's entries are well formed and point at things that exist (ADR 0083 rule 4)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from sigmarail_spec.authoring_v3 import authoring_fields
from sigmarail_spec.glossary import entries
from sigmarail_spec.rules import ACTION_TYPES

ROOT = Path(__file__).resolve().parents[1]
ADR_DIR = ROOT.parents[1] / "docs" / "adr"
ENTRIES = entries()


def test_shipped_copy_matches_the_source():
    source = json.loads((ROOT / "glossary.json").read_text(encoding="utf-8"))
    assert source["entries"] == ENTRIES, "run tools/build.py"


def test_entries_are_complete_and_ids_unique():
    ids = [e["id"] for e in ENTRIES]
    assert len(ids) == len(set(ids))
    for entry in ENTRIES:
        required = {"id", "term", "definition", "records", "fields", "see_also"}
        assert required <= set(entry) <= required | {"example"}, entry["id"]
        assert entry.get("example", "x").strip(), f"{entry['id']}: empty example"
        assert re.fullmatch(r"[a-z][a-z0-9_]*", entry["id"]), entry["id"]
        assert entry["term"].strip() and entry["definition"].strip(), entry["id"]
        assert entry["records"], f"{entry['id']}: no record"
        assert all(re.fullmatch(r"\d{4}", r) for r in entry["records"]), entry["id"]


def test_fields_name_real_fields_or_actions():
    known = {f"{f.ns}.{f.name}" for f in authoring_fields()}
    actions = {cls.model_fields["type"].default for cls in ACTION_TYPES}
    for entry in ENTRIES:
        unknown = [name for name in entry["fields"] if name not in known and name not in actions]
        assert not unknown, f"{entry['id']}: {unknown}"


def test_see_also_names_entries():
    ids = {e["id"] for e in ENTRIES}
    for entry in ENTRIES:
        assert set(entry["see_also"]) <= ids, f"{entry['id']}: {set(entry['see_also']) - ids}"
        assert entry["id"] not in entry["see_also"], entry["id"]


def test_every_record_is_accepted():
    if not ADR_DIR.is_dir():
        pytest.skip("design records are not in this checkout")
    for record in sorted({r for e in ENTRIES for r in e["records"]}):
        files = list(ADR_DIR.glob(f"{record}-*.md"))
        assert len(files) == 1, f"ADR {record}: {len(files)} files"
        status = next(line for line in files[0].read_text().splitlines() if "**Status:**" in line)
        assert status.split("**Status:**", 1)[1].strip().startswith("Accepted"), f"ADR {record}: {status}"
