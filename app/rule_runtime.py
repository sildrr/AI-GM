"""Atomic data-driven execution of compiled 0.2 rules against the existing game.

Only registered capabilities are executable. Unsupported instructions are rejected
at load/preflight; no effect is silently skipped. No client supplies code or rules.
"""

import copy
import hashlib
import json
import secrets
from contextvars import ContextVar
from .rule_eval import evaluate, integer, number, boolean
from .rule_library import library as default_library
from . import rule_contract as core, rule_contract_v2 as spec, rules
from .rule_context import room_scope, current_room

_hook_depth = ContextVar("rule_hook_depth", default=0)
active_library = ContextVar("active_rule_library", default=None)


def library():
    return active_library.get() or default_library()


def actor_view(c, room=None):
    from . import dnd2024 as dnd
    from .character_loadout import ready_spells
    from .creature_types import category

    s = c["dnd"]
    grounded = not bool(s.get("psi_air"))
    if room and (room.get("combat") or {}).get("map") and c["id"] in room["combat"].get("positions", {}):
        from . import battlefield as grid
        from .psionic_powers import elevation

        grounded = abs(elevation(room, c) - grid.elevation(room["combat"]["map"], room["combat"]["positions"][c["id"]])) < 0.01
    current_speed = s.get("effective_speed", s.get("speed", 30))
    if room:
        from .psionic_powers import flight_speed
        current_speed = max(current_speed, flight_speed(room, c))
    return dict(
        id=c["id"],
        name=c["name"],
        hp=c["hp"],
        max_hp=c["max_hp"],
        ac=c["ac"],
        dex_mod=dnd.modifier(s["abilities"]["dex"]),
        con_mod=dnd.modifier(s["abilities"]["con"]),
        level=s["level"],
        hit_die=s["hit_die"],
        detailed_rules=bool(s.get("detailed_rules")),
        grapple_sources=[
            e["source"]
            for e in s.get("effects", [])
            if e.get("type") == "grapple" and "grappled" in c["conditions"]
        ],
        grappled_targets=__import__(
            "app.combat_styles", fromlist=["grappled_targets"]
        ).grappled_targets(c),
        class_id=s["class_id"],
        subclass=s.get("subclass"),
        class_levels={
            key: (s["level"] if key == s["class_id"] else 0) for key in dnd.cat.CLASSES
        },
        abilities=s["abilities"],
        modifiers={k: dnd.modifier(v) for k, v in s["abilities"].items()},
        proficiency=s["proficiency"],
        spell_dc=s.get("spell_dc"),
        spell_attack=s.get("spell_attack"),
        spellcasting=dict(
            slot_table=s["slots"],
            modifier=(
                dnd.modifier(s["abilities"][s["spellcasting"]])
                if s.get("spellcasting")
                else 0
            ),
        ),
        speed=dict(current=s.get("effective_speed", s.get("speed", 30)), maximum=current_speed),
        conditions=c["conditions"],
        arcane_recovery_window=bool(s.get("arcane_recovery_window")),
        armor=s["armor"],
        shield=bool(s.get("shield")),
        grants=list(s.get("rule_grants", [])),
        prepared=[*s["prepared"], *sorted(ready_spells(s) - set(s["prepared"]))],
        weapons=list(s.get("weapons", [])),
        skills=list(s.get("skills", [])),
        saves=list(s.get("saves", [])),
        mobile=c["hp"] > 0 and not set(c["conditions"]) & dnd.INCAP,
        dead=s["death"]["dead"],
        npc=bool(s.get("npc")),
        creature_type=category(c),
        grounded=grounded,
    )


def entitled(c, definition, lib=None):
    lib = lib or library()
    s = c["dnd"]
    if definition.id in getattr(lib, "grant_managed", set()):
        return definition.id in s.get("rule_grants", [])
    if definition.id in s.get("rule_grants", []):
        return True
    form = s.get("rule_form")
    if (
        form
        and definition.id != form["definition_id"]
        and definition.kind in {"feature", "feat", "subclass"}
        and "features" not in form["spec"]["retain"]
    ):
        return False
    if definition.kind == "action":
        from .rule_ongoing import owned

        for key in definition.mechanic_ids:
            spec = lib.mechanics[key]
            if spec.kind == "ongoing_effects" and spec.continuation_action == definition.id:
                return bool(owned(c, spec))
            if spec.kind == "persistent_zones" and spec.escape and spec.escape.action_id == definition.id:
                from .rule_world import bound_conditions

                return bool(bound_conditions(c, spec))
        return True
    if s.get("npc"):
        return definition.id in s.get("rule_grants", [])
    if definition.kind == "feature":
        if any(
            lib.mechanics[k].kind == "battle_maneuver"
            and lib.mechanics[k].operation == "maneuver"
            for k in definition.mechanic_ids
        ):
            if not all(
                lib.mechanics[k].maneuver
                in s.get("battle_master", {}).get("maneuvers", [])
                for k in definition.mechanic_ids
                if lib.mechanics[k].kind == "battle_maneuver"
                and lib.mechanics[k].operation == "maneuver"
            ):
                return False
        return (
            (not definition.class_id or definition.class_id == s["class_id"])
            and s["level"] >= definition.minimum_class_level
            and (
                not definition.subclass_id
                or definition.subclass_id == s.get("subclass")
            )
        )
    if definition.kind == "spell":
        from .character_loadout import always_ready_spells, ready_spells

        ready = ready_spells(s)
        spell_ids = {key.split(":", 1)[-1] for key in definition.provenance.content_ids}
        return bool(spell_ids & ready or spell_ids & always_ready_spells(s))
    if definition.kind == "feat":
        return bool(
            set(definition.provenance.content_ids)
            & {v.get("entry_id") for v in s.get("rule_selections", {}).values()}
        )
    if definition.kind == "subclass":
        return any(
            key.split(":", 1)[-1] == s.get("subclass")
            for key in definition.provenance.content_ids
        )
    return definition.kind == "action"


def context(room, c, *, target=None, choices=None, event=None, results=None):
    return dict(
        actor=actor_view(c, room),
        target=actor_view(target or c, room),
        choice=choices or {},
        event=event or {},
        roll=results or {},
        instance=dict(bindings=results or {}),
        world=dict(clock=dict(seconds=room.get("elapsed_hours", 0) * 3600)),
        resource={},
    )


def counter_info(room, c, resource_id, lib=None):
    lib = lib or library()
    resource = lib.resources[resource_id]
    binding = lib.resource_bindings[resource_id]
    if binding["kind"] != "counter":
        raise ValueError("该资源不是计数池")
    top = integer(evaluate(resource.maximum, context(room, c)), 0, 1000)
    key = binding["key"]
    s = c["dnd"]
    old_top = s.get("ability_resource_max", {}).get(key, top)
    left = s["resources"].get(key, top) + max(0, top - old_top)
    return key, min(top, max(0, left)), top


def owned_resource(c, key, lib=None):
    lib = lib or library()
    for identifier, b in lib.resource_bindings.items():
        if b.get("key") != key:
            continue
        if any(
            entitled(c, d, lib)
            and (
                any(
                    cost.resource_id == identifier
                    for p in d.programs
                    for cost in p.costs
                )
                or any(
                    getattr(lib.mechanics[m], "recharge_id", None) == identifier
                    or (
                        lib.mechanics[m].kind == "battle_maneuver"
                        and lib.mechanics[m].pool == identifier
                    )
                    or (
                        lib.mechanics[m].kind == "battle_maneuver"
                        and lib.mechanics[m].operation
                        in {"know_your_enemy", "reset_know_your_enemy"}
                        and identifier == "battle.knowledge"
                    )
                    for m in d.mechanic_ids
                )
            )
            for d in lib.pack.definitions
        ):
            return identifier
    return None


def sync_resources(room, c, lib=None):
    lib = lib or library()
    for identifier, b in lib.resource_bindings.items():
        if b["kind"] != "counter" or not owned_resource(c, b["key"], lib):
            continue
        key, left, top = counter_info(room, c, identifier, lib)
        c["dnd"]["resources"][key] = left
        c["dnd"].setdefault("ability_resource_max", {})[key] = top


def recover(room, c, kind, lib=None):
    from . import dnd2024 as dnd

    lib = lib or library()
    sync_resources(room, c, lib)
    epochs = c["dnd"].setdefault("rule_rest_epochs", {})
    epochs["short_rest"] = epochs.get("short_rest", 0) + 1
    if kind == "long":
        epochs["long_rest"] = epochs.get("long_rest", 0) + 1
    for identifier, binding in lib.resource_bindings.items():
        if binding["kind"] != "counter" or not owned_resource(c, binding["key"], lib):
            continue
        key, left, top = counter_info(room, c, identifier, lib)
        for recovery in lib.resources[identifier].recoveries:
            if recovery.event != kind + "_rest":
                continue
            if recovery.mode == "fill":
                left = top
            elif recovery.mode == "add":
                left = min(
                    top, left + integer(evaluate(recovery.amount, context(room, c)))
                )
            else:
                left = min(
                    top,
                    left
                    + rules.roll(f"{recovery.dice_count}d{recovery.dice_sides}")[
                        "total"
                    ],
                )
        c["dnd"]["resources"][key] = left

    from . import rule_auxiliary

    rule_auxiliary.expire(room, "rest_finished", c["id"])
    from .rule_effects import end

    for holder in dnd.actors(room):
        for effect in list(holder["dnd"]["effects"]):
            if effect.get("source") == c["id"] and effect.get("ends_on_rest") in {
                kind,
                "any",
            }:
                end(room, effect["id"])
    dispatch_event(room, c, "rest_finished", dict(rest_kind=kind), lib=lib)


def _merge(original, updated):
    """Commit while preserving existing actor/budget references used by callers."""
    if isinstance(original, dict) and isinstance(updated, dict):
        for key in list(original):
            if key not in updated:
                del original[key]
        for key, value in updated.items():
            if (
                key in original
                and isinstance(original[key], dict)
                and isinstance(value, dict)
            ):
                _merge(original[key], value)
            elif (
                key in original
                and isinstance(original[key], list)
                and isinstance(value, list)
            ):
                old = original[key]
                if len(old) == len(value) and all(
                    isinstance(a, dict)
                    and isinstance(b, dict)
                    and a.get("id") == b.get("id")
                    for a, b in zip(old, value)
                ):
                    for a, b in zip(old, value):
                        _merge(a, b)
                else:
                    old[:] = copy.deepcopy(value)
            else:
                original[key] = copy.deepcopy(value)


class Execution:
    def __init__(self, room, c, definition, choices, lib, *, event=None, ignore_material_components=False):
        self.room = room
        self.actor = c
        self.definition = definition
        self.choices = {p.id: p.default for p in definition.parameters if p.default is not None} | choices
        for parameter in definition.parameters:
            if parameter.kind == "actor_options" and parameter.id not in self.choices and parameter.fallback_option_parameter in self.choices:
                self.choices[parameter.id] = {
                    actor_id: self.choices[parameter.fallback_option_parameter]
                    for actor_id in self.choices.get(parameter.recipient_parameter, [])
                }
        self.lib = lib
        self.ignore_material_components = ignore_material_components
        self.is_event = event is not None
        self.event = event if event is not None else {}
        self.trace = []
        self.effects = []
        self.healed_others = False
        self._installed_groups = set()
        self._shared_rolls = {}
        self.cast_id = self.event.get("cast_id") or "cast:" + secrets.token_hex(8)
        self.event.setdefault("cast_id", self.cast_id)
        self.event.setdefault("id", self.cast_id)
        self.event.setdefault("slot_level", 0)
        self.event.setdefault("source_kind", definition.kind)
        self.event.setdefault("spell_id", definition.id if definition.kind == "spell" else "")
        if definition.kind == "spell":
            self.event.setdefault("cast_has_components", any((definition.components.verbal,
                definition.components.somatic, definition.components.material)))
        self.event.setdefault("school", getattr(definition, "school", ""))
        self.event.setdefault(
            "wizard_spell", "wizard" in getattr(definition, "classes", [])
        )
        self.event.setdefault("channel_divinity", "channel_divinity" in definition.tags)

    def ctx(self, target=None, results=None):
        value = context(
            self.room,
            self.actor,
            target=target or self.event_target(),
            choices=self.choices,
            event=self.event,
            results=results,
        )
        parent = getattr(self, "parent_casting", None)
        if parent and self.definition.kind == "spell" and self.definition.level == 0:
            if parent.cantrip_scaling == "none":
                value["actor"]["level"] = 1
            elif parent.cantrip_scaling == "class_level":
                value["actor"]["level"] = max(
                    (
                        value["actor"]["class_levels"].get(k, 0)
                        for k in parent.classes or [self.actor["dnd"]["class_id"]]
                    ),
                    default=1,
                )
        return value

    def origin_actor_id(self):
        parent = getattr(self, "parent_casting", None)
        if parent and parent.overrides.origin_actor is not None:
            from . import dnd2024 as dnd

            key = self.ev(parent.overrides.origin_actor)
            dnd.actor(self.room, key)
            return key
        return self.actor["id"]

    def event_target(self):
        from . import dnd2024 as dnd

        key = self.event.get("target_id")
        return dnd.actor(self.room, key) if key else self.actor

    def entry_programs(self, trigger_id):
        from .rule_auxiliary import programs_to_skip

        auxiliary_programs = programs_to_skip(self.lib, self.definition)
        from . import rule_actions, rule_workflows, rule_effects

        auxiliary_programs |= rule_actions.programs_to_skip(
            self.lib, self.definition
        ) | rule_workflows.skipped_programs(self.lib, self.definition)
        auxiliary_programs |= rule_effects.programs_to_skip(self.lib, self.definition)
        resumes = {
            m.resume_program
            for m in self.lib.pack.mechanics
            if m.kind == "decision_windows" and self.definition.id in m.applies_to
        }
        callbacks = {
            cb.program
            for m in self.lib.pack.mechanics
            if self.definition.id in m.applies_to
            for cb in m.callbacks
        }
        return [
            p
            for p in self.definition.programs
            if p.trigger == trigger_id
            and p.id not in resumes | callbacks | auxiliary_programs
        ]

    def ev(self, node, target=None, results=None):
        return evaluate(node, self.ctx(target, results))

    def target_ids(self, program):
        from . import dnd2024 as dnd, tactical, battlefield as grid

        t = program.target
        origin_id = self.origin_actor_id()
        if t.entity == "self":
            selected = [self.actor["id"]]
        elif t.entity == "creature":
            if t.selection == "all_eligible":
                original_choices = self.choices
                selected = []
                for candidate in dnd.actors(self.room):
                    try:
                        self.choices = dict(
                            original_choices, auto_candidate=[candidate["id"]]
                        )
                        single = program.model_copy(
                            update=dict(
                                target=t.model_copy(
                                    update=dict(
                                        selection="choose",
                                        parameter="auto_candidate",
                                        minimum=1,
                                        maximum=core.Constant(type="constant", value=1),
                                    )
                                )
                            )
                        )
                        self.target_ids(single)
                        selected.append(candidate["id"])
                    except ValueError:
                        pass
                    finally:
                        self.choices = original_choices
            else:
                selected = list(self.choices[t.parameter])
        elif t.entity == "area":
            from .rule_targeting import area_targets

            selected = area_targets(self, t)
        else:
            raise ValueError("目标类型尚未适配")
        if len(selected) != len(set(selected)):
            raise ValueError("目标不能重复")
        maximum = integer(self.ev(t.maximum))
        parent = getattr(self, "parent_casting", None)
        if parent and parent.overrides.target_count_bonus is not None:
            maximum += integer(self.ev(parent.overrides.target_count_bonus))
        if not t.minimum <= len(selected) <= maximum:
            raise ValueError("目标数量不符合模板")
        for key in selected:
            target = dnd.actor(self.room, key)
            view = actor_view(target)
            state = (
                "dead" if view["dead"] else "zero_hp" if target["hp"] == 0 else "alive"
            )
            if state not in t.life_states:
                raise ValueError("目标生命状态不合法")
            same = tactical.team(self.room, key) == tactical.team(
                self.room, self.actor["id"]
            )
            if (
                t.relation == "other"
                and key == self.actor["id"]
                or t.relation == "self"
                and key != self.actor["id"]
                or t.relation == "ally"
                and not same
                or t.relation == "enemy"
                and same
            ):
                raise ValueError("目标阵营或身份不合法")
            if (
                dnd.active(self.room)
                and tactical.enabled(self.room)
                and t.entity != "area"
            ):
                if t.range_ft is not None and tactical.distance(
                    self.room, origin_id, key
                ) > self.ev(t.range_ft) * (
                    number(self.ev(parent.overrides.range_multiplier))
                    if parent and parent.overrides.range_multiplier is not None
                    else 1
                ):
                    raise ValueError("目标超过能力范围")
                from .rule_world import line_of_effect

                if t.requires_line_of_effect and not line_of_effect(
                    self.room,
                    self.room["combat"]["positions"][origin_id],
                    self.room["combat"]["positions"][key],
                ):
                    raise ValueError("目标被地形阻挡")
            elif not dnd.active(self.room) and key not in getattr(self, "callback_targets", set()) and key not in {
                a["id"] for a in self.room["characters"]
            }:
                raise ValueError("非战斗仅允许选择同行队伍")
            if (
                t.requires_sight
                and dnd.active(self.room)
                and tactical.enabled(self.room)
                and not tactical.can_see(self.room, origin_id, key)
            ):
                raise ValueError("角色无法看见该目标")
            if (
                t.requires_sight
                and not tactical.enabled(self.room)
                and key != self.actor["id"]
                and not tactical.can_see(self.room, origin_id, key)
            ):
                raise ValueError("角色无法看见该目标")
            if not all(boolean(self.ev(p, target)) for p in t.predicates):
                raise ValueError("目标不满足条件")
        return selected

    def preflight(self, trigger_id):
        from . import dnd2024 as dnd, tactical

        if not entitled(self.actor, self.definition, self.lib):
            raise ValueError("角色尚未获得或准备此规则")
        from .rule_ongoing import preflight as ongoing_preflight

        ongoing_preflight(self)
        from .rule_world import preflight as world_preflight

        world_preflight(self)
        if (
            self.actor["hp"] <= 0
            or self.actor["dnd"]["death"]["dead"]
            or set(self.actor["conditions"]) & dnd.INCAP
        ):
            raise ValueError("角色失能，不能使用")
        binding = self.lib.bindings[self.definition.id]
        if (self.definition.kind == "spell" and self.definition.reactions
                and not getattr(self, "reaction_authorized", False)):
            raise ValueError("反应法术必须由合法触发事件施放")
        if self.definition.kind == "spell" and not getattr(
            self, "readied_release", False
        ):
            from .rule_entities import check_cast

            parent = getattr(self, "parent_casting", None)
            check_cast(
                self.actor,
                self.definition.components.verbal
                and not (parent and parent.overrides.ignore_verbal),
                somatic=bool(self.definition.reactions) and self.definition.components.somatic
                and not (parent and parent.overrides.ignore_somatic),
            )
            if not self.actor["dnd"].get("spellcasting"):
                raise ValueError("角色没有此施法能力")
            if self.definition.casting_seconds > 6 and not any(
                self.lib.mechanics[k].kind == "long_workflows"
                for k in self.definition.mechanic_ids
            ):
                raise ValueError("长时间施法需要工作流执行器")
            if (
                self.definition.components.verbal
                and not (
                    getattr(self, "parent_casting", None)
                    and self.parent_casting.overrides.ignore_verbal
                )
                and any(
                    e.get("type") == "silence" for e in self.actor["dnd"]["effects"]
                )
            ):
                raise ValueError("无法满足言语成分")
        if binding.get("combat_only") and not dnd.active(self.room):
            raise ValueError("仅能在战斗回合中使用")
        if binding.get("out_of_combat") and dnd.active(self.room):
            raise ValueError("仅能在战斗外使用")
        if dnd.active(self.room):
            if self.room["combat"].get("reaction"):
                raise ValueError("请先处理借机攻击反应")
            if (
                tactical.current(self.room) != self.actor["id"]
                and not getattr(self, "readied_release", False)
                and not getattr(self, "reaction_authorized", False)
                and not (
                    getattr(self, "parent_casting", None)
                    and self.parent_casting.overrides.action
                    in {"reaction", "as_part_of_parent"}
                )
            ):
                raise ValueError("尚未轮到该角色")
        if not all(boolean(self.ev(p)) for p in self.definition.conditions):
            raise ValueError("角色不满足使用条件")
        trigger = next(
            (t for t in self.definition.triggers if t.id == trigger_id), None
        )
        if not trigger or trigger.event != "activate":
            raise ValueError("事件触发器只能由服务器派发")
        if not all(boolean(self.ev(p)) for p in trigger.conditions):
            raise ValueError("不满足触发条件")
        self._check_limit(trigger, False)
        self.plans = []
        # Validate every target and all costs against a private planning state.
        trial = copy.deepcopy(self.room)
        trial_actor = dnd.actor(trial, self.actor["id"])
        for program in self.entry_programs(trigger_id):
            targets = self.target_ids(program)
            if not getattr(self, "readied_release", False):
                from .rule_actions import components

                for step in program.steps:
                    if step.type == "consume_components":
                        components(self, self.lib.mechanics[step.spec_id], dry_run=True)
            if any(step.type == "rouse_control" for step in core.walk_steps(program.steps)):
                from .rule_control import rousable

                if len(targets) != 1 or not rousable(self.room, self.actor, dnd.actor(self.room, targets[0])):
                    raise ValueError("附近没有可用此动作唤醒的法术目标")
            self.plans.append((program, targets))
            from .rule_repetition import plan as repetition_plan

            for step in core.walk_steps(program.steps):
                if step.type == "push_area_objects":
                    from .rule_movement import area_objects

                    area_objects(self, program)
                if step.type == "for_each_area":
                    self.target_ids(program.model_copy(update=dict(target=step.target)))
                if step.type == "repeat":
                    repetition_plan(self, step, targets)
            self._costs(program, trial, trial_actor)
        if not self.plans:
            raise ValueError("此触发器没有执行程序")
        protected = self.choices.get("sculpt", [])
        if protected:
            from . import class_abilities

            targets = {key for _, keys in self.plans for key in keys}
            if (
                not class_abilities.has(self.actor, "Sculpt Spells")
                or getattr(self.definition, "school", None) != "evocation"
                or not any(program.target.area for program, _ in self.plans)
                or len(protected) > 1 + self.choices.get("slot", self.definition.level)
                or any(key not in targets or key == self.actor["id"]
                       or not tactical.can_see(self.room, self.actor["id"], key) for key in protected)
            ):
                raise ValueError("塑形法术的保护目标无效、不可见或数量超限")
        return self.plans

    def _check_limit(self, trigger, commit):
        if not trigger.limit:
            return
        stamp = _limit_stamp(self.room, trigger.limit, self.actor, self.event)
        if trigger.limit.key_by:
            stamp += ":" + str(
                [self.ev(p, self.event_target()) for p in trigger.limit.key_by]
            )
        key = self.definition.id + ":" + trigger.id + ":" + stamp
        marker = self.lib.bindings[self.definition.id].get("legacy_turn_marker")
        battle = self.room.get("combat") or {}
        if marker and self.actor["dnd"].get(marker) == [
            battle.get("encounter_id"),
            battle.get("serial"),
        ]:
            raise ValueError("本回合已使用该能力")
        counts = self.actor["dnd"].get("rule_limits", {})
        if counts.get(key, 0) >= trigger.limit.count:
            raise ValueError("本回合已使用该能力")
        if commit:
            self.actor["dnd"].setdefault("rule_limits", {})[key] = (
                counts.get(key, 0) + 1
            )
            if marker:
                self.actor["dnd"][marker] = [
                    battle.get("encounter_id"),
                    battle.get("serial"),
                ]

    def _costs(self, program, room, c):
        if getattr(self, "readied_release", False):
            return
        from . import dnd2024 as dnd

        from .rule_workflows import deferred

        deferred_costs = deferred(self.lib, self.definition)
        for cost in program.costs:
            if (
                not getattr(self, "pay_workflow_costs", False)
                and (program.id, cost.id) in deferred_costs
            ):
                continue
            parent = getattr(self, "parent_casting", None)
            if parent and cost.kind == "spell_slot" and not parent.overrides.spend_slot:
                continue
            if (
                parent
                and cost.kind in {"action", "bonus", "reaction"}
                and parent.overrides.action == "as_part_of_parent"
            ):
                continue
            amount = integer(self.ev(cost.amount))
            resource_id = (
                parent.slot_pool
                if parent and cost.kind == "spell_slot" and parent.slot_pool
                else cost.resource_id
            )
            binding = self.lib.resource_bindings.get(resource_id, {})
            if cost.kind == "action":
                from .eldritch_knight import replacing_cast

                if replacing_cast(c):
                    continue
            if cost.kind in {"action", "bonus", "reaction"}:
                if amount != 1:
                    raise ValueError("动作成本必须为1")
                if (
                    cost.kind == "action"
                    and dnd.active(room)
                    and "magic" not in self.definition.tags
                    and room["combat"]["budgets"][c["id"]].get("nonmagic_actions", 0)
                ):
                    self.event["forbidden_budget_tags"] = ["magic"]
                try:
                    dnd.turn_budget(
                        room,
                        c,
                        (
                            parent.overrides.action
                            if parent
                            and parent.overrides.action
                            in {"action", "bonus", "reaction"}
                            else cost.kind
                        ),
                        magic="magic" in self.definition.tags,
                        action_tag=self.definition.id.rsplit(".", 1)[-1],
                    )
                except ValueError as exc:
                    label = {"action": "动作", "bonus": "附赠动作", "reaction": "反应"}[
                        cost.kind
                    ]
                    raise ValueError(label + "资源不可用：" + str(exc)) from None
            elif cost.kind == "hit_die" and binding.get("kind") == "hit_dice":
                left = integer(c["dnd"]["hit_dice"], 0, c["dnd"]["level"])
                if amount > left:
                    raise ValueError("未消耗生命骰不足")
                c["dnd"]["hit_dice"] = left - amount
            elif binding.get("kind") == "counter":
                key, left, top = counter_info(room, c, cost.resource_id, self.lib)
                if amount > left:
                    raise ValueError("能力次数已用完，资源不足")
                c["dnd"]["resources"][key] = left - amount
                c["dnd"].setdefault("ability_resource_max", {})[key] = top
            elif binding.get("kind") == "slots":
                rank = integer(self.ev(cost.rank), 1, 9)
                slot = c["dnd"]["slots"].get(str(rank), {})
                if slot.get("remaining", 0) < amount:
                    raise ValueError("法术位不足")
                if (
                    self.definition.kind == "spell"
                    and dnd.active(room)
                    and c["dnd"].get("slot_serial") == room["combat"]["serial"]
                ):
                    raise ValueError("2024规则：同一回合最多消耗一个法术位施法")
                slot["remaining"] -= amount
                if self.definition.kind == "spell":
                    if dnd.active(room):
                        c["dnd"]["slot_serial"] = room["combat"]["serial"]
                    if not self.is_event:
                        self.event["slot_level"] = rank
            else:
                raise ValueError("尚未绑定此成本")

    @__import__(
        "app.eldritch_knight", fromlist=["spell_execution_scope"]
    ).spell_execution_scope
    def run(self, trigger_id, *, confirmed_willing_targets=()):
        from . import dnd2024 as dnd

        self.preflight(trigger_id)
        from .rule_decisions import offer, Cancelled

        for program, targets in self.plans:
            if program.target.willing:
                for key in targets:
                    recipient = dnd.actor(self.room, key)
                    if recipient["id"] == self.actor["id"] or key in confirmed_willing_targets:
                        continue
                    answer = offer(
                        self.room,
                        recipient,
                        self.definition,
                        key="willing:" + program.id + ":" + key,
                        title=self.definition.name + "：是否自愿接受？",
                    )
                    if not answer["accepted"]:
                        raise Cancelled("目标拒绝接受能力")
        trigger = next(t for t in self.definition.triggers if t.id == trigger_id)
        if (trigger.optional or trigger.window != "none") and not any(
            step.type == "open_window"
            for p, _ in self.plans
            for step in core.walk_steps(p.steps)
        ):
            from .rule_decisions import offer

            answer = offer(
                self.room,
                self.actor,
                self.definition,
                key=trigger.id,
                information=trigger.information,
                event=self.event,
            )
            if not answer["accepted"]:
                return dict(
                    definition_id=self.definition.id,
                    engine="rule-contract/0.2",
                    effects=[],
                    trace=[],
                    declined=True,
                )
        self._check_limit(trigger, True)
        for program, targets in self.plans:
            self._costs(program, self.room, self.actor)
            from .rule_ongoing import live
            failure_percent = max((
                self.lib.mechanics[state["spec_id"]].somatic_failure_percent
                for state in self.actor["dnd"].get("effects", [])
                if state.get("type") == "rule_ongoing"
                and state.get("target") == self.actor["id"]
                and live(self.room, state)
            ), default=0)
            if (failure_percent and self.definition.kind == "spell"
                    and self.definition.components.somatic):
                from . import rules

                failure_roll = rules.roll("d100")
                self.trace.append(dict(
                    step="somatic_failure_check", type="somatic_failure",
                    result=dict(percent=failure_percent, **failure_roll,
                                failed=failure_roll["total"] <= failure_percent),
                ))
                if failure_roll["total"] <= failure_percent:
                    return dict(
                        definition_id=self.definition.id,
                        definition_revision=self.definition.provenance.revision,
                        library_digest=self.lib.digest,
                        engine="rule-contract/0.2", trace=self.trace,
                        effects=self.effects, cast_id=self.cast_id,
                        cast_failed=True, failure_reason="somatic_gesture_failed",
                    )
            component_results = {}
            if self.definition.kind == "spell" and not getattr(self, "readied_release", False):
                # Attempt-time components precede interruption windows. Keep
                # their trace, and do not consume them again in the body.
                self.attempt_components = getattr(self, "attempt_components", set())
                for step in program.steps:
                    if step.type == "consume_components" and self.lib.mechanics[step.spec_id].consume_at == "attempt":
                        component_results = self.steps([step], program, targets, self.actor["id"], component_results)
                        self.attempt_components.add((program.id, step.id))
            if self.definition.kind == "spell" and not getattr(
                self, "readied_release", False
            ):
                from .common_actions import break_hide

                if self.definition.components.verbal:
                    break_hide(self.room, self.actor, "施放带言语成分的法术")
                event = dict(
                    self.event,
                    actor_id=self.actor["id"],
                    target_id=self.actor["id"],
                    spell_target_ids=targets,
                )
                parent = getattr(self, "parent_casting", None)
                if parent:
                    event["cast_has_components"] = any((
                        self.definition.components.verbal and not parent.overrides.ignore_verbal,
                        self.definition.components.somatic and not parent.overrides.ignore_somatic,
                        self.definition.components.material and not parent.overrides.ignore_material,
                    ))
                hooks = dispatch_event(
                    self.room, self.actor, "spell_declared", event, lib=self.lib
                )
                self.trace.extend(hooks["trace"])
                self.effects.extend(hooks["effects"])
                if event.get("interrupted"):
                    from .rule_conditions import activity

                    self.effects.extend(activity(self.room, self.actor, "spell_cast", cast_id=self.cast_id))
                    if event.get("refund_slot") and self.event["slot_level"]:
                        rank = str(self.event["slot_level"])
                        self.actor["dnd"]["slots"][rank]["remaining"] += 1
                        self.actor["dnd"].pop("slot_serial", None)
                    return dict(
                        definition_id=self.definition.id,
                        engine="rule-contract/0.2",
                        effects=self.effects,
                        trace=self.trace,
                        interrupted=True,
                        cast_id=self.cast_id,
                    )
            if self.definition.kind == "spell":
                for target in targets:
                    hooks = dispatch_event(self.room, self.actor, "spell_targeted", dict(
                        self.event, actor_id=self.actor["id"], target_id=target,
                    ), lib=self.lib)
                    self.effects.extend(hooks["effects"])
                    self.trace.extend(hooks["trace"])
            if program.duration.concentration:
                dnd.drop_concentration(self.room, self.actor)
                self.actor["dnd"]["concentration"] = dict(
                    spell=self.lib.bindings[self.definition.id].get(
                        "key", self.definition.id
                    ),
                    rule_runtime=True,
                    cast_id=self.cast_id,
                    remaining_rounds=None,
                )
            self.steps(
                program.steps,
                program,
                targets,
                targets[0] if targets else self.actor["id"],
                component_results,
            )
        if (
            self.lib.bindings[self.definition.id].get("op") == "feature"
            and (self.room.get("combat") or {}).get("active")
            and self.room["combat"].get("map")
        ):
            hooks = dispatch_event(
                self.room,
                self.actor,
                "feature_used",
                dict(actor_id=self.actor["id"], feature_id=self.definition.id),
                lib=self.lib,
            )
            self.effects.extend(hooks["effects"])
            self.trace.extend(hooks["trace"])
        if self.definition.kind == "spell":
            event = dict(self.event, healed_others=self.healed_others,
                         readied_release=bool(getattr(self, "readied_release", False)))
            hooks = dispatch_event(
                self.room, self.actor, "spell_cast", event, lib=self.lib
            )
            self.effects.extend(hooks["effects"])
            self.trace.extend(hooks["trace"])
            from . import class_abilities

            class_abilities.ward_on_cast(
                self.actor,
                dict(school=self.definition.school),
                self.event["slot_level"],
            )
        return dict(
            definition_id=self.definition.id,
            definition_revision=self.definition.provenance.revision,
            library_digest=self.lib.digest,
            engine="rule-contract/0.2",
            trace=self.trace,
            effects=self.effects,
            cast_id=self.cast_id,
        )

    def steps(self, steps, program, targets, target_id, results):
        from . import dnd2024 as dnd

        results = dict(results)
        for step in steps:
            if (program.id, step.id) in getattr(self, "attempt_components", set()):
                continue
            if (
                getattr(self, "readied_release", False)
                and step.type == "consume_components"
            ):
                continue
            from .rule_decisions import journal

            run = journal()
            if run:
                run.instructions += 1
                if run.instructions > run.maximum:
                    raise ValueError("单次规则步骤数量超限")
            target = dnd.actor(self.room, target_id)
            ev = lambda expression: self.ev(expression, target, results)
            from . import rule_auxiliary

            from . import rule_effects, rule_world, rule_actions, rule_workflows

            if step.type == "start_workflow":
                value = rule_workflows.start(self, step, program, target_id)
                results[step.id] = value
                self.effects.append(dict(type=step.type, **value))
            elif step.type in rule_actions.STEPS:
                value = rule_actions.handle(
                    self, step, program, targets, target_id, results
                )
                results[step.id] = value
                self.effects.append(dict(type=step.type, **value))
            elif step.type in rule_world.STEPS:
                value = rule_world.handle(
                    self, step, program, targets, target_id, results
                )
                results[step.id] = value
                self.effects.append(dict(type=step.type, **value))
            elif step.type in rule_effects.STEPS:
                value = rule_effects.handle(
                    self, step, program, targets, target_id, results
                )
                results[step.id] = value
                self.effects.append(dict(type=step.type, **value))
            elif step.type == "weapon_attack":
                from .rule_attacks import resolve

                value = resolve(self, step)
                results[step.id] = value
                self.effects.append(dict(type="weapon_attack", **value))
            elif step.type == "common_action":
                from . import common_actions

                value = common_actions.resolve(self, step.operation)
                results[step.id] = value
                self.effects.append(
                    dict(type="common_action", operation=step.operation, **value)
                )
            elif step.type == "apply_combat_style":
                from .combat_styles import install

                value = install(self, step)
                results[step.id] = value
                self.effects.append(dict(type="combat_style", **value))
            elif step.type == "eldritch_knight":
                from .eldritch_knight import handle

                value = handle(self, step, program, targets)
                results[step.id] = value
                self.effects.append(dict(type="eldritch_knight", **value))
                self.trace.append(
                    dict(step=step.id, type="eldritch_knight", result=value)
                )
            elif step.type == "battle_maneuver":
                from .battle_maneuvers import handle

                value = handle(self, step, program, targets)
                results[step.id] = value
                self.effects.append(dict(type="battle_maneuver", **value))
                self.trace.append(
                    dict(step=step.id, type="battle_maneuver", result=value)
                )
            elif step.type == "psionic_power":
                from .psionic_powers import handle

                value = handle(self, step, program, targets)
                results[step.id] = value
                self.effects.append(dict(type="psionic_power", **value))
                self.trace.append(
                    dict(step=step.id, type="psionic_power", result=value)
                )
            elif step.type == "apply_martial_training":
                from .martial_training import install

                value = install(self, step)
                results[step.id] = value
                self.effects.append(dict(type=step.type, **value))
            elif step.type == "apply_derived":
                from .rule_projection import apply

                value = apply(
                    self,
                    step,
                    program,
                    target if step.subject == "target" else self.actor,
                )
                results[step.id] = value
                self.effects.append(dict(type=step.type, **value))
            elif step.type in rule_auxiliary.STEPS:
                value = rule_auxiliary.handle(
                    self, step, program, targets, target_id, results
                )
                results[step.id] = value
                self.trace.append(dict(step=step.id, type=step.type, result=value))
                self.effects.append(dict(type=step.type, **value))
            elif step.type == "open_window":
                self.open_window(step, program, targets, target_id, results)
            elif step.type in {"spawn_entity", "transform", "bind_catalogue"}:
                from . import rule_entities

                if step.type == "bind_catalogue":
                    self.lib.resolve_external(step.catalogue_id)
                    value = dict(template_id=step.catalogue_id)
                else:
                    value = (
                        rule_entities.spawn(self, step)
                        if step.type == "spawn_entity"
                        else rule_entities.transform(
                            self,
                            step,
                            target if step.subject == "target" else self.actor,
                        )
                    )
                results[step.id] = value
                self.trace.append(dict(step=step.id, type=step.type, result=value))
                self.effects.append(dict(type=step.type, **value))
            elif step.type == "move":
                from .rule_movement import move

                value = move(
                    self, step, self.actor if step.subject == "actor" else target
                )
                results[step.id] = value
                self.effects.append(
                    dict(
                        type="move",
                        target=(self.actor if step.subject == "actor" else target)[
                            "id"
                        ],
                        **value,
                    )
                )
            elif step.type == "rouse_control":
                from .rule_control import rouse

                self.effects.append(dict(type="rouse_control", **rouse(self.room, self.actor, target)))
            elif step.type == "combat_constraint":
                from .rule_constraints import install

                recipient = self.actor if step.subject == "actor" else target
                value = install(self, step, program, recipient)
                results[step.id] = value
                self.effects.append(dict(type=step.type, target=recipient["id"], **value))
                self.trace.append(dict(step=step.id, type=step.type, result=value))
            elif step.type == "condition":
                recipient = self.actor if step.subject == "actor" else target
                from .rule_conditions import apply_condition

                value = apply_condition(self, step, program, recipient)
                results[step.id] = value
                self.effects.append(
                    dict(type="condition", target=recipient["id"], **value)
                )
            elif step.type == "branch":
                self.steps(
                    step.then if boolean(ev(step.condition)) else step.otherwise,
                    program,
                    targets,
                    target_id,
                    results,
                )
            elif step.type == "repeat":
                from .rule_repetition import plan as repetition_plan

                for key, count in repetition_plan(self, step, targets):
                    for _ in range(count):
                        self.steps(step.steps, program, [key], key, {})
            elif step.type in {"push_away", "push_area_objects"}:
                from .rule_movement import push_away, push_area_objects

                value = (push_away(self, step, target) if step.type == "push_away"
                         else push_area_objects(self, step, program))
                self.effects.append(dict(type=step.type, **value))
                self.trace.append(dict(step=step.id, type=step.type, result=value))
            elif step.type == "for_each_area":
                area_program = program.model_copy(update=dict(target=step.target))
                area_targets = self.target_ids(area_program)
                previous_event = self.event
                self.event = {key: value for key, value in previous_event.items() if key not in {
                    "attack_critical", "attack_success", "attack_target_id", "attack_id",
                    "maneuver_frame", "maneuver_extra",
                }}
                try:
                    for key in area_targets:
                        self.steps(step.steps, area_program, [key], key, results)
                finally:
                    self.event = previous_event
            elif step.type == "emit_sound":
                value = rule_world.emit_sound(self, step)
                self.effects.append(dict(type="sound", **value))
                self.trace.append(dict(step=step.id, type=step.type, result=value))
            elif step.type == "emit_message":
                value = rule_world.emit_message(self, step, target_id, results)
                self.effects.append(dict(type="message", **value))
            elif step.type == "prevent_fall":
                self.event["fall_prevented"] = True
                value = dict(target_id=target_id)
                results[step.id] = value
                self.effects.append(dict(type="fall_prevented", **value))
                self.trace.append(dict(step=step.id, type=step.type, result=value))
            elif step.type == "blink":
                from .rule_world import blink

                value = blink(self, target_id)
                results[step.id] = value
                self.effects.append(dict(type=step.type, **value))
                self.trace.append(dict(step=step.id, type=step.type, result=value))
            elif step.type == "for_each_target":
                for key in targets:
                    self.steps(step.steps, program, [key], key, results)
            elif step.type == "roll":
                shared_key = (program.id, step.id)
                if step.sharing == "per_cast" and shared_key in self._shared_rolls:
                    results[step.id] = copy.deepcopy(self._shared_rolls[shared_key])
                    self.trace.append(
                        dict(step=step.id, type="roll_reuse", result=results[step.id])
                    )
                    continue
                count = integer(ev(step.count), 1, 100)
                if (
                    self.event.get("attack_critical")
                    and roll_purpose(program, step.id) == "damage"
                ):
                    count *= 2
                bonus = integer_signed(ev(step.add))
                sides = step.sides
                purpose = roll_purpose(program, step.id)
                pending = dict(
                    count=count,
                    sides=sides,
                    add=bonus,
                    purpose=purpose,
                    maximum_total=count * sides + bonus,
                    handle=step.id,
                    replacement=None,
                )
                event = dict(self.event, roll=pending)
                hooks = dispatch_event(
                    self.room, self.actor, "roll_declared", event, lib=self.lib
                )
                self.trace.extend(hooks["trace"])
                if pending["replacement"] is not None:
                    r = dict(
                        notation=f"{count}d{sides}",
                        rolls=[],
                        total=integer_signed(pending["replacement"]),
                        resolution="replacement",
                    )
                else:
                    raw = rules.roll(
                        (f"d{sides}" if count == 1 else f"{count}d{sides}")
                        + (
                            " adv"
                            if step.mode == "advantage"
                            else " dis" if step.mode == "disadvantage" else ""
                        ),
                        minimum_face=(
                            self.event.get("weapon_damage_floor", 0)
                            if purpose == "damage"
                            else 0
                        ),
                    )
                    r = dict(
                        raw,
                        total=raw["total"] + integer_signed(pending["add"]),
                        modifier=integer_signed(pending["add"]),
                    )
                if purpose == "damage":
                    from .rule_ongoing import damage_roll as modify_damage_roll

                    original = r["total"]
                    adjusted, penalties = modify_damage_roll(self.room, self.actor, original)
                    if penalties:
                        r = dict(r, total=adjusted, before_penalties=original, damage_roll_penalties=penalties)
                results[step.id] = r
                if step.sharing == "per_cast":
                    self._shared_rolls[shared_key] = copy.deepcopy(r)
                self.trace.append(dict(step=step.id, type="roll", **r))
            elif step.type == "test":
                ability = step.ability or self.actor["dnd"]["spellcasting"]
                if not ability:
                    raise ValueError("检定缺少属性")
                subject = self.actor if step.subject == "actor" else target
                if step.subject_reference is not None:
                    subject = dnd.actor(self.room, ev(step.subject_reference))
                if step.kind == "save" and target_id in self.choices.get("sculpt", []):
                    r = dict(total=None, success=True, automatic=True, source="sculpt-spells")
                elif step.kind == "attack":
                    from .rule_targeting import attack_test

                    r = attack_test(self, step, program, target)
                else:
                    forced_disadvantage = step.kind == "save" and (
                        subject["dnd"].get("creature_type", "unknown") in step.disadvantage_if_creature_types
                    )
                    r = dnd.d20(
                        subject,
                        ability,
                        step.kind,
                        step.skill,
                        integer(ev(step.dc)),
                        spell="spell" in step.tags,
                        spell_source=self.actor["id"] if "spell" in step.tags else None,
                        disadvantage=forced_disadvantage,
                    )
                results[step.id] = r
                self.trace.append(dict(step=step.id, type="test", target=target_id, result=r,
                                       attack_id=self.event.get("attack_id") if step.kind == "attack" else None))
            elif step.type in {"heal", "temporary_hp", "damage"}:
                subject = self.actor if step.subject == "actor" else target
                amount = integer_signed(ev(step.amount)) if step.type == "damage" else integer(ev(step.amount))
                if step.type == "damage" and target_id in self.choices.get("sculpt", []):
                    amount = 0
                if step.cap is not None:
                    amount = min(amount, integer(ev(step.cap)))
                if step.type == "heal":
                    pending = dict(
                        self.event,
                        source_kind=self.definition.kind,
                        slot_level=(
                            self.event.get("slot_level", 0)
                            if self.definition.kind == "spell"
                            else 0
                        ),
                        healing=dict(amount=amount),
                        actor_id=self.actor["id"],
                        target_id=subject["id"],
                    )
                    hooks = dispatch_event(
                        self.room, self.actor, "healing_incoming", pending, lib=self.lib
                    )
                    self.trace.extend(hooks["trace"])
                    amount = integer(pending["healing"]["amount"])
                    r = dnd.heal(self.room, subject, amount)
                    self.healed_others |= (
                        subject["id"] != self.actor["id"] and r["healed"] > 0
                    )
                elif step.type == "damage":
                    if (
                        self.event.get("attack_success")
                        and self.event.get("attack_target_id") == subject["id"]
                    ):
                        amount += self.event.pop("maneuver_extra", 0)
                    amount = max(0, amount)
                    r = dnd.damage(
                        self.room,
                        subject,
                        amount,
                        (
                            (
                                getattr(
                                    self, "parent_casting", None
                                ).overrides.damage_type
                                or step.damage_type
                            )
                            if getattr(self, "parent_casting", None)
                            else step.damage_type
                        ),
                        spell="spell" in step.tags or self.definition.kind == "spell",
                        spell_id=self.definition.id if self.definition.kind == "spell" else None,
                        damage_source=self.actor,
                        attack_frame=(
                            self.event.get("maneuver_frame")
                            if self.event.get("attack_target_id") == subject["id"]
                            else None
                        ),
                        attack_source=(
                            self.actor
                            if self.event.get("attack_success")
                            and self.event.get("attack_target_id") == subject["id"]
                            else None
                        ),
                    )
                else:
                    before = subject["dnd"]["temp_hp"]
                    subject["dnd"]["temp_hp"] = max(before, amount)
                    r = dict(before=before, temp_hp=subject["dnd"]["temp_hp"])
                results[step.id] = r
                self.effects.append(dict(type=step.type, target=subject["id"],
                    attack_id=self.event.get("attack_id") if step.type == "damage" and self.event.get("attack_target_id") == subject["id"] else None, **r))
                self.trace.append(dict(step=step.id, type=step.type, result=r))
            elif step.type == "modifier":
                if step.subject == "event":
                    if step.operation != "add":
                        raise ValueError("尚未支持此事件修改")
                    amount = number(ev(step.value))
                    if step.statistic == "healing" and "healing" in self.event:
                        self.event["healing"]["amount"] += amount
                    elif step.statistic == "damage" and "damage" in self.event:
                        self.event["damage"]["amount"] += amount
                    elif step.statistic == "damage" and "roll" in self.event:
                        self.event["roll"]["add"] += amount
                    else:
                        raise ValueError("事件与修改器不匹配")
                    self.trace.append(
                        dict(
                            step=step.id,
                            type="event_modifier",
                            statistic=step.statistic,
                            amount=amount,
                        )
                    )
                else:
                    installed = self.install_modifier(
                        program,
                        step,
                        self.actor if step.subject == "actor" else target,
                        results,
                    )
                    results[step.id] = dict(effect_id=installed["id"])
            elif step.type == "reroll":
                if "roll" not in self.event or "result" not in self.event:
                    raise ValueError("没有待重投的掷骰")
                result = self.event["result"]
                notation = "d20" + (
                    " adv"
                    if result.get("advantage")
                    else " dis" if result.get("disadvantage") else ""
                )
                raw = rules.roll(notation)
                natural = raw["total"]
                if step.use == "higher":
                    natural = max(natural, result["natural"])
                if step.use == "lower":
                    natural = min(natural, result["natural"])
                extra = integer_signed(ev(step.add)) if step.add else 0
                self.event["roll"]["replacement"] = natural + extra
                self.event["roll"]["rerolled"] = dict(
                    natural=natural, rolls=raw["rolls"], bonus_add=extra
                )
                self.trace.append(
                    dict(step=step.id, type="reroll", natural=natural, bonus_add=extra)
                )
            elif step.type == "replace_roll":
                if "roll" not in self.event:
                    raise ValueError("没有待替换的掷骰")
                self.event["roll"]["replacement"] = integer_signed(ev(step.replacement))
                self.trace.append(
                    dict(
                        step=step.id,
                        type="replace_roll",
                        value=self.event["roll"]["replacement"],
                    )
                )
            elif step.type == "grant_budget":
                amount = integer(ev(step.amount))
                if not dnd.active(self.room):
                    # Dash can be part of a pre-combat spell. Its instantaneous
                    # movement does not create or refill a future turn budget.
                    self.effects.append(dict(type="budget", budget=step.budget, amount=amount, in_combat=False))
                    continue
                b = self.room["combat"]["budgets"][self.actor["id"]]
                if step.budget == "movement":
                    b["movement"] += amount
                else:
                    b["action"] += amount
                self.effects.append(
                    dict(type="budget", budget=step.budget, amount=amount)
                )
            elif step.type == "grant_restricted_budget":
                mechanic = self.lib.mechanics[step.spec_id]
                budget_actor = self.actor if step.subject == "actor" else dnd.actor(self.room, target_id)
                if not dnd.active(self.room):
                    continue
                stamp = _limit_stamp(self.room, mechanic.limit, budget_actor, self.event)
                key = mechanic.id + ":" + stamp
                if (
                    budget_actor["dnd"].get("rule_limits", {}).get(key, 0)
                    >= mechanic.limit.count
                ):
                    if step.subject == "target":
                        continue
                    raise ValueError("本回合已使用该能力")
                budget_actor["dnd"].setdefault("rule_limits", {})[key] = (
                    budget_actor["dnd"].get("rule_limits", {}).get(key, 0) + 1
                )
                b = self.room["combat"]["budgets"][budget_actor["id"]]
                if mechanic.allowed_tags != ["nonmagic"]:
                    b.setdefault("restricted_actions", []).append(dict(
                        remaining=integer(ev(mechanic.amount)), spec_id=mechanic.id,
                        library_digest=self.lib.digest, effect_id=self.event.get("effect", {}).get("id"),
                    ))
                    self.effects.append(dict(type="budget", budget="restricted_actions",
                                             target=budget_actor["id"], amount=integer(ev(mechanic.amount))))
                    continue
                b["nonmagic_actions"] = b.get("nonmagic_actions", 0) + integer(
                    ev(mechanic.amount)
                )
                self.effects.append(
                    dict(
                        type="budget",
                        budget="nonmagic_actions",
                        amount=integer(ev(mechanic.amount)),
                    )
                )
            elif step.type == "restore_resource":
                key, left, top = counter_info(
                    self.room, self.actor, step.resource_id, self.lib
                )
                self.actor["dnd"]["resources"][key] = min(
                    top, left + integer(ev(step.amount))
                )
            elif step.type == "restore_spell_slots":
                ranks = self.choices.get(step.parameter, [])
                if not isinstance(ranks, list) or not ranks:
                    raise ValueError("请选择要恢复的法术位")
                ranks = [integer(rank, 1, step.maximum_rank) for rank in ranks]
                maximum_total = integer(ev(step.maximum_total), 0, 45)
                if sum(ranks) > maximum_total:
                    raise ValueError("恢复的法术位总环阶超过本次上限")
                restored = []
                for rank in ranks:
                    slot = self.actor["dnd"]["slots"].get(str(rank))
                    if not slot or slot.get("remaining", 0) >= slot.get("max", 0):
                        raise ValueError("所选法术位已满或不存在")
                    slot["remaining"] += 1
                    restored.append(rank)
                self.effects.append(dict(type="spell_slots_restored", ranks=restored))
            elif step.type == "complete":
                pass
            else:
                raise ValueError("未绑定的规则步骤：" + step.type)
        return results

    def open_window(self, step, program, targets, target_id, results):
        from .rule_decisions import offer

        mechanic = self.lib.mechanics[step.spec_id]
        answer = offer(
            self.room,
            (
                self.event_target()
                if mechanic.authority == "target_controller"
                else self.actor
            ),
            self.definition,
            key=step.spec_id,
            choices=mechanic.choices,
            decline=mechanic.decline,
            information=mechanic.information,
            authority=mechanic.authority,
            event=self.event,
            parameters=[
                p.model_dump(mode="json")
                for p in self.definition.parameters
                if p.supply_at == "window"
            ],
        )
        from .rule_protocol import Selection

        self.choices.update(
            selection_values(Selection.model_validate(p) for p in answer["selections"])
        )
        self.event["window"] = dict(
            accepted=answer["accepted"], choice=answer["choice"]
        )
        results[step.id] = dict(
            choice=answer["choice"], event_id=self.event.get("id", self.cast_id)
        )
        resume = next(
            p for p in self.definition.programs if p.id == mechanic.resume_program
        )
        if answer["accepted"]:
            self._costs(resume, self.room, self.actor)
        self.steps(resume.steps, resume, targets, target_id, results)

    def install_modifier(self, program, step, target, results):
        if program.duration.kind == "instant":
            raise ValueError("持续修改器必须有持续时间")
        effects = target["dnd"]["effects"]
        stack = program.stacking
        binding = self.lib.bindings[self.definition.id]
        global_group = ("all_targets", stack.group)
        if (
            binding.get("replace_previous_targets")
            and global_group not in self._installed_groups
        ):
            from . import dnd2024 as dnd

            for holder in dnd.actors(self.room):
                holder["dnd"]["effects"][:] = [
                    e
                    for e in holder["dnd"]["effects"]
                    if not (
                        e.get("source") == self.actor["id"]
                        and (
                            e.get("definition_id") == self.definition.id
                            or binding.get("legacy_effect_type")
                            and e.get("type") == binding["legacy_effect_type"]
                        )
                    )
                ]
            self._installed_groups.add(global_group)
        group_key = (target["id"], stack.group)
        if group_key not in self._installed_groups and stack.policy in {
            "replace_same_source",
            "refresh_duration",
            "no_stack",
        }:
            effects[:] = [
                e
                for e in effects
                if not (
                    e.get("type") == "rule_modifier"
                    and e.get("group") == stack.group
                    and e.get("source") == self.actor["id"]
                )
            ]
        self._installed_groups.add(group_key)
        duration = program.duration
        index = self.room.setdefault("rule_runtime", {}).get("effect_serial", 0) + 1
        self.room["rule_runtime"]["effect_serial"] = index
        from .store import uid

        effect = dict(
            id=uid(),
            type="rule_modifier",
            source=self.actor["id"],
            target=target["id"],
            definition_id=self.definition.id,
            definition_revision=self.definition.provenance.revision,
            library_digest=self.lib.digest,
            cast_id=self.cast_id,
            group=stack.group,
            stacking=stack.policy,
            spell_level=self.event.get("slot_level", 0),
            ends_on_rest=binding.get("end_on_rest"),
            modifier=step.model_dump(),
            source_snapshot=actor_view(self.actor),
            duration=duration.model_dump(),
            created_index=index,
            choice_snapshot=copy.deepcopy(self.choices),
            result_snapshot=copy.deepcopy(results),
            legacy_effect_type=self.lib.bindings[self.definition.id].get(
                "legacy_effect_type"
            ),
            created_serial=(self.room.get("combat") or {}).get("serial", 0),
            remaining_ticks=None,
        )
        if duration.kind == "seconds":
            effect["expires_hours"] = (
                self.room.get("elapsed_hours", 0)
                + number(self.ev(duration.amount)) / 3600
            )
        elif duration.kind == "rounds":
            effect["remaining_ticks"] = integer(self.ev(duration.amount), 1)
        if duration.concentration:
            effect["concentration_source"] = self.actor["id"]
        if step.value is not None and step.evaluation == "snapshot_on_grant":
            effect["resolved_value"] = self.ev(step.value, target, results)
        from .rule_entities import expiration

        effect.update(expiration(self, duration))
        effects.append(effect)
        self.effects.append(
            dict(
                type="modifier",
                target=target["id"],
                statistic=step.statistic,
                operation=step.operation,
            )
        )

        return effect


def integer_signed(value):
    number(value)
    if type(value) is not int:
        raise ValueError("规则数值必须为整数")
    return value


def roll_purpose(program, key):
    kinds = {
        step.type
        for step in core.walk_steps(program.steps)
        if step.type in {"heal", "damage", "apply_damage"}
        and any(path.startswith("roll." + key + ".") for path in core.references(step))
    }
    return (
        "healing" if kinds == {"heal"} else "damage" if kinds & {"damage", "apply_damage"} else "other"
    )


def _limit_stamp(room, limit, c, event):
    battle = room.get("combat") or {}
    if limit.scope in {"event", "attack"}:
        return event.get("id", event.get("cast_id", "event"))
    if limit.scope == "target":
        return event.get("cast_id", "") + ":" + event.get("target_id", "")
    if limit.scope == "encounter":
        return battle.get("encounter_id", "story")
    if limit.scope in {"short_rest", "long_rest"}:
        return str(c["dnd"].get("rule_rest_epochs", {}).get(limit.scope, 0))
    if limit.scope == "cast":
        return event["cast_id"]
    if limit.scope in {"turn", "owner_turn"}:
        return (
            str(battle.get("encounter_id", "classic"))
            + ":"
            + str(battle.get("serial", 0))
        )
    if limit.scope == "round":
        return (
            str(battle.get("encounter_id", "classic"))
            + ":"
            + str(battle.get("round", 0))
        )
    raise ValueError("尚未绑定此次数作用域")


def dispatch_event(room, c, event_name, event, *, lib=None):
    from . import dnd2024 as dnd
    from .rule_decisions import journal, offer

    lib = lib or library()
    depth = _hook_depth.get()
    if depth >= 16:
        raise ValueError("规则事件递归超限")
    run = journal()
    event["id"] = run.event_id() if run else "event:" + secrets.token_hex(8)
    event.setdefault("actor_id", c["id"])
    token = _hook_depth.set(depth + 1)
    collected = dict(effects=[], trace=[])
    try:
        if event_name == "spell_cast" and not event.get("readied_release"):
            from .rule_conditions import activity

            collected["effects"].extend(activity(room, c, "spell_cast", cast_id=event.get("cast_id")))
        if event_name == "damage_applied":
            from .rule_control import damaged

            collected["effects"].extend(damaged(room, c, event))
        from .rule_reactions import dispatch as reaction_spells
        for result in reaction_spells(room, event_name, event, lib):
            collected["effects"].append(dict(type="reaction_spell", **result))
            collected["trace"].extend(result["trace"])
        if event.get("interrupted"):
            return collected
        hooks = sorted(
            (
                (definition, trigger, holder)
                for definition in lib.pack.definitions
                if lib.bindings[definition.id].get("op") == "event"
                and lib.status[definition.id]["execution_ready"]
                for trigger in definition.triggers
                if trigger.event == event_name
                for holder in dnd.actors(room)
                if entitled(holder, definition, lib)
                and (
                    trigger.subject == "any"
                    or holder["id"]
                    == (
                        event.get("target_id")
                        if trigger.subject == "target"
                        else c["id"]
                    )
                )
            ),
            key=lambda item: (-item[1].priority, item[0].id, item[2]["id"], item[1].id),
        )
        for definition, trigger, holder in hooks:
            execution = Execution(room, holder, definition, {}, lib, event=event)
            if not all(
                boolean(execution.ev(p))
                for p in definition.conditions + trigger.conditions
            ):
                continue
            programs = execution.entry_programs(trigger.id)
            from .psionic_powers import event_eligible

            if not event_eligible(execution, programs):
                continue
            explicit_window = any(
                step.type == "open_window"
                for p in programs
                for step in core.walk_steps(p.steps)
            )
            try:
                execution._check_limit(trigger, False)
                trial = copy.deepcopy(room)
                for program in programs:
                    if not any(p.supply_at == "window" for p in definition.parameters):
                        execution.target_ids(program)
                    execution._costs(program, trial, dnd.actor(trial, holder["id"]))
            except ValueError:
                continue
            if (trigger.optional or trigger.window != "none") and not explicit_window:
                if holder["dnd"]["death"]["dead"] or (
                    not trigger.allow_incapacitated
                    and (holder["hp"] <= 0 or set(holder["conditions"]) & dnd.INCAP)
                ):
                    continue
                answer = offer(
                    room,
                    holder,
                    definition,
                    key=event["id"] + ":" + definition.id + ":" + trigger.id,
                    information=trigger.information,
                    event=event,
                    parameters=decision_parameters(execution, programs),
                )
                if not answer["accepted"]:
                    continue
                from .rule_protocol import Selection

                execution.choices.update(
                    selection_values(
                        Selection.model_validate(p) for p in answer["selections"]
                    )
                )
            execution._check_limit(trigger, True)
            for program in programs:
                targets = execution.target_ids(program)
                execution._costs(program, room, holder)
                execution.steps(
                    program.steps,
                    program,
                    targets,
                    targets[0] if targets else holder["id"],
                    {},
                )
            label = lib.bindings[definition.id].get("legacy_result_key")
            for effect in execution.effects:
                if label:
                    effect["legacy_result_key"] = label
                collected["effects"].append(effect)
            collected["trace"].extend(
                dict(row, definition_id=definition.id, event=event_name)
                for row in execution.trace
            )
    finally:
        _hook_depth.reset(token)
    return collected


def execute(room, intent, *, lib=None, confirmed_willing_targets=(), ignore_material_components=False):
    from . import dnd2024 as dnd

    lib = lib or library()
    # RuleIntent lives in the protocol module; accept its model or a strict dict.
    from .rule_protocol import RuleIntent

    if not isinstance(intent, RuleIntent):
        intent = RuleIntent.model_validate(intent)
    definition = lib.require(intent.definition_id)
    spec.validate_intent(lib.pack, intent)
    fingerprint = hashlib.sha256(
        json.dumps(intent.model_dump(), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    key = intent.actor_id + ":" + intent.request_id
    cached = room.get("rule_runtime", {}).get("requests", {}).get(key)
    if cached:
        if cached["fingerprint"] != fingerprint:
            raise ValueError("请求ID已用于不同的规则意图")
        return copy.deepcopy(cached["result"])
    if intent.expected_revision != room.get("revision", 0):
        raise ValueError("战役已变化，请刷新后操作")
    c = dnd.actor(room, intent.actor_id)
    if intent.expected_control_version != c.get("control_version", 0):
        raise ValueError("角色控制权已变化")
    choices = selection_values(intent.selections)
    clone = copy.deepcopy(room)
    actor = dnd.actor(clone, c["id"])
    with room_scope(clone), rules.capture_rolls(propagate=True) as rolls:
        execution = Execution(clone, actor, definition, choices, lib,
                              ignore_material_components=ignore_material_components)
        result = execution.run(intent.trigger_id, confirmed_willing_targets=confirmed_willing_targets)
        for effect in result.get("effects", []):
            if effect.get("type") == "weapon_attack":
                result.update({k: v for k, v in effect.items() if k != "type"})
        result["rolls"] = copy.deepcopy(rolls)
    clone.setdefault("rule_runtime", {}).setdefault("requests", {})[key] = dict(
        fingerprint=fingerprint, result=copy.deepcopy(result)
    )
    _merge(room, clone)
    return result


def selection_values(selections):
    result = {}
    for item in selections:
        value = item.value
        if value.kind == "actor":
            result[item.id] = list(value.actor_ids)
        elif value.kind in {
            "text",
            "integer",
            "number",
            "option",
            "ability",
            "entry",
            "token",
            "form",
            "recipe",
            "effect",
            "object",
        }:
            result[item.id] = value.value
        elif value.kind in {"point", "location"}:
            result[item.id] = value.position.model_dump(mode="json")
        elif value.kind == "direction":
            result[item.id] = dict(x=value.x, y=value.y, z=value.z)
        elif value.kind == "allocation":
            result[item.id] = [row.model_dump() for row in value.entries]
        elif value.kind == "actor_options":
            result[item.id] = {row.actor_id: row.option for row in value.entries}
        elif value.kind == "slot_selection":
            result[item.id] = [
                row.rank for row in value.slots for _ in range(row.count)
            ]
        else:
            raise ValueError("尚未绑定此选择类型")
    return result


def legacy_intent(room, c, definition_id, command, lib=None):
    definition = (lib or library()).definitions[definition_id]
    command = dict(command)
    parameters = command.get("parameters", {})
    allowed = {
        p.id
        for p in definition.parameters
        if p.kind not in {"actor", "point", "direction"}
        and (p.id != "slot" or definition.kind != "spell")
    }
    if not isinstance(parameters, dict) or set(parameters) - allowed:
        raise ValueError("能力参数无效或含未知选择")
    if definition.kind == "spell":
        rank = command.get("slot_level", 0)
        if definition.level == 0 and rank:
            raise ValueError("戏法不使用法术位")
        command["slot_level"] = rank or definition.level
    selections = []
    for parameter in definition.parameters:
        if parameter.for_triggers and "use" not in parameter.for_triggers:
            continue
        if (
            not parameter.required
            and parameter.id not in parameters
            and parameter.kind not in {"actor", "point", "direction"}
        ):
            continue
        if parameter.kind == "actor":
            if parameter.id == "sculpt":
                if command.get("sculpt_targets"):
                    selections.append(dict(id=parameter.id, value=dict(kind="actor", actor_ids=command["sculpt_targets"])))
                continue
            selected_area = any(p.target.selection_parameter == parameter.id for p in definition.programs)
            if selected_area and "targets" in command:
                selections.append(dict(id=parameter.id, value=dict(kind="actor", actor_ids=command["targets"])))
                continue
            if (
                not parameter.required
                and not command.get("targets")
                and not command.get("target_id")
            ):
                continue
            ids = command.get("targets") or (
                [command["target_id"]] if command.get("target_id") else []
            )
            selections.append(
                dict(id=parameter.id, value=dict(kind="actor", actor_ids=ids))
            )
        elif parameter.kind == "actor_options":
            value = parameters.get(parameter.id)
            if value is not None:
                if not isinstance(value, dict):
                    raise ValueError("逐目标属性选择必须是对象")
                selections.append(dict(id=parameter.id, value=dict(
                    kind="actor_options",
                    entries=[dict(actor_id=actor_id, option=option) for actor_id, option in value.items()],
                )))
        elif parameter.kind == "slot_selection":
            value = parameters.get(parameter.id)
            if value is None and parameter.id == "slots":
                value = command.get("restore_slots")
            if value is not None:
                if not isinstance(value, list) or not value:
                    raise ValueError("法术位选择必须是非空列表")
                if all(type(rank) is int for rank in value):
                    counts = {}
                    for rank in value:
                        counts[rank] = counts.get(rank, 0) + 1
                    value = [dict(rank=rank, count=count) for rank, count in sorted(counts.items())]
                selections.append(dict(id=parameter.id, value=dict(
                    kind="slot_selection", slots=value
                )))
        elif parameter.id in command.get("parameters", {}):
            value = command["parameters"][parameter.id]
            selections.append(
                dict(id=parameter.id, value=(dict(kind=parameter.kind, entries=value)
                     if parameter.kind in {"allocation", "actor_options"} else dict(kind=parameter.kind, value=value)))
            )
        elif parameter.kind == "integer":
            selections.append(
                dict(
                    id=parameter.id,
                    value=dict(kind="integer", value=command.get("slot_level", 0)),
                )
            )
        elif parameter.kind in {"point", "direction"}:
            if not parameter.required and command.get("target_point") is None:
                continue
            from . import battlefield as grid

            terrain = room["combat"]["map"]
            point = grid.point(command.get("target_point"), terrain)
            center = grid.center(point)
            if parameter.kind == "point":
                value = dict(
                    kind="point",
                    position=dict(
                        plane_id="material",
                        map_id=room["combat"]["encounter_id"],
                        x_ft=center["x"],
                        y_ft=center["y"],
                        z_ft=grid.elevation(terrain, point),
                    ),
                )
            else:
                origin = grid.center(room["combat"]["positions"][c["id"]])
                value = dict(
                    kind="direction",
                    x=center["x"] - origin["x"],
                    y=center["y"] - origin["y"],
                    z=0.0,
                )
            selections.append(dict(id=parameter.id, value=value))
        else:
            raise ValueError("旧入口尚未绑定此选择类型")
    from .store import uid

    return dict(
        schema_version="0.2.0",
        request_id=command.get("_rule_request_id") or uid(),
        definition_id=definition_id,
        trigger_id="use",
        actor_id=c["id"],
        expected_revision=room.get("revision", 0),
        expected_control_version=c.get("control_version", 0),
        selections=selections,
    )


def run_legacy(room, c, op, key, command, *, confirmed_willing_targets=(), ignore_material_components=False):
    identifier = library().alias(op, key)
    result = execute(
        room, legacy_intent(room, c, identifier, command),
        confirmed_willing_targets=confirmed_willing_targets,
        ignore_material_components=ignore_material_components,
    )
    if op == "feature":
        result["feature"] = key
        healing = [e for e in result["effects"] if e.get("type") == "heal"]
        damage = [e for e in result["effects"] if e.get("type") == "damage"]
        if len(healing) == 1:
            result["healing"] = healing[0]
            result.update(
                {k: v for k, v in healing[0].items() if k not in {"type", "target"}}
            )
        if len(damage) == 1:
            result["damage"] = damage[0]
        restored = [
            effect.get("ranks", [])
            for effect in result.get("effects", [])
            if effect.get("type") == "spell_slots_restored"
        ]
        if restored:
            result["restored_slots"] = restored[0]
        tests = [t["result"] for t in result["trace"] if t["type"] == "test"]
        if tests:
            result["save"] = tests[-1]
        if (room.get("combat") or {}).get("active"):
            result["nonmagic_actions"] = room["combat"]["budgets"][c["id"]].get(
                "nonmagic_actions", 0
            )
        return result, c["name"] + " 使用" + library().definitions[identifier].name
    if op == "cast":
        for row in result["trace"]:
            if row["type"] != "test" or row["result"].get("critical") is None:
                continue
            attack = row["result"]
            effect = next((effect for effect in result["effects"]
                           if effect.get("type") == "damage" and effect.get("target") == row.get("target")
                           and effect.get("attack_id") == row.get("attack_id")), None)
            if effect is None:
                effect = dict(target=row.get("target"))
                result["effects"].insert(0, effect)
            else:
                effect["damage"] = {key: value for key, value in effect.items() if key not in {"type", "target"}}
            effect.update(attack=attack, hit=attack["success"], critical=attack["critical"])
        result["effects"] = [
            (
                {
                    e["legacy_result_key"]: {
                        k: v
                        for k, v in e.items()
                        if k not in {"legacy_result_key", "type", "target"}
                    }
                }
                if e.get("legacy_result_key")
                else e
            )
            for e in result["effects"]
        ]
        result.update(
            spell=library().definitions[identifier].name,
            slot_level=command.get("slot_level", 0),
            concentration=copy.deepcopy(c["dnd"].get("concentration")),
            ruling_required=False,
        )
        return result
    for effect in result.get("effects", []):
        if effect.get("type") in {"common_action", "weapon_attack"}:
            result.update(
                {k: v for k, v in effect.items() if k not in {"type", "operation"}}
            )
    result.update(
        action=key,
        ruling_required=result.get("ruling_required", False),
        movement_remaining=(room.get("combat") or {})
        .get("budgets", {})
        .get(c["id"], {})
        .get("movement", 0),
    )
    return result


def option(room, c, key):
    from . import dnd2024 as dnd

    lib = library()
    identifier = lib.alias("feature", key)
    definition = lib.definitions[identifier]
    binding = lib.bindings[identifier]
    if not entitled(c, definition, lib):
        return None
    program = next(p for p in definition.programs if p.trigger == "use")
    costs = program.costs
    action = next(
        (c.kind for c in costs if c.kind in {"action", "bonus", "reaction"}), "free"
    )
    pool = next((cost.resource_id for cost in costs if cost.kind == "resource"), None)
    reason = ""
    targets = []
    for candidate in dnd.actors(room):
        if program.target.entity == "self":
            continue
        try:
            trial = Execution(
                room, c, definition, {program.target.parameter: [candidate["id"]]}, lib
            )
            trial.target_ids(program)
            targets.append(
                dict(
                    id=candidate["id"],
                    name=candidate["name"],
                    hp=candidate["hp"],
                    max_hp=candidate["max_hp"],
                )
            )
        except (ValueError, KeyError):
            continue
    choices = (
        {}
        if program.target.entity == "self"
        else (
            {program.target.parameter: [targets[0]["id"]]}
            if targets
            else {program.target.parameter: []}
        )
    )
    for parameter in definition.parameters:
        if parameter.id in choices:
            continue
        if parameter.kind == "integer":
            choices[parameter.id] = (
                parameter.minimum if parameter.minimum is not None else 1
            )
        elif parameter.options and parameter.kind != "actor_options":
            choices[parameter.id] = parameter.options[0]
    try:
        Execution(room, c, definition, choices, lib).preflight("use")
    except ValueError as error:
        reason = str(error)
    _, remaining, maximum = (
        counter_info(room, c, pool, lib) if pool else ("", None, None)
    )
    row = dict(
        id=key,
        name=definition.name,
        cost=action,
        cost_name={
            "free": "无需动作",
            "action": "动作",
            "bonus": "附赠动作",
            "reaction": "反应",
        }[action],
        description=binding.get("description", definition.name),
        remaining=remaining,
        maximum=maximum,
        available=not reason,
        unavailable_reason=reason,
        target=binding.get("target_ui", "self"),
        targets=targets,
        range=(
            evaluate(program.target.range_ft, context(room, c))
            if program.target.range_ft
            else None
        ),
        definition_id=identifier,
        parameters=[
            p.model_dump(mode="json")
            for p in definition.parameters
            if p.kind != "actor"
        ],
        engine="rule-contract/0.2",
    )

    from .psionic_powers import decorate_option

    row = decorate_option(room, c, definition, lib, row)
    from .battle_maneuvers import decorate_option as maneuver_option

    row = maneuver_option(room, c, definition, lib, row)
    from .eldritch_knight import decorate_option as knight_option

    row = knight_option(room, c, definition, lib, row)
    from .rule_world import decorate_option as world_option

    return world_option(room, c, definition, lib, row)


def d20_modifiers(c, ability, kind, skill=None):
    """Read persisted modifier instances; the caller owns the D20 and final total."""
    from . import dnd2024 as dnd

    room = current_room.get()
    event = dict(ability=ability, kind=kind, skill=skill or "", actor_id=c["id"])
    grouped = {}
    independent = []
    for index, e in enumerate(c["dnd"].get("effects", [])):
        if (
            e.get("type") != "rule_modifier"
            or e.get("suppressed")
            or e.get("suppressed_by")
        ):
            continue
        modifier = core.ModifierStep.model_validate(e["modifier"])
        if modifier.statistic != ("skill" if kind == "check" else kind):
            continue
        if e["stacking"] == "independent":
            independent.append(e)
        else:
            key = (
                e["group"],
                modifier.statistic,
                (
                    json.dumps(modifier.selector.model_dump())
                    if isinstance(modifier.selector, core.Reference)
                    else modifier.selector or ""
                ),
            )
            if key not in grouped or e.get("created_index", index) > grouped[key].get(
                "created_index", -1
            ):
                grouped[key] = e
    output = dict(
        advantage=False,
        disadvantage=False,
        bonus=0,
        suppressed_native=set(),
        sources=[],
    )
    from .story_rulings import bonus as story_bonus

    output["bonus"] += story_bonus(c, kind)
    for e in list(grouped.values()) + independent:
        modifier = core.ModifierStep.model_validate(e["modifier"])
        source = (
            next((a for a in dnd.actors(room) if a["id"] == e["source"]), None)
            if room
            else None
        )
        ctx = dict(
            actor=actor_view(source) if source else e["source_snapshot"],
            target=actor_view(c),
            event=event,
            choice=e.get("choice_snapshot", {}),
            roll=e.get("result_snapshot", {}),
            instance=dict(bindings=e.get("result_snapshot", {})),
            world=dict(clock=dict(seconds=(room or {}).get("elapsed_hours", 0) * 3600)),
        )
        selector = (
            evaluate(modifier.selector, ctx)
            if isinstance(modifier.selector, core.Reference)
            else modifier.selector
        )
        if selector and selector not in {ability, skill}:
            continue
        if not all(boolean(evaluate(p, ctx)) for p in modifier.applies_when):
            continue
        if modifier.operation in {"advantage", "disadvantage"}:
            output[modifier.operation] = True
        else:
            value = (
                e.get("resolved_value")
                if "resolved_value" in e
                else evaluate(modifier.value, ctx) if modifier.value is not None else 0
            )
            if modifier.dice:
                count = integer(evaluate(modifier.dice.count, ctx), 1, 100)
                value += rules.roll(f"{count}d{modifier.dice.sides}")["total"]
            output["bonus"] += integer_signed(value)
            if e["definition_id"] == "spell.guidance":
                output["guidance_bonus"] = value
        if e.get("legacy_effect_type"):
            output["suppressed_native"].add(e["legacy_effect_type"])
        output["sources"].append(e["definition_id"])
    return output


def on_turn(room, event_name, actor_id):
    from . import dnd2024 as dnd

    from . import rule_entities

    from .story_rulings import expire as expire_story

    expire_story(room, event_name, actor_id)
    rule_entities.expire(room, event_name, actor_id)
    from . import rule_auxiliary, rule_actions
    from . import rule_constraints

    rule_auxiliary.expire(room, event_name, actor_id)
    rule_actions.tick(room, event_name, actor_id)
    rule_constraints.tick(room, event_name, actor_id)
    from .rule_effects import tick

    tick(room, event_name, actor_id)
    from . import rule_world, rule_workflows

    from .rule_projection import tick as projection_tick

    from .psionic_powers import tick as psionic_tick

    psionic_tick(room, event_name, actor_id)
    from .battle_maneuvers import tick as maneuver_tick

    maneuver_tick(room, event_name, actor_id)
    projection_tick(room, event_name, actor_id)
    rule_world.tick(room, event_name, actor_id)
    rule_workflows.tick(room, event_name, actor_id)
    from .rule_lifetime import due

    for holder in dnd.actors(room):
        for effect in list(holder["dnd"].get("effects", [])):
            if effect.get("type") in {"rule_modifier", "rule_condition", "rule_constraint"} and due(
                room, effect, event_name, actor_id
            ):
                from .rule_effects import end

                end(room, effect["id"])
    expire(room)
    c = next((a for a in dnd.actors(room) if a["id"] == actor_id), None)
    if c is None:
        return
    from .common_actions import on_turn

    on_turn(room, event_name, actor_id)
    dispatch_event(room, c, event_name, dict(actor_id=actor_id), lib=library())


def expire(room):
    from .psionic_powers import tick as psionic_tick

    psionic_tick(room)
    from . import dnd2024 as dnd, rule_entities

    from .story_rulings import expire as expire_story

    expire_story(room)
    rule_entities.expire(room)
    from . import rule_auxiliary, rule_effects, rule_world, rule_workflows, rule_actions

    rule_auxiliary.expire(room)
    rule_effects.tick(room)
    rule_world.tick(room)
    rule_workflows.tick(room)
    rule_actions.tick(room)
    from .rule_projection import tick as projection_tick

    projection_tick(room)
    from .rule_lifetime import due
    from .rule_effects import end

    for c in dnd.actors(room):
        concentration = c["dnd"].get("concentration") or {}
        if concentration.get("story_recipients") and concentration["expires_hours"] <= room.get("elapsed_hours", 0):
            dnd.drop_concentration(room, c)
        for effect in list(c["dnd"].get("effects", [])):
            if effect.get("type") in {"rule_modifier", "rule_condition", "rule_constraint"}:
                expired = due(room, effect)
            else:
                expired = effect.get("expires_hours", float("inf")) <= room.get(
                    "elapsed_hours", 0
                )
            if expired:
                if effect.get("id"):
                    end(room, effect["id"])
                else:
                    c["dnd"]["effects"].remove(effect)
    for c in room["characters"]:
        concentration = c["dnd"].get("concentration")
        if (
            concentration
            and concentration.get("rule_runtime")
            and not any(
                e.get("concentration_source") == c["id"]
                for e in [a.get("summon", {}) for a in rule_entities.entities(room)]
                + [a["dnd"].get("rule_form", {}) for a in dnd.actors(room)]
            )
            and not any(
                e.get("cast_id") == concentration.get("cast_id")
                and e.get("status")
                not in {"completed", "interrupted", "consumed", "expired"}
                for field in ("zones", "perceptions", "tasks", "objects", "tokens")
                for e in room.get("rule_runtime", {}).get(field, [])
            )
            and not any(
                e.get("cast_id") == concentration.get("cast_id")
                for a in dnd.actors(room)
                for e in a["dnd"].get("effects", []) + a["dnd"].get("rule_derived", [])
            )
        ):
            dnd.drop_concentration(room, c)


def decision_parameters(execution, programs):
    from . import dnd2024 as dnd

    rows = []
    for p in execution.definition.parameters:
        if p.supply_at != "window":
            continue
        row = p.model_dump(mode="json")
        relevant = [program for program in programs if program.target.parameter == p.id]
        if p.kind == "actor" and (p.maximum or 1) == 1 and relevant:
            choices = execution.choices
            legal = []
            unknown = False
            for actor in dnd.actors(execution.room):
                try:
                    execution.choices = dict(choices, **{p.id: [actor["id"]]})
                    for program in relevant:
                        execution.target_ids(program)
                    legal.append(actor["id"])
                except KeyError:
                    unknown = True
                except ValueError:
                    pass
                finally:
                    execution.choices = choices
            if not unknown:
                row["options"] = legal
        if p.kind == "point":
            from .martial_training import movement_options

            row["points"] = movement_options(execution, programs, p.id)
        rows.append(row)
    return rows
