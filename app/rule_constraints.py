"""Source-owned combat restrictions shared by native and template execution."""

import copy
from .store import uid


def install(execution, step, program, recipient):
    from .rule_entities import expiration
    from .rule_library import pin

    if program.duration.kind == "instant" or program.stacking is None:
        raise ValueError("战斗限制必须声明持续时间及叠加组")
    effects = recipient["dnd"]["effects"]
    if step.restriction == "weapon_magic_bonus":
        weapon_id = execution.ev(step.weapon_id, recipient)
        if recipient["dnd"].get("inventory_version") == 1:
            from . import inventory
            item = inventory.find(recipient, weapon_id)
            slots = recipient["dnd"].get("equipment_slots", {})
            if weapon_id not in slots.values():
                raise ValueError("目标未持握指定武器实例")
            definition = inventory.definition(execution.room, item["definition_id"])
            if definition.get("kind") != "weapon":
                raise ValueError("魔化武器必须选择武器实例")
            weapon_id = definition.get("weapon_id", item["definition_id"])
            matching = [key for key in slots.values()
                        if inventory.definition(execution.room, inventory.find(recipient, key)["definition_id"]).get("weapon_id", inventory.find(recipient, key)["definition_id"]) == weapon_id]
            if len(matching) != 1:
                raise ValueError("同类武器实例不唯一，无法安全施放魔化武器")
        elif weapon_id == "unarmed" or weapon_id not in recipient["dnd"].get("weapons", []):
            raise ValueError("目标未持有指定武器")
        from . import dnd_catalog as cat
        if cat.WEAPONS.get(weapon_id, {}).get("magic_bonus", 0):
            raise ValueError("魔化武器不能重复附加魔法武器加值")
    # Reapplying one source refreshes its duration; different sources are kept
    # separately for expiration but the same spell's restriction never stacks.
    effects[:] = [effect for effect in effects if not (
        effect.get("type") == "rule_constraint"
        and effect.get("source") == execution.actor["id"]
        and effect.get("group") == program.stacking.group
        and effect["constraint"]["restriction"] == step.restriction
    )]
    state = dict(
        id=uid(), type="rule_constraint", source=execution.actor["id"], target=recipient["id"],
        definition_id=execution.definition.id, library_digest=execution.lib.digest,
        cast_id=execution.cast_id, constraint=step.model_dump(mode="json"),
        group=program.stacking.group, uses_remaining=step.uses,
        choices=copy.deepcopy(execution.choices),
    )
    if step.repeat_save is not None:
        state["repeat_save"] = step.repeat_save.model_dump(mode="json")
    state.update(expiration(execution, program.duration))
    effects.append(state)
    pin(execution.lib)
    from . import dnd2024 as dnd
    dnd.refresh(recipient)
    return dict(effect_id=state["id"], restriction=step.restriction)


def tick(room, event_name, actor_id):
    from . import dnd2024 as dnd
    from .rule_eval import evaluate, integer
    from .rule_library import pinned
    from pydantic import TypeAdapter
    from .rule_contract import Expression
    from .rule_runtime import context
    from .rule_effects import end

    target = dnd.actor(room, actor_id)
    for state in list(target["dnd"].get("effects", [])):
        save = state.get("repeat_save")
        if state.get("type") != "rule_constraint" or not save:
            continue
        if save["at"] != event_name.replace("turn_", "target_turn_"):
            continue
        stamp = [room.get("combat", {}).get("encounter_id"), room.get("combat", {}).get("serial"), event_name, actor_id]
        if state.get("last_repeat_save") == stamp:
            continue
        source = next((a for a in dnd.actors(room) if a["id"] == state["source"]), target)
        lib = pinned(state["library_digest"])
        dc_expression = TypeAdapter(Expression).validate_python(save["dc"])
        dc = integer(evaluate(dc_expression, context(room, source, target=target, choices=state.get("choices", {}))))
        state["last_repeat_save"] = stamp
        result = dnd.d20(target, save["ability"], "save", dc=dc, spell=True, spell_source=source["id"])
        if result["success"] and save.get("end_on_success", True):
            end(room, state["id"])


def weapon_bonus(c, weapon_id):
    from .rule_contract_v2 import CombatConstraint
    from .rule_context import current_room
    from .rule_eval import evaluate, integer
    from .rule_runtime import context

    result = 0
    for state in active(c, "weapon_magic_bonus"):
        from .rule_lifetime import due
        room = current_room.get()
        if room is not None and due(room, copy.deepcopy(state)):
            continue
        constraint = CombatConstraint.model_validate(state["constraint"])
        ctx = context(room or {}, c, choices=state.get("choices", {}))
        selected = evaluate(constraint.weapon_id, ctx)
        if room is not None and c["dnd"].get("inventory_version") == 1:
            from . import inventory
            item = next((i for i in inventory.items(c) if i["id"] == selected), None)
            if not item or selected not in c["dnd"].get("equipment_slots", {}).values():
                continue
            definition = inventory.definition(room, item["definition_id"])
            selected = definition.get("weapon_id", item["definition_id"])
            matching = [key for key in c["dnd"].get("equipment_slots", {}).values()
                        if inventory.definition(room, inventory.find(c, key)["definition_id"]).get("weapon_id") == selected]
            if len(matching) != 1:
                continue
        if selected == weapon_id:
            bonus = integer(evaluate(constraint.bonus, ctx), 1, 3)
            result = max(result, bonus)
    return result


def active(c, restriction):
    groups = {}
    for state in c["dnd"].get("effects", []):
        if (state.get("type") != "rule_constraint" or state.get("suppressed")
                or state.get("suppressed_by") or state.get("uses_remaining") == 0
                or state["constraint"]["restriction"] != restriction):
            continue
        required = state["constraint"].get("required_condition")
        if required and not any(
                grant.get("type") == "rule_condition" and grant.get("condition") == required
                and grant.get("cast_id") == state["cast_id"]
                and grant.get("definition_id") == state["definition_id"]
                and grant.get("source") == state["source"]
                and not grant.get("suppressed") and not grant.get("suppressed_by")
                and not grant.get("stack_suppressed")
                for grant in c["dnd"]["effects"]):
            continue
        groups[state["group"]] = state
    return list(groups.values())


def blocked(c, restriction):
    return bool(active(c, restriction))


def incoming_attack_disadvantage(target, attacker):
    from .creature_types import category
    from .rule_context import current_room
    from .rule_lifetime import due

    room = current_room.get()
    return any(category(attacker) in state["constraint"].get("creature_types", [])
               and (room is None or not due(room, copy.deepcopy(state)))
               for state in active(target, "incoming_attack_disadvantage"))


def condition_immune_by_attacker(target, attacker, condition):
    from .creature_types import category
    from .rule_context import current_room
    from .rule_lifetime import due
    import copy
    room = current_room.get()
    return any(condition in state["constraint"].get("condition_types", [])
               and category(attacker) in state["constraint"].get("creature_types", [])
               and (room is None or not due(room, copy.deepcopy(state)))
               for state in active(target, "condition_immunity_by_attacker"))


def spell_immune(c, identifier):
    return bool(identifier and any(identifier in state["constraint"]["spell_ids"]
                                  for state in active(c, "spell_damage_immunity")))


def resistant(c, damage_type):
    if any(damage_type in state["constraint"].get("damage_types", [])
           for state in active(c, "damage_resistance")):
        return True
    from . import dnd2024 as dnd
    from .rule_context import current_room
    from .rule_library import pinned
    from .rule_ongoing import live
    from .rule_runtime import context
    from .rule_eval import evaluate, boolean

    room = current_room.get()
    groups = {}
    for state in c["dnd"].get("effects", []):
        if (state.get("type") != "rule_ongoing" or state.get("suppressed")
                or state.get("suppressed_by") or room is not None and not live(room, state)):
            continue
        groups[state["definition_id"]] = state
    for state in groups.values():
        spec = pinned(state["library_digest"]).mechanics[state["spec_id"]]
        if not spec.resistances:
            continue
        source = dnd.actor(room, state["source"]) if room is not None else c
        ctx = context(room or {}, source, target=c, choices=state.get("choices", {}))
        if any(damage_type in grant.damage_types and all(boolean(evaluate(p, ctx)) for p in grant.conditions)
               for grant in spec.resistances):
            return True
    return False


def blurred_attack(room, attacker, target):
    """Blur affects attacks unless this attacker can perceive via a special sense."""
    if not active(target, "blurred_attacks"):
        return False
    if room is not None:
        from .rule_world import perceives_with

        if perceives_with(room, attacker["id"], target["id"], {"blindsight", "truesight"}):
            return False
    return True


def penalty(c, restriction):
    from . import rules

    amount = 0
    for state in active(c, restriction):
        amount += rules.roll("d" + str(state["constraint"]["dice_sides"]))["total"]
        for overlapping in list(c["dnd"]["effects"]):
            if (overlapping.get("type") == "rule_constraint" and overlapping.get("group") == state["group"]
                    and overlapping["constraint"]["restriction"] == restriction
                    and not overlapping.get("suppressed") and not overlapping.get("suppressed_by")
                    and overlapping.get("uses_remaining") is not None):
                overlapping["uses_remaining"] -= 1
                if overlapping["uses_remaining"] == 0:
                    c["dnd"]["effects"].remove(overlapping)
    return amount


def validate(room, c):
    from . import dnd2024 as dnd
    from .rule_state_validation import trusted
    from .rule_entities import validate_instance
    from .rule_contract_v2 import CombatConstraint
    from .rule_contract import walk_steps

    ids = {actor["id"] for actor in dnd.actors(room)}
    seen = set()
    for state in c["dnd"].get("effects", []):
        if state.get("type") != "rule_constraint":
            continue
        validate_instance(state)
        lib = trusted(state["library_digest"])
        definition = lib.require(state["definition_id"])
        step = CombatConstraint.model_validate(state["constraint"])
        if step.restriction == "weapon_magic_bonus":
            from .rule_contract_v2 import validate_selections
            from .rule_protocol import Selection
            choices = state.get("choices")
            if not isinstance(choices, dict) or set(choices) != {"weapon", "slot"}:
                raise ValueError("魔化武器选择记录无效")
            validate_selections(definition, "use", [
                Selection.model_validate(dict(id="weapon", value=dict(kind="text", value=choices["weapon"]))),
                Selection.model_validate(dict(id="slot", value=dict(kind="integer", value=choices["slot"]))),
            ])
        programs = [program for program in definition.programs if any(item == step for item in walk_steps(program.steps))]
        if (not programs or state["id"] in seen or state["target"] != c["id"] or state["source"] not in ids
                or not any(program.stacking and program.stacking.group == state["group"]
                           and program.duration.model_dump(mode="json") == state["duration"] for program in programs)
                or (step.uses is None and state.get("uses_remaining") is not None)
                or (step.uses is not None and (type(state.get("uses_remaining")) is not int
                    or not 1 <= state["uses_remaining"] <= step.uses))):
            raise ValueError("战斗限制与固定规则版本不匹配")
        seen.add(state["id"])
