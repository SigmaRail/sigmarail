from __future__ import annotations

from typing import Any, Literal

import pytest
from pydantic import BaseModel, ConfigDict

from sigmarail_spec import ImplementationCatalog, NodeCapabilities
from sigmarail_spec.strategy.rules import action_catalog, validate_rules
from sigmarail_spec.expression_context import ExpressionContext


class StubActionContext:
    def __init__(self):
        self.effects = []

    def number(self, operand):
        return operand.evaluate(ExpressionContext(row={"x": 12}))

    def exit(self, fraction): self.effects.append(("exit", fraction))
    def trim(self, fraction): self.effects.append(("trim", fraction))
    def ratchet_stop(self, value, mode): self.effects.append(("ratchet_stop", value, mode))
    def cap_weight(self, value): self.effects.append(("cap_weight", value))
    def arm_cooldown(self, days): self.effects.append(("arm_cooldown", days))
    def set_flag(self, flag): self.effects.append(("set_flag", flag))
    def enter(self, scale): self.effects.append(("enter", scale))
    def add(self, scale): self.effects.append(("add", scale))
    def skip(self): self.effects.append(("skip",))
    def resize(self, value): self.effects.append(("resize", value))
    def displace(self, action): self.effects.append(("displace", action.type))
    def include_candidate(self): self.effects.append(("include_candidate",))
    def emit_insight(self, direction, period_days, weight):
        self.effects.append(("emit_insight", direction, period_days, weight))
    def set_market_order(self, session): self.effects.append(("market_order", session))
    def set_target(self, weight): self.effects.append(("set_target", weight))
    def extension_effect(self, effect): self.effects.append(("extension_effect", effect))


class StubRuleContext:
    def __init__(self):
        self.actions = StubActionContext()
        self.fired = set()

    def expression_context(self): return ExpressionContext(row={"x": 12})
    def action_context(self): return self.actions
    def rule_has_fired(self, name): return name in self.fired
    def mark_rule_fired(self, name): self.fired.add(name)


def test_bound_rule_composes_injected_expression_and_typed_action_instances() -> None:
    class GreaterThanTen(BaseModel):
        model_config = ConfigDict(extra="forbid")
        type: Literal["test_gt_ten"] = "test_gt_ten"

        def evaluate(self, context: ExpressionContext) -> bool:
            return context.row.get("x", 0) > 10

    catalog = ImplementationCatalog.builtins().with_implementation(
        "test_gt_ten", GreaterThanTen,
        NodeCapabilities("test_gt_ten", "boolean", frozenset({"risk"}), frozenset({"slot"})),
    )
    rule = catalog.bind_rule({
        "name": "exit above ten", "once": True,
        "when": {"type": "test_gt_ten"},
        "then": [{"type": "exit", "fraction": 0.5}, {"type": "set_flag", "flag": "recorded"}],
    }, slot="risk")
    context = StubRuleContext()
    assert rule.execute(context) == {"matched": True, "terminal": True}
    assert context.actions.effects == [("exit", 0.5), ("set_flag", "recorded")]
    assert rule.execute(context) == {"matched": False, "terminal": False, "skipped": "once"}


def test_risk_action_operands_can_be_composed_expressions() -> None:
    rule = ImplementationCatalog.builtins().bind_rule(
        {
            "name": "composed_trim",
            "when": {"type": "bool", "value": True},
            "then": [{
                "type": "trim",
                "fraction": {
                    "type": "formula",
                    "op": "+",
                    "args": [
                        {"type": "lit", "value": 0.10},
                        {"type": "lit", "value": 0.10},
                    ],
                },
            }],
        },
        slot="risk",
    )
    context = StubRuleContext()
    assert rule.execute(context) == {"matched": True, "terminal": True}
    assert context.actions.effects == [("trim", pytest.approx(0.2))]


def test_host_extension_composes_inside_boolean_tree_and_action_operand() -> None:
    class DoubleValue(BaseModel):
        model_config = ConfigDict(extra="forbid")
        type: Literal["test_double_value"] = "test_double_value"
        arg: Any

        def evaluate(self, context: ExpressionContext) -> float | None:
            value = self.arg.evaluate(context)
            return None if value is None else value * 2

    catalog = ImplementationCatalog.builtins().with_implementation(
        "test_double_value",
        DoubleValue,
        NodeCapabilities(
            "test_double_value",
            "number",
            frozenset({"risk"}),
            frozenset({"slot"}),
            child_types=(("arg", "number"),),
        ),
    )
    rule = catalog.bind_rule(
        {
            "name": "nested_extension",
            "when": {
                "type": "all",
                "items": [
                    {
                        "type": "gte",
                        "left": {
                            "type": "test_double_value",
                            "arg": {"type": "col", "name": "x"},
                        },
                        "right": {"type": "lit", "value": 20},
                    }
                ],
            },
            "then": [
                {
                    "type": "trim",
                    "fraction": {
                        "type": "test_double_value",
                        "arg": {"type": "lit", "value": 0.1},
                    },
                }
            ],
        },
        slot="risk",
    )
    context = StubRuleContext()
    assert rule.execute(context) == {"matched": True, "terminal": True}
    assert context.actions.effects == [("trim", pytest.approx(0.2))]


def test_rule_binding_rejects_python_paths_and_wrong_slot_actions() -> None:
    catalog = ImplementationCatalog.builtins()
    base = {"name": "safe", "when": {"type": "all", "items": [{"type": "eq", "left": {"type": "col", "name": "x"}, "right": {"type": "lit", "value": 1}}]}, "then": [{"type": "exit", "fraction": 1}]}
    bad_type = {**base, "when": {"type": "python:builtins.eval"}}
    with pytest.raises(ValueError, match="unknown implementation ID"):
        catalog.bind_rule(bad_type, slot="risk")
    with pytest.raises(ValueError, match="unsupported in slot"):
        catalog.bind_rule(base, slot="pcm")


def test_action_catalog_exposes_pydantic_parameter_schema_for_generic_editors() -> None:
    actions = {item["id"]: item for item in action_catalog()}
    trim = actions["trim"]
    fraction = trim["parameters"][0]
    assert fraction["name"] == "fraction"
    assert fraction["kind"] == "operand"
    assert fraction["required"] is True
    assert fraction["schema"] == {"type": "expression", "result_type": "number"}
    assert trim["example"]["fraction"] == 0.25
    actions = {item["id"]: item for item in action_catalog()}
    assert "slot_rules_v1" not in actions["enter"]["authoring_contracts"]
    assert "slot_rules_v1" not in actions["resize"]["authoring_contracts"]
    assert "slot_rules_v1" in actions["set_target"]["authoring_contracts"]


def test_canonical_rule_binding_rejects_actions_with_hidden_legacy_sizing() -> None:
    catalog = ImplementationCatalog.builtins()
    slots = {
        "universe": {"rules": []},
        "alpha": {"rules": []},
        "portfolio": {"rules": [{
            "id": "entry", "label": "Entry", "priority": 0,
            "once": False, "when": {"type": "bool", "value": True},
            "then": [{"type": "enter"}],
        }]},
        "risk": {"mode": "no_risk", "rules": []},
        "execution": {"rules": []},
    }
    with pytest.raises(ValueError, match="not supported by canonical slot rules v1"):
        catalog.bind_strategy_slots(slots)


def test_custom_implementation_must_be_strict_and_catalog_digest_is_stable() -> None:
    class LooseExpression(BaseModel):
        type: Literal["loose"] = "loose"

        def evaluate(self, context: ExpressionContext) -> bool:
            return True

    capabilities = NodeCapabilities("loose", "boolean", frozenset({"alpha"}), frozenset({"slot"}))
    with pytest.raises(ValueError, match="extra='forbid'"):
        ImplementationCatalog.builtins().with_implementation("loose", LooseExpression, capabilities)

    class StrictExpression(BaseModel):
        model_config = ConfigDict(extra="forbid")
        type: Literal["strict_test"] = "strict_test"

        def evaluate(self, context: ExpressionContext) -> bool:
            return True

    catalog = ImplementationCatalog.builtins().with_implementation(
        "strict_test", StrictExpression,
        NodeCapabilities("strict_test", "boolean", frozenset({"alpha"}), frozenset({"slot"})),
    )
    assert catalog.digest == catalog.capability_document()["catalog_digest"]
    assert catalog.digest != ImplementationCatalog.builtins().digest
    assert "strict_test" not in ImplementationCatalog.builtins()


def test_disabled_rule_draft_is_valid_and_has_no_effect() -> None:
    catalog = ImplementationCatalog.builtins()
    draft = catalog.bind_rule(
        {
            "name": "rule_1",
            "enabled": False,
            "when": {"type": "bool", "value": False},
            "then": [],
        },
        slot="risk",
    )
    context = StubRuleContext()
    assert draft.execute(context) == {"matched": False, "terminal": False, "skipped": "disabled"}
    assert context.actions.effects == []
    assert validate_rules(
        [{"name": "rule_1", "enabled": False, "when": {"type": "bool", "value": False}, "then": []}],
        slot="risk",
    )[0].enabled is False

    with pytest.raises(ValueError, match="non-empty list"):
        catalog.bind_rule(
            {
                "name": "bad_active_rule",
                "enabled": True,
                "when": {"type": "bool", "value": True},
                "then": [],
            },
            slot="risk",
        )


@pytest.mark.parametrize(
    ("slot", "action"),
    [("universe", "include_candidate"), ("alpha", "emit_insight"), ("execution", "market_order")],
)
def test_builtin_rule_actions_are_registered_for_each_slot(slot: str, action: str) -> None:
    action_value = {
        "include_candidate": {"type": action},
        "emit_insight": {"type": action, "direction": "up", "period_days": 5},
        "market_order": {"type": action, "session": "moo"},
    }[action]
    rules = validate_rules(
        [{
            "name": "explicit_slot_rule",
            "when": {"type": "bool", "value": True},
            "then": [action_value],
        }],
        slot=slot,
    )
    assert rules[0].then[0].type == action


@pytest.mark.parametrize("slot", ["universe", "alpha", "execution"])
def test_catalog_rule_validator_accepts_explicitly_injected_slot_action(slot: str) -> None:
    class HostEffect(BaseModel):
        model_config = ConfigDict(extra="forbid")
        type: Literal["host_effect"] = "host_effect"

        def apply(self, context: StubActionContext) -> None:
            context.extension_effect(slot)

    catalog = ImplementationCatalog.builtins().with_implementation(
        "host_effect",
        HostEffect,
        NodeCapabilities(
            "host_effect", "action", frozenset({slot}), frozenset({"slot"})
        ),
    )
    rules = validate_rules(
        [{
            "name": f"{slot}_rule",
            "when": {"type": "bool", "value": True},
            "then": [{"type": "host_effect"}],
        }],
        slot=slot,
        catalog=catalog,
    )
    context = StubRuleContext()
    assert rules[0].execute(context) == {"matched": True, "terminal": False}
    assert context.actions.effects == [("extension_effect", slot)]


def test_catalog_rule_validator_uses_portfolio_alias_for_pcm_actions() -> None:
    catalog = ImplementationCatalog.builtins()
    rules = validate_rules(
        [{
            "name": "enter_candidate",
            "when": {"type": "bool", "value": True},
            "then": [{"type": "enter"}],
        }],
        slot="portfolio",
        catalog=catalog,
    )
    context = StubRuleContext()
    assert rules[0].execute(context) == {"matched": True, "terminal": True}
    assert context.actions.effects == [("enter", 1.0)]


def test_canonical_portfolio_target_weight_is_explicit_and_expression_composable() -> None:
    catalog = ImplementationCatalog.builtins()
    rule = catalog.bind_slot_rule({
        "id": "target-weight",
        "label": "Set target weight",
        "priority": 0,
        "once": False,
        "once_scope": None,
        "when": {"type": "bool", "value": True},
        "then": [{
            "type": "set_target",
            "weight": {
                "type": "formula",
                "op": "+",
                "args": [
                    {"type": "lit", "value": 0.25},
                    {"type": "lit", "value": 0.25},
                ],
            },
        }],
    }, slot="portfolio")
    context = StubRuleContext()

    assert rule.execute(context) == {"matched": True, "terminal": True}
    assert context.actions.effects == [("set_target", pytest.approx(0.5))]


@pytest.mark.parametrize("weight", [-1.1, 1.1])
def test_canonical_portfolio_target_rejects_out_of_range_weight(weight: float) -> None:
    rule = ImplementationCatalog.builtins().bind_slot_rule({
        "id": "target-weight",
        "label": "Set target weight",
        "priority": 0,
        "once": False,
        "once_scope": None,
        "when": {"type": "bool", "value": True},
        "then": [{"type": "set_target", "weight": weight}],
    }, slot="portfolio")
    with pytest.raises(ValueError, match="must resolve"):
        rule.execute(StubRuleContext())


def test_canonical_slot_rules_bind_catalog_nodes_order_and_scope_once() -> None:
    class EmitInsight(BaseModel):
        model_config = ConfigDict(extra="forbid")
        type: Literal["test_host_emit_insight"] = "test_host_emit_insight"

        def apply(self, context: StubActionContext) -> None:
            context.extension_effect("insight")

    catalog = ImplementationCatalog.builtins().with_implementation(
        "test_host_emit_insight", EmitInsight,
        NodeCapabilities(
            "test_host_emit_insight", "action", frozenset({"alpha"}), frozenset({"slot"}),
            terminal=True,
        ),
    )
    slots = {
        "universe": {"rules": []},
        "alpha": {"rules": [
            {
                "id": "later", "label": "Later rule", "priority": 20,
                "once": False, "when": {"type": "bool", "value": True},
                "then": [{"type": "test_host_emit_insight"}],
            },
            {
                "id": "first", "label": "First rule", "priority": 1,
                "once": True, "once_scope": "security",
                "when": {"type": "bool", "value": True},
                "then": [{"type": "test_host_emit_insight"}],
            },
        ]},
        "portfolio": {"rules": []},
        "risk": {"mode": "no_risk", "rules": []},
        "execution": {"rules": []},
    }

    class ScopedContext:
        def __init__(self):
            self.actions = StubActionContext()
            self.fired = set()

        def expression_context(self):
            return ExpressionContext()

        def action_context(self):
            return self.actions

        def rule_has_fired(self, rule_id, scope):
            return (rule_id, scope) in self.fired

        def mark_rule_fired(self, rule_id, scope):
            self.fired.add((rule_id, scope))

    bound = catalog.bind_strategy_slots(slots)
    assert bound.slots["risk"].configured_no_risk is True
    context = ScopedContext()
    assert bound.slots["alpha"].execute(context) == [
        {"rule_id": "first", "matched": True, "terminal": True},
    ]
    assert context.actions.effects == [("extension_effect", "insight")]
    assert context.fired == {("first", "security")}
    assert bound.slots["alpha"].execute(context) == [
        {"rule_id": "first", "matched": False, "terminal": False, "skipped": "once"},
        {"rule_id": "later", "matched": True, "terminal": True},
    ]


def test_canonical_slot_rule_binding_rejects_unknown_nodes_wrong_slots_and_risk_mode_mismatch() -> None:
    catalog = ImplementationCatalog.builtins()
    rule = {
        "id": "unknown", "label": "Unknown", "priority": 0,
        "once": False, "when": {"type": "bool", "value": True},
        "then": [{"type": "python:os.system"}],
    }
    with pytest.raises(ValueError, match="unknown implementation ID"):
        catalog.bind_slot_rule(rule, slot="alpha")
    with pytest.raises(ValueError, match="unsupported in slot"):
        catalog.bind_slot_rule({**rule, "then": [{"type": "exit", "fraction": 1}]}, slot="alpha")
    with pytest.raises(ValueError, match="not supported by canonical slot rules v1"):
        catalog.bind_slot_rule({
            **rule,
            "when": {"type": "between", "column": "close", "min": 10, "max": 20},
            "then": [{"type": "include_candidate"}],
        }, slot="universe")
    with pytest.raises(ValueError, match="require mode 'rules'"):
        catalog.bind_strategy_slots({
            "universe": {"rules": []}, "alpha": {"rules": []},
            "portfolio": {"rules": []},
            "risk": {"rules": [{**rule, "then": [{"type": "exit", "fraction": 1}]}]},
            "execution": {"rules": []},
        })


@pytest.mark.parametrize(
    ("slot", "action", "expected"),
    [
        ("universe", {"type": "include_candidate"}, ("include_candidate",)),
        (
            "alpha",
            {"type": "emit_insight", "direction": "up", "period_days": 5, "weight": 1},
            ("emit_insight", "up", 5, 1),
        ),
        ("execution", {"type": "market_order", "session": "moc"}, ("market_order", "moc")),
    ],
)
def test_builtin_actions_exist_for_universe_alpha_and_execution_slots(slot, action, expected):
    rules = validate_rules(
        [{"name": "explicit_effect", "when": {"type": "bool", "value": True}, "then": [action]}],
        slot=slot,
        catalog=ImplementationCatalog.builtins(),
    )
    context = StubRuleContext()
    result = rules[0].execute(context)
    assert result == {"matched": True, "terminal": True}
    assert context.actions.effects == [expected]


def test_generated_action_catalog_describes_new_five_slot_effects():
    actions = {item["id"]: item for item in action_catalog()}
    assert actions["include_candidate"]["slots"] == ["universe"]
    assert actions["emit_insight"]["slots"] == ["alpha"]
    assert actions["market_order"]["slots"] == ["execution"]
    period = next(
        item for item in actions["emit_insight"]["parameters"]
        if item["name"] == "period_days"
    )
    assert period["schema"] == {
        "result_type": "number", "type": "expression",
    }


def test_boolean_literal_is_false_or_true_without_row_context() -> None:
    catalog = ImplementationCatalog.builtins()
    from sigmarail_spec.evaluate import evaluate_slot_bool

    assert evaluate_slot_bool({}, {"type": "bool", "value": False}, catalog=catalog) is False
    assert evaluate_slot_bool({}, {"type": "bool", "value": True}, catalog=catalog) is True


def test_builtin_capabilities_only_advertise_implemented_sql_lowerings() -> None:
    catalog = ImplementationCatalog.builtins()
    assert "clickhouse_sql" in catalog.get("gte").capabilities.backends
    assert "clickhouse_sql" not in catalog.get("neq").capabilities.backends
    assert "clickhouse_sql" not in catalog.get("max").capabilities.backends
    assert "clickhouse_sql" not in catalog.get("regime").capabilities.backends
    assert catalog.get("bool").capabilities.result_scope == "scalar"
    assert catalog.get("bool").capabilities.sites == frozenset({"slot"})
    assert catalog.get("gt").capabilities.missing_data == "unknown_fails_closed"
