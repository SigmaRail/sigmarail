"""The MCP server's bundled schema is the backend's schema, and every MCP operation fits it (#910).

The mcp-server image bundles ``packages/webapp-libs/webapp-api-client/graphql/schema/api.graphql``
and skips, with only a log line, an operation that names a field the file lacks. Regenerate the
file from a running backend with the repository's command::

    pnpm nx run webapp-api-client:graphql:download-schema

or, to refresh only the schema, its first step from ``packages/webapp-libs/webapp-api-client``::

    pnpm rover graph introspect http://localhost:5001/api/graphql/ --output graphql/schema/api.graphql
"""

import inspect
import os
from pathlib import Path

import pytest
from graphql import build_schema, lexicographic_sort_schema, parse, print_schema, validate

PACKAGES = Path(__file__).resolve().parents[4]
BUNDLED = PACKAGES / "webapp-libs/webapp-api-client/graphql/schema/api.graphql"
OPERATIONS = PACKAGES / "mcp-server/operations"

# The backend image holds only packages/backend; CI checks out the whole repository.
pytestmark = [
    pytest.mark.skipif(
        not BUNDLED.exists() and not os.environ.get("GITHUB_ACTIONS"),
        reason="the repository's other packages are not here (backend image)",
    ),
    # The finances app's autouse fixture reads the database for every test.
    pytest.mark.django_db,
]


def _described(schema):
    """Every description in ``schema``: types, fields, arguments, input fields, enum values."""
    for named in schema.type_map.values():
        yield named
        for field in (getattr(named, "fields", None) or {}).values():
            yield field
            yield from (getattr(field, "args", None) or {}).values()
        yield from (getattr(named, "values", None) or {}).values()
    for directive in schema.directives:
        yield directive
        yield from directive.args.values()


def _sorted(schema):
    """The schema printed in name order, each description's indentation removed.

    A Python docstring keeps its indentation in the backend's schema; rover's file holds it as a
    GraphQL block string, which drops the indentation when read back. Only whitespace differs.
    """
    schema = lexicographic_sort_schema(schema)
    for item in _described(schema):
        if item.description:
            item.description = inspect.cleandoc(item.description)
    return print_schema(schema)


def test_the_bundled_schema_is_the_backends():
    from config.schema import schema

    bundled = _sorted(build_schema(BUNDLED.read_text()))
    backend = _sorted(schema.graphql_schema)
    assert bundled == backend, (
        "api.graphql differs from the backend's schema; regenerate it (see this module's docstring)"
    )


def test_every_mcp_operation_validates_against_the_bundled_schema():
    schema = build_schema(BUNDLED.read_text())
    files = sorted(OPERATIONS.glob("*.graphql"))
    assert files
    errors = {
        path.name: [error.message for error in validate(schema, parse(path.read_text()))]
        for path in files
    }
    assert {name: messages for name, messages in errors.items() if messages} == {}
