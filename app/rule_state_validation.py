"""Validate persisted actor adapters against installed, trusted rule snapshots."""

import copy
from .rule_eval import integer


def trusted(digest):
    from .rule_library import library, pinned, pin

    try:
        return pinned(digest)
    except ValueError:
        current = library()
        if current.digest != digest:
            raise ValueError("存档所需的已信任规则版本尚未安装")
        pin(current)
        return current


def restore(room):
    from . import dnd2024 as dnd
    from .rule_entities import validate_instance
    from .rule_mechanics import DerivedStatistics

    ids = {a["id"] for a in dnd.actors(room)}
    for actor in dnd.actors(room):
        from .common_actions import validate_state

        validate_state(room, actor)
        from .combat_styles import validate_state as validate_styles

        validate_styles(room, actor)
        from .martial_training import validate_state as validate_training

        validate_training(room, actor)
        from .psionic_powers import validate_state as validate_psionics

        validate_psionics(room, actor)
        from .battle_maneuvers import validate_state as validate_maneuvers

        validate_maneuvers(room, actor)
        from .eldritch_knight import validate_state as validate_knight

        validate_knight(room, actor)
        from .rule_constraints import validate as validate_constraints

        validate_constraints(room, actor)
        from .rule_ongoing import validate as validate_ongoing

        validate_ongoing(room, actor)
        sheet = actor.get("dnd", {})
        choices = sheet.get("rule_passive_choices", {})
        markers = sheet.get("rule_passives", {})
        if (
            not isinstance(choices, dict)
            or len(choices) > 100
            or not isinstance(markers, dict)
            or len(markers) > 100
        ):
            raise ValueError("永久能力记录无效")
        from .rule_library import library
        from .rule_protocol import Selection
        from .rule_contract_v2 import validate_selections

        lib = library()
        for identifier, rows in choices.items():
            if (
                identifier not in lib.definitions
                or lib.bindings[identifier].get("op") != "passive"
            ):
                raise ValueError("永久能力选择未注册")
            validate_selections(
                lib.definitions[identifier],
                next(
                    t.id
                    for t in lib.definitions[identifier].triggers
                    if t.event == "passive_sync"
                ),
                [Selection.model_validate(row) for row in rows],
            )
        for identifier, signature in markers.items():
            if (
                identifier not in lib.definitions
                or lib.bindings[identifier].get("op") != "passive"
                or not isinstance(signature, str)
                or len(signature) != 64
                or any(c not in "0123456789abcdef" for c in signature)
            ):
                raise ValueError("永久能力签名无效")
        from .rule_contract import Duration
        from .dnd_catalog import CONDITIONS

        for effect in sheet.get("effects", []):
            if effect.get("type") not in {"rule_condition", "rule_modifier"}:
                continue
            validate_instance(effect)
            if effect.get("type") == "rule_condition":
                from .rule_conditions import validate_bound

                validate_bound(room, actor, effect)
            lib = trusted(effect["library_digest"])
            if effect.get("definition_id") not in lib.definitions:
                raise ValueError("持续效果所需的规则定义不可用")
            Duration.model_validate(effect["duration"])
            if effect.get("type") == "rule_condition" and (
                effect.get("condition") not in CONDITIONS
                or type(effect.get("preserve_condition")) is not bool
                or effect.get("target") != actor["id"]
            ):
                raise ValueError("持续状态记录无效")
        from .rule_conditions import sync as sync_conditions

        sync_conditions(room, actor)
        entries = sheet.get("rule_derived", [])
        if not isinstance(entries, list) or len(entries) > 1000:
            raise ValueError("派生属性记录无效")
        seen = set()
        for state in entries:
            validate_instance(state)
            lib = trusted(state["library_digest"])
            actual = DerivedStatistics.model_validate(state["spec"])
            if (
                state["id"] in seen
                or state["source"] not in ids
                or state["target"] != actor["id"]
                or actual != lib.mechanics.get(actual.id)
                or state["definition_id"] not in actual.applies_to
            ):
                raise ValueError("派生属性与固定规则版本不匹配")
            seen.add(state["id"])
            # Imported computed caches cannot override the server's formula selection.
            nodes = {n.id for n in actual.nodes}
            if set(state.get("snapshots", {})) - nodes or set(
                state.get("chosen", {})
            ) - {n.statistic for n in actual.nodes}:
                raise ValueError("派生属性快照字段无效")
            state.pop("early_bindings", None)
        proposal = sheet.get("rule_growth_pending")
        if proposal:
            lib = trusted(proposal["library_digest"])
            spec = lib.mechanics.get(proposal["source"])
            eligible = (
                {
                    key
                    for g in spec.grants
                    if g.at_level <= sheet["level"]
                    for key in g.definition_ids
                }
                if spec and spec.kind == "growth_retraining"
                else set()
            )
            if (
                not isinstance(proposal["id"], str)
                or not proposal["definitions"]
                or not set(proposal["definitions"]) <= eligible
                or integer(proposal["level"], 1, 20) != sheet["level"]
            ):
                raise ValueError("成长确认内容无效")
            proposal["names"] = [
                lib.definitions[key].name for key in proposal["definitions"]
            ]
            proposal["confirmed"] = False
        # Drop computed roll caches; next refresh derives them from validated specifications.
        sheet.pop("rule_derived_rolls", None)
