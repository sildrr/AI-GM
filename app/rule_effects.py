"""Stable effect identities, suppression, and source-owned dependencies."""

import copy
from .rule_eval import boolean, integer
from .store import uid

KINDS = {"effect_dependencies", "dispel_suppression"}
STEPS = {"link_effects", "alter_effect"}


def all_effects(room):
    from . import dnd2024 as dnd

    for actor in dnd.actors(room):
        if not actor.get("dnd"):
            continue
        for field, kind in [("effects", "modifier"), ("rule_derived", "derived")]:
            for effect in actor["dnd"].get(field, []):
                if effect.get("id"):
                    yield kind, effect, actor
        if actor["dnd"].get("rule_form"):
            yield "form", actor["dnd"]["rule_form"], actor
        if actor.get("summon"):
            yield "entity", actor["summon"], actor
    for field in ("zones", "tasks", "perceptions", "objects"):
        for effect in room.get("rule_runtime", {}).get(field, []):
            yield field, effect, None


def find(room, identifier):
    result = next((v for v in all_effects(room) if v[1]["id"] == identifier), None)
    if not result:
        raise ValueError("效果实例不存在或已结束")
    return result


def end(room, identifier):
    from .rule_entities import end_form, dismiss

    kind, effect, actor = find(room, identifier)
    if kind == "form":
        end_form(room, actor)
    elif kind == "entity":
        dismiss(room, actor["id"])
    elif kind == "modifier":
        actor["dnd"]["effects"].remove(effect)
        if effect.get("type") == "rule_condition":
            from .rule_conditions import removed

            removed(room, actor, effect)
        elif effect.get("type") == "rule_ongoing" and "control_stage" in effect:
            from .rule_control import removed

            removed(room, actor, effect)
        elif effect.get("type") == "rule_ongoing":
            from .rule_ongoing import removed

            removed(room, effect)
    elif kind == "derived":
        from .rule_projection import remove

        remove(actor, identifier)
    else:
        room["rule_runtime"][kind].remove(effect)
        if kind == "zones":
            from .rule_conditions import tick_bound

            tick_bound(room)


def status(spec):
    result = []
    if spec.kind == "effect_dependencies" and spec.success == "reduce_stage":
        result.append("dependency_stage_reduction")
    return result


def handle(execution, step, program, targets, target_id, results):
    spec = execution.lib.mechanics[step.spec_id]
    room = execution.room
    identifier = execution.ev(step.effect_reference, results=results)
    if step.type == "alter_effect" and spec.operation == "interrupt_cast":
        pending = execution.event
        parent = getattr(execution, "parent_reaction_event", None)
        if getattr(execution, "reaction_authorized", False) and parent and identifier == parent.get("id"):
            pending = parent
        if identifier != pending.get("id"):
            raise ValueError("只能中断当前待决施法事件")
        if not all(boolean(execution.ev(p, results=results)) for p in spec.eligibility):
            raise ValueError("此施法不能被中断")
        pending["interrupted"] = True
        pending["refund_slot"] = spec.slot_on_interrupt == "refund_to_caster"
        return dict(interrupted=True)
    kind, effect, holder = find(room, identifier)
    if step.type == "link_effects":
        dependency = dict(
            id=uid(),
            source=execution.actor["id"],
            target=holder["id"] if holder else target_id,
            effect_id=identifier,
            cast_id=execution.cast_id,
            spec=spec.model_dump(mode="json"),
            definition_id=execution.definition.id,
            library_digest=execution.lib.digest,
        )
        from .rule_library import pin

        pin(execution.lib)
        room.setdefault("rule_runtime", {}).setdefault("dependencies", []).append(
            dependency
        )
        return dict(effect_id=dependency["id"])
    from .rule_library import pinned

    original = None
    if effect.get("library_digest"):
        try:
            original = pinned(effect["library_digest"]).definitions.get(effect.get("definition_id"))
        except ValueError:
            original = None
    level = effect.get("spell_level")
    if level is None:
        choices = effect.get("choices", effect.get("choice_snapshot", {}))
        level = choices.get("slot", original.level if original and original.kind == "spell" else 0)
    execution.event["effect"] = dict(
        id=identifier,
        level=level,
        source=effect.get("source"),
        definition_id=effect.get("definition_id"),
    )
    if spec.check_program and (spec.check_required_if is None or boolean(execution.ev(spec.check_required_if))):
        from .rule_auxiliary import invoke

        recipient = holder["id"] if holder else target_id
        checked = invoke(execution, spec.check_program, [recipient], recipient, {})
        checks = [
            value
            for value in checked.values()
            if isinstance(value, dict) and "success" in value
        ]
        if not checks:
            raise ValueError("解除检定程序必须返回检定结果")
        if not checks[-1]["success"]:
            return dict(effect_id=identifier, applied=False, check=checks[-1])
    if not all(boolean(execution.ev(p, holder, results)) for p in spec.eligibility):
        raise ValueError("效果不满足解除条件")
    if spec.operation == "end_effect":
        end(room, identifier)
    elif spec.operation in {"suppress_effect", "resume_effect"}:
        if kind in {"form", "entity"}:
            raise ValueError("此实体／形态只能结束，尚不支持压制后恢复")
        if spec.operation == "suppress_effect":
            effect["suppressed"] = True
            effect["suppressed_at"] = room.get("elapsed_hours", 0)
            effect["suppressed_clock"] = spec.suppressed_clock
        else:
            if effect.get("suppressed_clock") == "pauses":
                paused = max(
                    0,
                    room.get("elapsed_hours", 0)
                    - effect.get("suppressed_at", room.get("elapsed_hours", 0)),
                )
                for clock in ("expires_hours", "round_expires_hours"):
                    if effect.get(clock) is not None:
                        effect[clock] += paused
            effect["suppressed"] = False
        if kind == "derived":
            from . import dnd2024 as dnd

            dnd.refresh(holder)
    return dict(effect_id=identifier, operation=spec.operation)


def tick(room, event_name=None, actor_id=None):
    from . import dnd2024 as dnd
    from .rule_mechanics import Dependencies
    from .rule_runtime import Execution
    from .rule_library import pinned

    for link in list(room.get("rule_runtime", {}).get("dependencies", [])):
        try:
            kind, effect, holder = find(room, link["effect_id"])
        except ValueError:
            room["rule_runtime"]["dependencies"].remove(link)
            continue
        source = next((a for a in dnd.actors(room) if a["id"] == link["source"]), None)
        target = next((a for a in dnd.actors(room) if a["id"] == link["target"]), None)
        spec = Dependencies.model_validate(link["spec"])
        lib = pinned(link["library_digest"])
        ex = (
            Execution(
                room,
                source or target,
                lib.definitions[link["definition_id"]],
                {},
                lib,
                event=dict(target_id=target["id"] if target else None),
            )
            if source or target
            else None
        )
        invalid = []
        for relation in spec.links:
            valid = (
                source is not None
                if relation.relationship == "source_actor"
                else (
                    target is not None
                    if relation.relationship == "target_actor"
                    else (
                        bool(source and source["dnd"].get("concentration"))
                        if relation.relationship == "concentration"
                        else True
                    )
                )
            )
            if relation.predicate is not None:
                valid = valid and bool(
                    ex and boolean(ex.ev(relation.predicate, target))
                )
            if not valid:
                invalid.append(relation.on_invalid)
        if "end" in invalid:
            end(room, link["effect_id"])
            continue
        owned = effect.setdefault("suppressed_by", [])
        if "suppress" in invalid:
            if link["id"] not in owned:
                owned.append(link["id"])
        elif link["id"] in owned:
            owned.remove(link["id"])
        when = {
            "target_turn_start": ("turn_start", link["target"]),
            "target_turn_end": ("turn_end", link["target"]),
            "source_turn_end": ("turn_end", link["source"]),
        }.get(spec.repeat_save)
        invalid_save = "repeat_save" in invalid
        newly_invalid = invalid_save and not link.get("invalid_save_seen", False)
        link["invalid_save_seen"] = invalid_save
        stamp = [event_name, actor_id, (room.get("combat") or {}).get("serial", 0)]
        scheduled = when == (event_name, actor_id) and link.get("last_save") != stamp
        if target and source and (scheduled or newly_invalid):
            link["last_save"] = stamp
            if not spec.save_ability or spec.save_dc is None:
                raise ValueError("依附效果缺少重复豁免配置")
            result = dnd.d20(
                target, spec.save_ability, "save", dc=integer(ex.ev(spec.save_dc))
            )
            if result["success"] and spec.success == "end":
                end(room, link["effect_id"])


def public(room, member=None):
    from .dnd2024 import actors

    return [
        dict(
            id=e["id"],
            kind=kind,
            source=e.get("source"),
            target=actor["id"] if actor else e.get("target"),
            definition_id=e.get("definition_id"),
            suppressed=bool(e.get("suppressed") or e.get("suppressed_by")),
        )
        for kind, e, actor in all_effects(room)
        if kind != "perceptions"
        or e["spec"]["audience"] == "public"
        or (
            member == room["host"]
            if e["spec"]["audience"] == "gm"
            else any(
                a["id"] == e["source"] and (a.get("owner") or room["host"]) == member
                for a in actors(room)
            )
        )
    ]


def programs_to_skip(lib, definition):
    return {
        m.check_program
        for m in lib.pack.mechanics
        if m.kind == "dispel_suppression"
        and definition.id in m.applies_to
        and m.check_program
    }
