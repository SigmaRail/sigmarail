"""The Spec's example strategies (packages/sigmarail-spec/examples/v3), shared by the backend tests.

The Spec is installed into the backend's environment as a package, which leaves its examples
behind, so they are read from the repository checkout. A test skips only where neither copy
exists, such as inside the backend image.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

_CANDIDATES = (
    Path(__file__).resolve().parents[4] / "sigmarail-spec" / "examples" / "v3",
)


def examples_dir() -> Path:
    import sigmarail_spec

    installed = Path(sigmarail_spec.__file__).resolve().parents[2] / "examples" / "v3"
    for path in (installed, *_CANDIDATES):
        if path.is_dir():
            return path
    pytest.skip("the Spec examples are not available")


def example(name: str) -> dict:
    return json.loads((examples_dir() / f"{name}.json").read_text(encoding="utf-8"))
