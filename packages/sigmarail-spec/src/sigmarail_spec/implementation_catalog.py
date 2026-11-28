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
from typing import Any, Literal, Mapping, Protocol, TypeVar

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
    authoring_contracts: frozenset[str] = frozenset({"legacy_rule", "slot_rules_v1"})
    terminal: bool = False
    implementation_revision: str = "1"
    # Child AST paths and required result types. Paths ending in [] traverse
    # each element of a list (for example ``items[]`` or ``args[]``). Declaring
    # these edges lets the catalog recursively bind extension nodes without
    # teaching built-in Pydantic unions about every host plugin.
    child_types: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        allowed_slots = {"universe", "alpha", "portfolio", "pcm", "risk", "execution"}
        allowed_sites = {"slot", "universe_query", "graph_policy"}
        allowed_backends = {"python", "clickhouse_sql", "lean"}
        allowed_contracts = {"legacy_rule", "slot_rules_v1"}
        if not self.type_id or self.type_id.strip() != self.type_id:
            raise ValueError("type_id must be a non-empty trimmed stable ID")
        if not self.slots <= allowed_slots:
            raise ValueError(f"unknown strategy slot(s): {sorted(self.slots - allowed_slots)}")
        if not self.sites or not self.sites <= allowed_sites:
            raise ValueError(f"invalid implementation site(s): {sorted(self.sites - allowed_sites)}")
        if not self.backends or not self.backends <= allowed_backends:
            raise ValueError(f"invalid implementation backend(s): {sorted(self.backends - allowed_backends)}")
        if not self.authoring_contracts or not self.authoring_contracts <= allowed_contracts:
            raise ValueError(f"invalid authoring contract(s): {sorted(self.authoring_contracts - allowed_contracts)}")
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
            "authoring_contracts": sorted(self.authoring_contracts),
            "terminal": self.terminal,
            "implementation_revision": self.implementation_revision,
            "child_types": {path: result for path, result in self.child_types},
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
        expression_children = {
            "all": (("items[]", "boolean"),),
            "any": (("items[]", "boolean"),),
            "not": (("item", "boolean"),),
            "gt": (("left", "number"), ("right", "number")),
            "gte": (("left", "number"), ("right", "number")),
            "lt": (("left", "number"), ("right", "number")),
            "lte": (("left", "number"), ("right", "number")),
            "eq": (("left", "number"), ("right", "number")),
            "neq": (("left", "number"), ("right", "number")),
            "formula": (("args[]", "number"),),
            "min": (("args[]", "number"),),
            "max": (("args[]", "number"),),
            "abs": (("arg", "number"),),
            "clamp": (("value", "number"), ("min", "number"), ("max", "number")),
            "cond": (("when", "boolean"), ("then", "number"), ("otherwise", "number")),
        }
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
            # These compact column predicates are useful for the historical
            # query/rule dialect, but canonical slot rules should be composed
            # from the ordinary comparison and boolean nodes instead.
            legacy_sugar = type_id in {"col_gte", "col_lte", "col_eq", "between"}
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
                    child_types=expression_children.get(type_id, ()),
                    authoring_contracts=(frozenset({"legacy_rule"}) if legacy_sugar else frozenset({"legacy_rule", "slot_rules_v1"})),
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
                    child_types=expression_children.get(type_id, ()),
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
                    authoring_contracts=spec.authoring_contracts,
                    child_types=tuple((name, "number") for name in sorted(spec.operand_args)),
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
        self, data: Any, *, result_type: str, site: str | None = "slot", slot: str | None = None,
        allowed_namespaces: frozenset[str] | None = None,
    ) -> BaseModel:
        if isinstance(data, BaseModel):
            type_id = getattr(data, "type", None)
            implementation = self.get(str(type_id))
            if not isinstance(data, implementation.model):
                raise TypeError(f"node {type_id!r} is not an instance of its catalog class")
            raw: dict[str, Any] = data.model_dump(mode="python")
        else:
            if not isinstance(data, Mapping):
                raise TypeError("expression/action node must be a JSON object")
            type_id = data.get("type")
            if not isinstance(type_id, str):
                raise ValueError("node must declare a string type ID")
            implementation = self.get(type_id)
            raw = dict(data)
        caps = implementation.capabilities
        if caps.result_type != result_type:
            raise ValueError(f"node {caps.type_id!r} returns {caps.result_type}, expected {result_type}")
        if site is not None and site not in caps.sites:
            raise ValueError(f"node {caps.type_id!r} is unsupported at site {site!r}")
        if slot is not None and not self._supports_slot(caps.slots, slot):
            raise ValueError(f"node {caps.type_id!r} is unsupported in slot {slot!r}")
        for path, child_result_type in caps.child_types:
            raw = self._bind_child_path(
                raw,
                path.split("."),
                result_type=child_result_type,
                site=site,
                slot=slot,
                allowed_namespaces=allowed_namespaces,
            )
        # Validate the built-in node's own schema strictly while letting the
        # active host catalog inject extension instances into declared child
        # ports. The public JSON Schema remains the precise built-in union;
        # extension availability is deployment/catalog specific.
        child_values: list[tuple[str, Any]] = []
        safe_raw = raw
        for path, child_result_type in caps.child_types:
            actual = self._get_child_path(raw, path.split("."))
            if actual is None:
                continue
            child_values.append((path, actual))
            safe_raw = self._replace_child_path(
                safe_raw, path.split("."), child_result_type
            )
        bound = implementation.model.model_validate(safe_raw)
        for path, value in child_values:
            bound = self._replace_model_child_path(bound, path.split("."), value)
        tree = bound.model_dump(mode="python")
        self._validate_tree_capabilities(
            tree, site=site, slot=slot, allowed_namespaces=allowed_namespaces
        )
        return bound

    @staticmethod
    def _supports_slot(implementation_slots: frozenset[str], slot: str) -> bool:
        """Match canonical Portfolio to the historical ``pcm`` catalog ID."""
        slot_aliases = {"portfolio", "pcm"} if slot.lower() in {"portfolio", "pcm"} else {slot.lower()}
        normalized_implementation_slots = {item.lower() for item in implementation_slots}
        return bool(slot_aliases & normalized_implementation_slots)

    @staticmethod
    def _get_child_path(value: Any, path: list[str]) -> Any:
        if not path:
            return value
        segment, *tail = path
        is_list = segment.endswith("[]")
        key = segment[:-2] if is_list else segment
        if not isinstance(value, Mapping) or key not in value:
            return None
        child = value[key]
        if is_list:
            return [ImplementationCatalog._get_child_path(item, tail) for item in child]
        return ImplementationCatalog._get_child_path(child, tail)

    @staticmethod
    def _replace_child_path(value: Any, path: list[str], result_type: str) -> Any:
        if not path:
            return expr.BoolLiteral(value=False) if result_type == "boolean" else expr.LitVal(value=0)
        segment, *tail = path
        is_list = segment.endswith("[]")
        key = segment[:-2] if is_list else segment
        if not isinstance(value, Mapping) or key not in value:
            return value
        updated = dict(value)
        child = updated[key]
        if is_list:
            if not isinstance(child, list):
                return value
            updated[key] = [
                ImplementationCatalog._replace_child_path(item, tail, result_type)
                for item in child
            ]
        else:
            updated[key] = ImplementationCatalog._replace_child_path(
                child, tail, result_type
            )
        return updated

    @staticmethod
    def _replace_model_child_path(model: BaseModel, path: list[str], replacement: Any) -> BaseModel:
        if not path:
            return replacement
        segment, *tail = path
        is_list = segment.endswith("[]")
        key = segment[:-2] if is_list else segment
        current = getattr(model, key)
        if is_list:
            values = list(replacement)
            if tail:
                values = [
                    ImplementationCatalog._replace_model_child_path(item, tail, child)
                    for item, child in zip(current, values)
                ]
            return model.model_copy(update={key: values})
        value = (
            ImplementationCatalog._replace_model_child_path(current, tail, replacement)
            if tail
            else replacement
        )
        return model.model_copy(update={key: value})

    def _bind_child_path(
        self,
        value: Any,
        path: list[str],
        *,
        result_type: str,
        site: str | None,
        slot: str | None,
        allowed_namespaces: frozenset[str] | None,
    ) -> Any:
        """Bind one declared child edge, including list-valued expression ports."""
        if result_type == "number" and type(value) in (int, float):
            value = {"type": "lit", "value": value}
        if not path:
            return self.bind(
                value,
                result_type=result_type,
                site=site,
                slot=slot,
                allowed_namespaces=allowed_namespaces,
            )
        segment, *tail = path
        is_list = segment.endswith("[]")
        key = segment[:-2] if is_list else segment
        if not isinstance(value, Mapping) or key not in value or value[key] is None:
            return value
        updated = dict(value)
        child = updated[key]
        if is_list:
            if not isinstance(child, list):
                raise ValueError(f"AST child {key!r} must be a list")
            updated[key] = [
                self._bind_child_path(
                    item,
                    tail,
                    result_type=result_type,
                    site=site,
                    slot=slot,
                    allowed_namespaces=allowed_namespaces,
                )
                for item in child
            ]
        elif tail:
            updated[key] = self._bind_child_path(
                child,
                tail,
                result_type=result_type,
                site=site,
                slot=slot,
                allowed_namespaces=allowed_namespaces,
            )
        else:
            updated[key] = self._bind_child_path(
                child,
                [],
                result_type=result_type,
                site=site,
                slot=slot,
                allowed_namespaces=allowed_namespaces,
            )
        return updated

    def _validate_tree_capabilities(
        self, value: Any, *, site: str | None, slot: str | None,
        allowed_namespaces: frozenset[str] | None,
    ) -> None:
        if isinstance(value, Mapping):
            type_id = value.get("type")
            if isinstance(type_id, str):
                implementation = self.get(type_id)
                caps = implementation.capabilities
                if site is not None and site not in caps.sites:
                    raise ValueError(f"node {type_id!r} is unsupported at site {site!r}")
                if slot is not None and caps.slots and not self._supports_slot(caps.slots, slot):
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
        normalized_slot = slot.strip().lower().replace("_", "")
        namespaces = {
            "risk": frozenset({"pos", "acct", "regime"}),
            "pcm": frozenset({"cand", "hold", "acct", "pyr", "regime"}),
            "portfolio": frozenset({"cand", "hold", "acct", "pyr", "regime"}),
            "portfolioconstruction": frozenset({"cand", "hold", "acct", "pyr", "regime"}),
            "alpha": frozenset({"cand", "hold", "acct", "regime"}),
            "universe": frozenset({"row", "universe", "market"}),
            "universeselection": frozenset({"row", "universe", "market"}),
            "execution": frozenset({"pos", "acct", "regime"}),
        }.get(normalized_slot, frozenset())
        canonical_slot = {
            "pcm": "portfolio",
            "portfolioconstruction": "portfolio",
            "universeselection": "universe",
            "riskmanagement": "risk",
        }.get(normalized_slot, normalized_slot)
        when = self.bind(
            data.get("when"), result_type="boolean", site="slot", slot=canonical_slot,
            allowed_namespaces=namespaces,
        )
        raw_actions = data.get("then", [])
        if not isinstance(raw_actions, list) or (enabled and not raw_actions):
            raise ValueError("enabled rule then must be a non-empty list")
        actions = tuple(
            self.bind(
                item,
                result_type="action",
                site="slot",
                slot=canonical_slot,
                allowed_namespaces=namespaces,
            )
            for item in raw_actions
        )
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

    def bind_slot_rule(self, data: Mapping[str, Any], *, slot: str) -> "ExecutableSlotRule":
        """Bind a canonical five-slot rule to approved expression/action classes.

        The authored rule uses stable ``id``/``label`` fields and an explicit
        once scope. This method is the boundary where its expression tree and
        every ordered effect are resolved against this host's immutable
        catalog. Documents never select Python classes or import paths.
        """
        if not isinstance(data, Mapping):
            raise TypeError("slot rule must be an object")
        allowed = {"id", "label", "priority", "once", "once_scope", "when", "then"}
        unknown = set(data) - allowed
        if unknown:
            raise ValueError(f"slot rule has unknown fields: {sorted(unknown)}")
        rule_id = data.get("id")
        label = data.get("label")
        priority = data.get("priority")
        once = data.get("once")
        once_scope = data.get("once_scope")
        if not isinstance(rule_id, str) or not rule_id.strip():
            raise ValueError("slot rule id must be a non-empty string")
        if not isinstance(label, str) or not label.strip():
            raise ValueError("slot rule label must be a non-empty string")
        if type(priority) is not int:
            raise ValueError("slot rule priority must be an integer")
        if type(once) is not bool:
            raise ValueError("slot rule once must be a boolean")
        valid_scopes = {"security", "position", "pair", "account"}
        if once and once_scope not in valid_scopes:
            raise ValueError("once=true requires a supported once_scope")
        if not once and once_scope is not None:
            raise ValueError("once_scope is only valid when once=true")
        condition = self.bind(
            data.get("when"), result_type="boolean", site="slot", slot=slot,
            allowed_namespaces=_slot_namespaces(slot),
        )
        self._validate_authoring_contract(condition, "slot_rules_v1")
        raw_actions = data.get("then")
        if not isinstance(raw_actions, list) or not raw_actions:
            raise ValueError("slot rule then must be a non-empty ordered list of actions")
        actions = tuple(
            self.bind(
                action, result_type="action", site="slot", slot=slot,
                allowed_namespaces=_slot_namespaces(slot),
            )
            for action in raw_actions
        )
        for action in actions:
            self._validate_authoring_contract(action, "slot_rules_v1")
            capabilities = self.get(str(getattr(action, "type", ""))).capabilities
            if "slot_rules_v1" not in capabilities.authoring_contracts:
                raise ValueError(
                    f"action {capabilities.type_id!r} is not supported by canonical slot rules v1"
                )
        return ExecutableSlotRule(
            id=rule_id,
            label=label,
            priority=priority,
            once=once,
            once_scope=once_scope,
            when=condition,
            actions=actions,
            catalog=self,
        )

    def _validate_authoring_contract(self, value: Any, contract: str) -> None:
        """Reject nested nodes that are valid in the registry but not this grammar."""
        if isinstance(value, BaseModel):
            type_id = getattr(value, "type", None)
            if isinstance(type_id, str):
                capabilities = self.get(type_id).capabilities
                if contract not in capabilities.authoring_contracts:
                    contract_label = (
                        "canonical slot rules v1"
                        if contract == "slot_rules_v1"
                        else contract
                    )
                    raise ValueError(
                        f"node {type_id!r} is not supported by {contract_label}"
                    )
            for child in value.__dict__.values():
                self._validate_authoring_contract(child, contract)
        elif isinstance(value, Mapping):
            type_id = value.get("type")
            if isinstance(type_id, str):
                capabilities = self.get(type_id).capabilities
                if contract not in capabilities.authoring_contracts:
                    contract_label = (
                        "canonical slot rules v1"
                        if contract == "slot_rules_v1"
                        else contract
                    )
                    raise ValueError(
                        f"node {type_id!r} is not supported by {contract_label}"
                    )
            for child in value.values():
                self._validate_authoring_contract(child, contract)
        elif isinstance(value, (list, tuple)):
            for child in value:
                self._validate_authoring_contract(child, contract)

    def bind_strategy_slots(self, slots: Mapping[str, Any]) -> "BoundStrategySlots":
        """Bind all configured canonical rules, including injected slot actions."""
        from .strategy.pipeline import StrategySlots

        validated_slots = StrategySlots.model_validate(slots)
        slots = validated_slots.model_dump(mode="json", exclude_none=True)
        expected = ("universe", "alpha", "portfolio", "risk", "execution")
        if not isinstance(slots, Mapping) or set(slots) != set(expected):
            raise ValueError("canonical slots must contain exactly the five strategy slots")
        bound: dict[str, BoundSlotRuleList] = {}
        for slot in expected:
            config = slots[slot]
            if not isinstance(config, Mapping):
                raise TypeError(f"{slot} slot must be an object")
            unknown = set(config) - ({"rules", "mode"} if slot == "risk" else {"rules"})
            if unknown:
                raise ValueError(f"{slot} slot has unknown fields: {sorted(unknown)}")
            rules = config.get("rules")
            if not isinstance(rules, list):
                raise ValueError(f"{slot}.rules must be a list")
            mode = config.get("mode") if slot == "risk" else None
            if slot == "risk" and mode == "no_risk":
                if rules:
                    raise ValueError("risk mode 'no_risk' cannot contain rules")
                bound[slot] = BoundSlotRuleList(slot, (), configured_no_risk=True)
                continue
            if slot == "risk" and mode not in (None, "rules"):
                raise ValueError("risk mode must be 'rules', 'no_risk', or unconfigured")
            if slot == "risk" and rules and mode != "rules":
                raise ValueError("risk rules require mode 'rules'")
            bound_rules = tuple(
                self.bind_slot_rule(rule, slot=slot) for rule in rules
            )
            if slot == "risk" and mode == "rules" and not bound_rules:
                raise ValueError("risk mode 'rules' requires at least one rule")
            # Stable sort preserves authored order among equal priorities.
            ordered = tuple(sorted(enumerate(bound_rules), key=lambda item: (item[1].priority, item[0])))
            bound[slot] = BoundSlotRuleList(slot, tuple(rule for _, rule in ordered))
        return BoundStrategySlots(bound)

    def bind_pipeline_document(self, document: Any) -> "BoundStrategySlots":
        """Validate and bind the canonical slot rules in a PipelineDocument."""
        from .strategy.pipeline import PipelineDocument

        parsed = (
            document if isinstance(document, PipelineDocument)
            else PipelineDocument.model_validate(document)
        )
        if parsed.slot_rules_version != 1 or parsed.slots is None:
            raise ValueError("document does not use canonical five-slot rules")
        slots = parsed.slots.model_dump(mode="json", exclude_none=True)
        return self.bind_strategy_slots(slots)


def _slot_namespaces(slot: str) -> frozenset[str]:
    normalized = slot.strip().lower().replace("_", "")
    namespaces = {
        "risk": frozenset({"pos", "acct", "regime"}),
        "riskmanagement": frozenset({"pos", "acct", "regime"}),
        "portfolio": frozenset({"cand", "hold", "acct", "pyr", "regime"}),
        "pcm": frozenset({"cand", "hold", "acct", "pyr", "regime"}),
        "portfolioconstruction": frozenset({"cand", "hold", "acct", "pyr", "regime"}),
        "alpha": frozenset({"cand", "hold", "acct", "regime"}),
        "universe": frozenset({"row", "universe", "market"}),
        "universeselection": frozenset({"row", "universe", "market"}),
        "execution": frozenset({"pos", "acct", "regime"}),
    }
    try:
        return namespaces[normalized]
    except KeyError as exc:
        raise ValueError(f"unknown strategy slot: {slot!r}") from exc


class SlotRuleExecutionContext(Protocol):
    """Context contract for canonical rules, including once-scope identity."""

    def expression_context(self) -> Any: ...
    def action_context(self) -> Any: ...
    def rule_has_fired(self, rule_id: str, scope: str) -> bool: ...
    def mark_rule_fired(self, rule_id: str, scope: str) -> None: ...


@dataclass(frozen=True)
class ExecutableSlotRule:
    """Canonical rule bound to catalog-owned expression and action instances."""

    id: str
    label: str
    priority: int
    once: bool
    once_scope: str | None
    when: BaseModel
    actions: tuple[BaseModel, ...]
    catalog: ImplementationCatalog

    def execute(self, context: SlotRuleExecutionContext) -> dict[str, Any]:
        if self.once and context.rule_has_fired(self.id, self.once_scope or ""):
            return {"matched": False, "terminal": False, "skipped": "once"}
        if self.when.evaluate(context.expression_context()) is not True:
            return {"matched": False, "terminal": False}
        terminal = False
        for action in self.actions:
            action.apply(context.action_context())
            terminal = terminal or self.catalog.get(action.type).capabilities.terminal
        if self.once:
            context.mark_rule_fired(self.id, self.once_scope or "")
        return {"matched": True, "terminal": terminal}


@dataclass(frozen=True)
class BoundSlotRuleList:
    slot: str
    rules: tuple[ExecutableSlotRule, ...]
    configured_no_risk: bool = False

    def execute(self, context: SlotRuleExecutionContext) -> list[dict[str, Any]]:
        """Run in priority/authored order; a terminal effect stops lower rules."""
        results: list[dict[str, Any]] = []
        for rule in self.rules:
            result = rule.execute(context)
            results.append({"rule_id": rule.id, **result})
            if result["matched"] and result["terminal"]:
                break
        return results


@dataclass(frozen=True)
class BoundStrategySlots:
    slots: Mapping[str, BoundSlotRuleList]

    def __post_init__(self) -> None:
        object.__setattr__(self, "slots", MappingProxyType(dict(self.slots)))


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

__all__ = [
    "BoundSlotRuleList", "BoundStrategySlots", "DEFAULT_IMPLEMENTATION_CATALOG",
    "ExecutableRule", "ExecutableSlotRule", "ImplementationCatalog", "NodeCapabilities",
    "SlotRuleExecutionContext",
]
