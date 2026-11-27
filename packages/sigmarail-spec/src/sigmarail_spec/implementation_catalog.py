"""Explicit allowlist of executable Pydantic implementations.

Catalogs are immutable values owned by the deployment host. A document can
select a stable type ID, but can never request a Python import path. Extensions
must be imported by trusted host code and placed in a catalog before binding.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal, Mapping, TypeVar

from pydantic import BaseModel, TypeAdapter

from . import expr
from .strategy import rules

ModelT = TypeVar("ModelT", bound=BaseModel)


@dataclass(frozen=True)
class NodeCapabilities:
    type_id: str
    result_type: Literal["boolean", "number", "action"]
    slots: frozenset[str]
    sites: frozenset[str]
    result_scope: Literal[
        "row", "time_series", "cross_section", "position", "account", "pair", "order",
        "site_context", "scalar",
    ] = "row"
    warmup: int | None = None
    missing_data: str = "fail_closed"
    required_contexts: frozenset[str] = frozenset()
    backends: frozenset[str] = frozenset({"python"})
    terminal: bool = False
    implementation_revision: str = "1"

    def __post_init__(self) -> None:
        allowed_slots = {"universe", "alpha", "pcm", "risk", "execution"}
        allowed_sites = {"slot", "universe_query", "graph_policy"}
        allowed_backends = {"python", "clickhouse_sql", "lean"}
        if not self.type_id or self.type_id.strip() != self.type_id:
            raise ValueError("type_id must be a non-empty trimmed stable ID")
        if not self.slots <= allowed_slots:
            raise ValueError(f"unknown strategy slot(s): {sorted(self.slots - allowed_slots)}")
        if not self.sites or not self.sites <= allowed_sites:
            raise ValueError(f"invalid implementation site(s): {sorted(self.sites - allowed_sites)}")
        if not self.backends or not self.backends <= allowed_backends:
            raise ValueError(f"invalid implementation backend(s): {sorted(self.backends - allowed_backends)}")
        if not self.implementation_revision:
            raise ValueError("implementation_revision must be non-empty")
        if self.warmup is not None and self.warmup < 0:
            raise ValueError("warmup cannot be negative")
        if not self.missing_data:
            raise ValueError("missing_data policy must be documented")

    def as_dict(self) -> dict[str, Any]:
        return {
            "type_id": self.type_id,
            "result_type": self.result_type,
            "result_scope": self.result_scope,
            "warmup": self.warmup,
            "missing_data": self.missing_data,
            "slots": sorted(self.slots),
            "sites": sorted(self.sites),
            "required_contexts": sorted(self.required_contexts),
            "backends": sorted(self.backends),
            "terminal": self.terminal,
            "implementation_revision": self.implementation_revision,
        }


@dataclass(frozen=True)
class Implementation:
    model: type[BaseModel]
    capabilities: NodeCapabilities


class ImplementationCatalog:
    """An immutable map from serialized IDs to host-approved model classes."""

    def __init__(self, implementations: Mapping[str, Implementation] | None = None) -> None:
        copied = dict(implementations or {})
        if any(key != item.capabilities.type_id for key, item in copied.items()):
            raise ValueError("catalog keys must equal each implementation's type_id")
        self._implementations = MappingProxyType(copied)

    @classmethod
    def builtins(cls) -> "ImplementationCatalog":
        items: dict[str, Implementation] = {}
        boolean = (
            expr.AllExpr, expr.AnyExpr, expr.NotExpr, expr.CmpGt, expr.CmpGte,
            expr.CmpLt, expr.CmpLte, expr.CmpEq, expr.CmpNeq, expr.ColGteExpr,
            expr.ColLteExpr, expr.ColEqExpr, expr.ColBetweenExpr, expr.InTickersExpr,
            expr.BoolLiteral,
            expr.SignalExpr, expr.RegimeExpr, expr.SignalCompareExpr,
            expr.RegimeMartAllowsEntriesExpr, expr.RegimeAllowsEntriesExpr,
        )
        sql_boolean = {
            "all", "any", "not", "gt", "gte", "lt", "lte", "eq",
            "col_gte", "col_lte", "col_eq", "between", "in_tickers",
        }
        numeric = (
            expr.ColRef, expr.PosRef, expr.BindingRef, expr.LitVal, expr.FormulaExpr,
            expr.MinExpr, expr.MaxExpr, expr.ClampExpr, expr.AbsExpr, expr.CondExpr,
        )
        for model in boolean:
            type_id = model.model_fields["type"].default
            special = type_id in {
                "signal", "signal_compare", "regime", "regime_allows_entries",
                "regime_mart_allows_entries",
            }
            required = frozenset({"signal"}) if type_id.startswith("signal") else (
                frozenset({"regime"}) if type_id.startswith("regime") else frozenset()
            )
            items[type_id] = Implementation(
                model,
                NodeCapabilities(
                    type_id, "boolean",
                    result_scope="scalar" if type_id == "bool" else "site_context",
                    missing_data="not_applicable" if type_id == "bool" else "unknown_fails_closed",
                    slots=frozenset() if special else frozenset({"alpha", "pcm", "risk", "execution", "universe"}),
                    sites=frozenset({"graph_policy"}) if special else (
                        frozenset({"slot"}) if type_id == "bool" else frozenset({"universe_query", "slot"})
                    ),
                    required_contexts=required,
                    # SQL support is deliberately enumerated from the actual
                    # compile_bool_expr_sql visitor. A node is not SQL-capable
                    # merely because it contains ordinary Python values.
                    backends=frozenset({"python", "clickhouse_sql"}) if type_id in sql_boolean else frozenset({"python"}),
                ),
            )
        for model in numeric:
            type_id = model.model_fields["type"].default
            runtime_binding = type_id in {"pos", "ref"}
            items[type_id] = Implementation(
                model,
                NodeCapabilities(
                    type_id, "number",
                    result_scope=("position" if type_id == "pos" else "site_context" if type_id == "ref" else "row"),
                    missing_data="propagate_none",
                    slots=frozenset({"alpha", "pcm", "risk", "execution"}) if runtime_binding else frozenset({"alpha", "pcm", "risk", "execution", "universe"}),
                    sites=frozenset({"slot"}) if runtime_binding else frozenset({"slot", "universe_query"}),
                    required_contexts=frozenset({"pos"}) if type_id == "pos" else frozenset(),
                    # The current SQL visitor supports only col/lit/formula
                    # operands; aggregate, clamp, abs and conditional operands
                    # are runtime-only until an equivalent lowering exists.
                    backends=frozenset({"python", "clickhouse_sql"}) if type_id in {"col", "lit", "formula"} else frozenset({"python"}),
                ),
            )
        for type_id, model in rules._ACTION_CLASSES.items():
            spec = rules.ACTION_REGISTRY[type_id]
            items[type_id] = Implementation(
                model,
                NodeCapabilities(
                    type_id, "action", result_scope="site_context",
                    missing_data="required_action_inputs_fail_closed",
                    slots=spec.slots, sites=frozenset({"slot"}), terminal=spec.terminal,
                ),
            )
        return cls(items)

    def with_implementation(
        self,
        type_id: str,
        model: type[ModelT],
        capabilities: NodeCapabilities,
    ) -> "ImplementationCatalog":
        """Return a new catalog containing one explicitly supplied Pydantic class."""
        key = str(type_id).strip()
        if not key or key in self._implementations:
            raise ValueError(f"empty or already registered implementation ID: {key!r}")
        if capabilities.type_id != key:
            raise ValueError("capabilities.type_id must match type_id")
        if not callable(getattr(model, "model_validate", None)):
            raise TypeError("implementation must be a Pydantic model class")
        if getattr(model, "model_config", {}).get("extra") != "forbid":
            raise ValueError("implementation model must set ConfigDict(extra='forbid')")
        fields = getattr(model, "model_fields", {})
        discriminator = fields.get("type")
        if discriminator is None or discriminator.default != key:
            raise ValueError("implementation must declare a Literal type field matching type_id")
        if capabilities.result_type != "action" and not callable(getattr(model, "evaluate", None)):
            raise TypeError("expression implementation must provide evaluate(context)")
        if capabilities.result_type == "action" and not callable(getattr(model, "apply", None)):
            raise TypeError("action implementation must provide apply(context)")
        updated = dict(self._implementations)
        updated[key] = Implementation(model, capabilities)
        return ImplementationCatalog(updated)

    def get(self, type_id: str) -> Implementation:
        try:
            return self._implementations[type_id]
        except KeyError as exc:
            raise ValueError(f"unknown implementation ID: {type_id!r}") from exc

    def bind(
        self, data: Any, *, result_type: str, site: str = "slot", slot: str | None = None,
        allowed_namespaces: frozenset[str] | None = None,
    ) -> BaseModel:
        if isinstance(data, BaseModel):
            type_id = getattr(data, "type", None)
            implementation = self.get(str(type_id))
            if not isinstance(data, implementation.model):
                raise TypeError(f"node {type_id!r} is not an instance of its catalog class")
            bound = data
        else:
            if not isinstance(data, Mapping):
                raise TypeError("expression/action node must be a JSON object")
            type_id = data.get("type")
            if not isinstance(type_id, str):
                raise ValueError("node must declare a string type ID")
            implementation = self.get(type_id)
            bound = implementation.model.model_validate(data)
        caps = implementation.capabilities
        if caps.result_type != result_type:
            raise ValueError(f"node {caps.type_id!r} returns {caps.result_type}, expected {result_type}")
        if site not in caps.sites:
            raise ValueError(f"node {caps.type_id!r} is unsupported at site {site!r}")
        if slot is not None and slot not in caps.slots:
            raise ValueError(f"node {caps.type_id!r} is unsupported in slot {slot!r}")
        tree = bound.model_dump(mode="python")
        self._validate_tree_capabilities(
            tree, site=site, slot=slot, allowed_namespaces=allowed_namespaces
        )
        return bound

    def _validate_tree_capabilities(
        self, value: Any, *, site: str, slot: str | None,
        allowed_namespaces: frozenset[str] | None,
    ) -> None:
        if isinstance(value, Mapping):
            type_id = value.get("type")
            if isinstance(type_id, str):
                implementation = self.get(type_id)
                caps = implementation.capabilities
                if site not in caps.sites:
                    raise ValueError(f"node {type_id!r} is unsupported at site {site!r}")
                if slot is not None and caps.slots and slot not in caps.slots:
                    raise ValueError(f"node {type_id!r} is unsupported in slot {slot!r}")
                if type_id == "pos" and allowed_namespaces is not None and "pos" not in allowed_namespaces:
                    raise ValueError(f"namespace 'pos' is unsupported in slot {slot!r}")
                if type_id == "ref" and allowed_namespaces is not None:
                    namespace = value.get("ns")
                    if namespace not in allowed_namespaces:
                        raise ValueError(f"namespace {namespace!r} is unsupported in slot {slot!r}")
            for child in value.values():
                self._validate_tree_capabilities(
                    child, site=site, slot=slot, allowed_namespaces=allowed_namespaces
                )
        elif isinstance(value, list):
            for child in value:
                self._validate_tree_capabilities(
                    child, site=site, slot=slot, allowed_namespaces=allowed_namespaces
                )

    def capabilities(self) -> list[dict[str, Any]]:
        return [item.capabilities.as_dict() for _, item in sorted(self._implementations.items())]

    def capability_document(self, *, lean_build_identity: str | None = None) -> dict[str, Any]:
        """Deployment resource suitable for Studio/MCP and backtest provenance."""
        entries = []
        for type_id, implementation in sorted(self._implementations.items()):
            schema = implementation.model.model_json_schema()
            entries.append({
                **implementation.capabilities.as_dict(),
                "python_implementation": f"{implementation.model.__module__}.{implementation.model.__qualname__}",
                "schema_sha256": hashlib.sha256(
                    json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest(),
            })
        body = {"implementations": entries, "lean_build_identity": lean_build_identity}
        body["catalog_digest"] = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return body

    @property
    def digest(self) -> str:
        return self.capability_document()["catalog_digest"]

    def __contains__(self, type_id: str) -> bool:
        return type_id in self._implementations

    def bind_rule(self, data: Mapping[str, Any], *, slot: str) -> "ExecutableRule":
        """Bind one rule's expression and actions through this catalog."""
        if not isinstance(data, Mapping):
            raise TypeError("rule must be an object")
        name = data.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("rule name must be a non-empty string")
        priority = data.get("priority", 0)
        once = data.get("once", False)
        enabled = data.get("enabled", True)
        if type(priority) is not int:
            raise ValueError("rule priority must be an integer")
        if type(once) is not bool:
            raise ValueError("rule once must be a boolean")
        if type(enabled) is not bool:
            raise ValueError("rule enabled must be a boolean")
        tag, description = data.get("tag"), data.get("description")
        if tag is not None and not isinstance(tag, str):
            raise ValueError("rule tag must be a string")
        if description is not None and not isinstance(description, str):
            raise ValueError("rule description must be a string")
        namespaces = {
            "risk": frozenset({"pos", "acct", "regime"}),
            "pcm": frozenset({"cand", "hold", "acct", "pyr", "regime"}),
            "alpha": frozenset({"cand", "hold", "acct", "regime"}),
            "execution": frozenset({"pos", "acct", "regime"}),
        }.get(slot.lower(), frozenset())
        when = self.bind(
            data.get("when"), result_type="boolean", site="slot", slot=slot.lower(),
            allowed_namespaces=namespaces,
        )
        raw_actions = data.get("then", [])
        if not isinstance(raw_actions, list) or (enabled and not raw_actions):
            raise ValueError("enabled rule then must be a non-empty list")
        actions = tuple(self.bind(item, result_type="action", site="slot", slot=slot.lower()) for item in raw_actions)
        return ExecutableRule(
            name=name,
            enabled=enabled,
            priority=priority,
            once=once,
            when=when,
            actions=actions,
            tag=tag,
            description=description,
            catalog=self,
        )


@dataclass(frozen=True)
class ExecutableRule:
    """Rule composed from instances selected by a specific implementation catalog."""

    name: str
    enabled: bool
    priority: int
    once: bool
    when: BaseModel
    actions: tuple[BaseModel, ...]
    tag: str | None
    description: str | None
    catalog: ImplementationCatalog

    def execute(self, context: Any) -> dict[str, Any]:
        if not self.enabled:
            return {"matched": False, "terminal": False, "skipped": "disabled"}
        if self.once and context.rule_has_fired(self.name):
            return {"matched": False, "terminal": False, "skipped": "once"}
        if self.when.evaluate(context.expression_context()) is not True:
            return {"matched": False, "terminal": False}
        terminal = False
        for action in self.actions:
            action.apply(context.action_context())
            terminal = terminal or self.catalog.get(action.type).capabilities.terminal
        context.mark_rule_fired(self.name)
        return {"matched": True, "terminal": terminal}


DEFAULT_IMPLEMENTATION_CATALOG = ImplementationCatalog.builtins()

__all__ = ["DEFAULT_IMPLEMENTATION_CATALOG", "ExecutableRule", "ImplementationCatalog", "NodeCapabilities"]
