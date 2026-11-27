# Executable rule and expression implementations

SigmaRail strategy documents contain data, not Python code. A node's `type` selects a class
that the host has already imported and placed in an `ImplementationCatalog`. The document
cannot provide a module path, class name, entry point, or callback.

## Define an implementation

An expression implementation is a Pydantic model with a stable literal discriminator and an
`evaluate(context)` method. It receives the site's read-only `ExpressionContext` and returns
the result type declared in `NodeCapabilities`.

```python
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sigmarail_spec import ImplementationCatalog, NodeCapabilities
from sigmarail_spec.expression_context import ExpressionContext


class AboveSessionVwap(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["above_session_vwap"] = "above_session_vwap"

    def evaluate(self, context: ExpressionContext) -> bool:
        close = context.numeric(context.row.get("close"))
        vwap = context.numeric(context.row.get("session_vwap"))
        return close is not None and vwap is not None and close > vwap


catalog = ImplementationCatalog.builtins().with_implementation(
    "above_session_vwap",
    AboveSessionVwap,
    NodeCapabilities(
        "above_session_vwap",
        result_type="boolean",
        slots=frozenset({"alpha"}),
        sites=frozenset({"slot"}),
        required_contexts=frozenset({"close", "session_vwap"}),
        backends=frozenset({"python"}),
    ),
)
```

The strategy stores only the stable ID and parameters:

```json
{"type": "above_session_vwap"}
```

The host passes the catalog to `ClickHouseUniverseAlgorithm.strategy_implementation_catalog()`
or to an individual slot model in a test. The slot binder checks the type ID, Pydantic fields,
result type, site, slot and referenced namespaces before evaluation. The runtime then invokes
the selected instance's method. Use a new ID and implementation revision when semantics change.

## Actions

Action classes follow the same catalog boundary and implement `apply(context)`. Their method
resolves its expression operands and calls a narrow effect method on the host context. The LEAN
slot adapter provides those effects using `QCAlgorithm`, portfolio targets, position state and
LEAN types. The Spec package does not import LEAN, so it can parse, validate and unit-test
expressions without a LEAN process.

## Catalog safety

- Catalogs are immutable. `with_implementation` returns a new catalog rather than modifying a
  process-global registry.
- Host code imports every extension explicitly. JSON cannot add imports or execute callbacks.
- `capability_document()` reports IDs, Pydantic schema hashes, class identities, result type and
  scope, slot/site support, warm-up, missing-data policy, required contexts, backend declarations,
  and a catalog digest. `warmup: null` means the node itself declares no history requirement; it
  does not assert that a parent strategy has enough data.
- Unsupported IDs, slots, sites, namespaces and offsets fail before execution. Missing row data
  for a valid built-in expression keeps its documented `None`/false behavior.
- `PipelineDocument` accepts legacy documents without version fields as authoring schema 1 and
  expression dialect 2; compilers stamp `ExpressionDialectVersion: 2` on compiled documents.
- A Python-only implementation cannot be used in a ClickHouse SQL query. Declare a backend
  only after providing and testing a lowering with matching semantics.

## Current extension boundary

An injected extension can be a root rule expression or a root value expression and can compose
the built-in `Operand` union in its Pydantic fields. Built-in combinators currently use the
static Spec unions, so an extension ID nested inside `all`/`any` or inside a built-in operand is
rejected. Supporting extension nodes at arbitrary recursive depth requires a catalog-specific
recursive Pydantic adapter and is a follow-up before advertising arbitrary nested plugin trees.

This boundary is explicit so a custom class cannot enter a strategy through a permissive
`dict` field. Tests must cover an extension's schema, declared slot/site, context requirements,
execution result, migration behavior and any declared backend before adding it to a deployment.
