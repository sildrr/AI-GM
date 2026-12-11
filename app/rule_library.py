"""Trusted, compiled rule documents; client requests never supply paths or rules."""

import copy
import hashlib
import json
import re
import os
from functools import lru_cache
from pathlib import Path
from . import rule_contract_v2 as contract, rule_contract as core, rules_content
from . import (
    rule_auxiliary,
    rule_projection,
    rule_effects,
    rule_world,
    rule_actions,
    rule_workflows,
)

ROOT = Path(__file__).resolve().parents[1] / "rules/dnd2024/executor/live"
CORE_STEPS = {
    "roll",
    "test",
    "branch",
    "for_each_target",
    "for_each_area",
    "rouse_control",
    "emit_sound",
    "emit_message",
    "push_away",
    "push_area_objects",
    "repeat",
    "heal",
    "temporary_hp",
    "damage",
    "restore_resource",
    "restore_spell_slots",
    "grant_budget",
    "modifier",
    "replace_roll",
    "reroll",
    "complete",
    "condition",
    "move",
    "open_window",
    "common_action",
    "weapon_attack",
    "prevent_fall",
    "blink",
    "combat_constraint",
    "spawn_entity",
    "transform",
    "bind_catalogue",
    "psionic_power",
    "battle_maneuver",
    "eldritch_knight",
}
CORE_STEPS |= (
    rule_auxiliary.STEPS
    | rule_effects.STEPS
    | rule_world.STEPS
    | rule_actions.STEPS
    | rule_workflows.STEPS
    | {"apply_derived", "apply_combat_style", "apply_martial_training"}
)
MECHANICS = {
    "action_restrictions",
    "decision_windows",
    "summoned_entities",
    "transformation",
    "external_statblocks",
}

MECHANICS |= (
    rule_auxiliary.KINDS
    | rule_effects.KINDS
    | rule_world.KINDS
    | rule_actions.KINDS
    | rule_workflows.KINDS
    | {
        "derived_statistics",
        "combat_style",
        "martial_training",
        "psionic_power",
        "battle_maneuver",
        "eldritch_knight",
    }
)


def source_provenance(identifier):
    if identifier.startswith("action:"):
        from . import dnd_catalog

        ref = dnd_catalog.reference()
        name = identifier.split(":", 1)[1].replace("_", " ").title()
        page = next(
            (
                p
                for p in ref["pages"]
                if re.search(r"(?m)^" + re.escape(name) + r" \[Action\]", p["text"])
            ),
            None,
        )
        if not page:
            raise ValueError("Unknown SRD action source")
        source = dict(
            file="SRD_CC_v5.2.1.pdf",
            locator=dict(page=page["page"]),
            sha256=ref["sha256"],
            url=ref["source"],
        )
    else:
        entry = rules_content.entries().get(identifier)
        if entry is None:
            raise ValueError("规则来源不存在：" + identifier)
        source = entry["source"]
    content_ids = [identifier]
    if (
        not identifier.startswith("action:")
        and entry.get("class_id") == "fighter"
        and entry.get("english_name") in {"Indomitable", "Action Surge"}
    ):
        content_ids = [
            e["id"]
            for e in rules_content.entries().values()
            if e.get("class_id") == "fighter"
            and not e.get("subclass_id")
            and e.get("english_name") == entry["english_name"]
        ]
    return dict(
        edition="2024",
        srd_version="5.2.1",
        content_ids=content_ids,
        revision=1,
        review="verified",
        sources=[
            dict(
                document=source["file"],
                locator=json.dumps(
                    source.get("locator") or {"pages": source.get("pages", [])}
                ),
                sha256=source["sha256"],
                **({"url": source["url"]} if source.get("url") else {})
            )
        ],
    )


class Library:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        base = core.read_pack(self.root / "common.json")
        self.resource_bindings = base.pop("resource_bindings")
        self.bindings = {}
        self.legacy = {}
        self.documents = {}
        definitions = []
        mechanics = []
        files = [self.root / "common.json"]
        for path in sorted((self.root / "rules").rglob("*.rule.json")):
            raw = core.read_pack(path)
            files.append(path)
            if set(raw) - {"source_entry", "definition", "mechanics", "binding"}:
                raise ValueError("Unknown authoring-document fields: " + path.name)
            definition = copy.deepcopy(raw["definition"])
            definition["provenance"] = source_provenance(raw["source_entry"])
            binding = raw.get("binding", {})
            if set(binding) - {
                "op",
                "key",
                "description",
                "combat_only",
                "out_of_combat",
                "target_ui",
                "legacy_effect_type",
                "legacy_turn_marker",
                "legacy_result_key",
                "end_on_rest",
                "replace_previous_targets",
                "source_complete",
                "source_group",
                "aliases",
            }:
                raise ValueError("Unknown rule binding")
            if binding.get("op") not in {
                "feature",
                "cast",
                "action",
                "event",
                "passive",
                "maneuver",
                None,
            }:
                raise ValueError("Unknown legacy operation")
            if binding.get("end_on_rest") not in {None, "short", "long", "any"}:
                raise ValueError("休息结束策略无效")
            if (
                "source_complete" in binding
                and type(binding["source_complete"]) is not bool
            ):
                raise ValueError("来源完成标志必须为布尔值")
            if "source_group" in binding and (
                not isinstance(binding["source_group"], list)
                or not all(isinstance(v, str) for v in binding["source_group"])
            ):
                raise ValueError("来源能力组必须为ID列表")
            key = definition["id"]
            aliases = binding.get("aliases", [])
            if (not isinstance(aliases, list)
                    or not all(isinstance(a, str) and re.fullmatch(r"[a-z0-9-]+", a) for a in aliases)
                    or len(set(aliases)) != len(aliases)
                    or aliases and binding.get("op") != "cast"):
                raise ValueError("Reviewed spell aliases are invalid")
            for alias_key in aliases:
                provenance = source_provenance("spell:" + alias_key)
                definition["provenance"]["content_ids"] += provenance["content_ids"]
                definition["provenance"]["sources"] += provenance["sources"]
            if key in self.bindings:
                raise ValueError("Duplicate rule definition")
            self.bindings[key] = binding
            self.documents[key] = raw
            if binding.get("op") in {"feature", "cast", "action"}:
                for alias_key in [binding["key"]] + aliases:
                    alias = (binding["op"], alias_key)
                    if alias in self.legacy:
                        raise ValueError("Duplicate legacy rule alias")
                    self.legacy[alias] = key
            definitions.append(definition)
            mechanics.extend(raw.get("mechanics", []))
        base.update(definitions=definitions, mechanics=mechanics)
        self.pack = contract.RulePack.model_validate(base)
        self.definitions = {d.id: d for d in self.pack.definitions}
        self.mechanics = {m.id: m for m in self.pack.mechanics}
        self.resources = {r.id: r for r in self.pack.resources}
        self.grant_managed = {
            identifier
            for m in self.pack.mechanics
            if m.kind == "growth_retraining"
            for g in m.grants
            for identifier in g.definition_ids
        }
        for resource_id, binding in self.resource_bindings.items():
            if (
                resource_id not in self.resources
                or set(binding) - {"kind", "key"}
                or binding.get("kind") not in {"counter", "slots", "hit_dice"}
            ):
                raise ValueError("Invalid resource binding")
            if binding["kind"] == "hit_dice" and self.resources[resource_id].kind != "hit_dice":
                raise ValueError("Hit dice binding requires a hit dice resource")
        self.catalogue = (
            core.read_pack(self.root / "catalogue.json")
            if (self.root / "catalogue.json").exists()
            else {}
        )
        self.digest = digest(self.snapshot())
        self.status = {d.id: self._status(d) for d in self.pack.definitions}

    def snapshot(self):
        return dict(
            pack=self.pack.model_dump(mode="json"),
            bindings=self.bindings,
            resource_bindings=self.resource_bindings,
            catalogue=self.catalogue,
            documents=self.documents,
        )

    @classmethod
    def from_snapshot(cls, raw):
        lib = cls.__new__(cls)
        lib.pack = contract.RulePack.model_validate(raw["pack"])
        lib.bindings = raw["bindings"]
        lib.resource_bindings = raw["resource_bindings"]
        lib.documents = raw["documents"]
        lib.catalogue = raw.get("catalogue", {})
        lib.definitions = {d.id: d for d in lib.pack.definitions}
        lib.mechanics = {m.id: m for m in lib.pack.mechanics}
        lib.resources = {r.id: r for r in lib.pack.resources}
        lib.grant_managed = {
            identifier
            for m in lib.pack.mechanics
            if m.kind == "growth_retraining"
            for g in m.grants
            for identifier in g.definition_ids
        }
        lib.legacy = {
            (b["op"], alias_key): k
            for k, b in lib.bindings.items()
            if b.get("op") in {"feature", "cast", "action"}
            for alias_key in [b["key"]] + b.get("aliases", [])
        }
        lib.digest = digest(raw)
        lib.status = {d.id: lib._status(d) for d in lib.pack.definitions}
        return lib

    def resolve_external(self, identifier):
        entry = next(
            (
                e
                for m in self.pack.mechanics
                if m.kind == "external_statblocks"
                for e in m.entries
                if e.id == identifier
            ),
            None,
        )
        if not entry or entry.resolution != "catalogue_verified":
            raise ValueError("外部目录条目未核验绑定")
        if entry.kind == "statblock":
            from .rule_entities import block

            return dict(
                kind="statblock", data=block(self, identifier).model_dump(mode="json")
            )
        key = entry.content_id.split(":", 1)[-1]
        if entry.kind == "item":
            from .item_catalog import DEFINITIONS

            if key not in DEFINITIONS:
                raise ValueError("未绑定物品目录条目")
            return dict(kind="item", data=DEFINITIONS[key])
        if entry.kind == "spell":
            from .dnd_catalog import spells

            data = next((s for s in spells() if s["id"] == key), None)
            if data is None:
                raise ValueError("未绑定法术条目")
            return dict(kind="spell", data=data)
        if entry.kind == "definition" and entry.content_id in self.definitions:
            return dict(
                kind="definition",
                data=self.definitions[entry.content_id].model_dump(mode="json"),
            )
        if entry.kind == "location" and identifier in self.catalogue:
            from .rule_protocol import WorldPoint

            return dict(
                kind="location",
                data=WorldPoint.model_validate(self.catalogue[identifier]).model_dump(
                    mode="json"
                ),
            )
        raise ValueError("外部目录未绑定")

    def _status(self, definition):
        unsupported = []
        event_phases = {
            "roll_declared": "before",
            "healing_incoming": "before",
            "spell_cast": "after",
            "feature_used": "after",
            "turn_start": "after",
            "turn_end": "after",
            "rest_finished": "after",
            "check_declared": "before",
            "check_resolved": "after",
            "save_failed": "after",
            "damage_incoming": "before",
            "damage_applied": "after",
            "attack_declared": "before",
            "attack_hit": "after",
            "critical_hit": "after",
            "weapon_damage_dealt": "after",
            "psionic_strike_dealt": "after",
            "spell_declared": "before",
        }
        for trigger in definition.triggers:
            if trigger.event == "passive_sync":
                if (
                    self.bindings[definition.id].get("op") != "passive"
                    or trigger.phase != "after"
                ):
                    unsupported.append("passive_sync_requires_passive_binding")
                continue
            if self.bindings[definition.id].get("op") == "maneuver":
                continue
            if trigger.event != "activate" and (
                trigger.event not in event_phases
                or trigger.phase != event_phases[trigger.event]
            ):
                unsupported.append("event:" + trigger.event + ":" + trigger.phase)
            if trigger.limit and trigger.limit.scope not in {
                "turn",
                "owner_turn",
                "cast",
                "round",
                "event",
                "attack",
                "target",
                "encounter",
                "short_rest",
                "long_rest",
            }:
                unsupported.append("limit_scope")
        if getattr(definition, "casting_seconds", 0) > 6 and not any(
            self.mechanics[k].kind == "long_workflows" for k in definition.mechanic_ids
        ):
            unsupported.append("long_casting")
        components = getattr(definition, "components", None)
        if (
            components
            and (components.consumed or components.material_cost_cp)
            and not any(
                self.mechanics[k].kind == "material_casting"
                for k in definition.mechanic_ids
            )
        ):
            unsupported.append("material_costs")
        if definition.external_mechanisms:
            unsupported.extend(definition.external_mechanisms)
        for program in definition.programs:
            if (
                self.bindings[definition.id].get("op") == "event"
                and program.duration.kind != "instant"
            ):
                unsupported.append("event_program_adapter")
            for step in core.walk_steps(program.steps):
                if step.type == "condition" and step.ends_on and program.duration.kind == "instant":
                    unsupported.append("condition_activity_requires_duration")
                if step.type == "combat_constraint" and (program.duration.kind == "instant" or program.stacking is None):
                    unsupported.append("combat_constraint_duration_or_stacking")
                if step.type == "grant_restricted_budget":
                    spec = self.mechanics[step.spec_id]
                    if spec.kind not in MECHANICS:
                        unsupported.append(spec.kind)
                    standard = (
                        spec.budget == "action"
                        and spec.forbidden_tags == ["magic"]
                        and set(spec.allowed_tags) == {"nonmagic"}
                        and spec.expires in {"owner_turn_end", "turn_end"}
                    )
                    haste = (
                        step.subject == "target"
                        and spec.budget == "action"
                        and spec.forbidden_tags == ["magic"]
                        and set(spec.allowed_tags) == {"attack", "dash", "disengage", "hide", "utilize"}
                        and spec.expires == "owner_turn_end"
                    )
                    if not (standard or haste):
                        unsupported.append("restricted_budget_policy")
                elif step.type not in CORE_STEPS:
                    unsupported.append(step.type)
                if step.type == "weapon_attack":
                    if program.costs and not step.spell_attack:
                        unsupported.append("weapon_attack_owns_attack_action_cost")
                    if not any(
                        p.id == "target" and p.kind == "actor" and p.maximum == 1
                        for p in definition.parameters
                    ):
                        unsupported.append("weapon_attack_requires_single_target")
                if step.type == "test" and step.kind not in {"check", "save", "attack"}:
                    unsupported.append("test:" + step.kind)
                if (
                    step.type == "restore_resource"
                    and self.resource_bindings.get(step.resource_id, {}).get("kind")
                    != "counter"
                ):
                    unsupported.append("slot_restore")
                if (
                    step.type == "modifier"
                    and step.subject != "event"
                    and step.statistic not in {"attack", "save", "skill"}
                ):
                    unsupported.append("persistent_modifier_statistic")
                if (
                    step.type == "modifier"
                    and step.subject != "event"
                    and program.duration.kind == "instant"
                ):
                    unsupported.append("instant_persistent_modifier")
                if (
                    step.type == "modifier"
                    and step.subject == "event"
                    and (
                        program.duration.kind != "instant"
                        or self.bindings[definition.id].get("op") != "event"
                    )
                ):
                    unsupported.append("event_modifier_scope")
                if step.type == "modifier" and step.statistic not in {
                    "attack",
                    "save",
                    "skill",
                    "healing",
                    "damage",
                }:
                    unsupported.append("modifier:" + step.statistic)
                if step.type == "modifier" and step.operation not in {
                    "add",
                    "advantage",
                    "disadvantage",
                }:
                    unsupported.append("modifier:" + step.operation)
                if (
                    step.type == "modifier"
                    and step.subject == "event"
                    and (
                        step.operation != "add"
                        or step.dice
                        or step.applies_when
                        or step.statistic not in {"healing", "damage"}
                    )
                ):
                    unsupported.append("event_modifier_policy")
                if (
                    step.type == "modifier"
                    and step.subject != "event"
                    and not program.stacking
                ):
                    unsupported.append("missing_stacking_policy")
                if step.type in {
                    "replace_roll",
                    "reroll",
                } and not step.roll_reference.path.startswith("event.roll."):
                    unsupported.append("non_pending_roll_replacement")
                if (
                    step.type == "restore_resource"
                    and step.resource_id not in self.resource_bindings
                ):
                    unsupported.append("unbound_resource")
                if step.type == "restore_spell_slots" and step.maximum_rank != 5:
                    unsupported.append("spell_slot_restore_rank_policy")
                if step.type == "grant_budget" and (
                    step.budget != "movement"
                    or step.forbidden_tags
                    or step.subject != "actor"
                    or step.allowed_actions != ["move"]
                ):
                    unsupported.append("grant_budget_policy")
            if program.target.entity not in {"self", "creature", "area"}:
                unsupported.append("target:" + program.target.entity)
            if program.target.affected_entities != ["creature"]:
                unsupported.append("object_targets")
            if program.duration.kind not in {
                "instant",
                "rounds",
                "seconds",
                "until_event",
                "until_dispelled",
                "permanent",
            }:
                unsupported.append("duration:" + program.duration.kind)
            if program.duration.kind == "rounds" and program.duration.tick not in {
                "owner_turn_start",
                "owner_turn_end",
                "target_turn_start",
                "target_turn_end",
                "round_end",
            }:
                unsupported.append("duration_tick")
            if program.duration.kind == "until_event" and set(
                program.duration.end_events
            ) - {"turn_start", "turn_end"}:
                unsupported.append("duration_end_events")
            if program.stacking and program.stacking.policy not in {
                "replace_same_source",
                "no_stack",
                "independent",
                "refresh_duration",
            }:
                unsupported.append("stacking:" + program.stacking.policy)
            if program.stacking and (
                program.stacking.winner != "newest"
                or program.stacking.on_conflict != "suppress"
            ):
                unsupported.append("stacking_conflict_policy")
            for cost in program.costs:
                if (
                    cost.kind
                    not in {"action", "bonus", "reaction", "resource", "spell_slot", "hit_die"}
                    or cost.alternative_group
                    or cost.commit_at != "attempt"
                    or cost.on_cancel != "release"
                ):
                    unsupported.append("cost_policy:" + cost.kind)
                if (cost.kind == "hit_die" and self.resource_bindings.get(cost.resource_id, {}).get("kind") != "hit_dice"
                        or cost.kind != "hit_die" and self.resource_bindings.get(cost.resource_id, {}).get("kind") == "hit_dice"):
                    unsupported.append("hit_die_cost_binding")
                if cost.resource_id and cost.resource_id not in self.resource_bindings:
                    unsupported.append("unbound_resource:" + cost.resource_id)
        for spec_id in definition.mechanic_ids:
            unsupported.extend(rule_auxiliary.status(self, self.mechanics[spec_id]))
            unsupported.extend(rule_effects.status(self.mechanics[spec_id]))
            unsupported.extend(rule_world.status(self.mechanics[spec_id]))
            unsupported.extend(rule_actions.status(self, self.mechanics[spec_id]))
            if self.mechanics[spec_id].kind == "long_workflows":
                unsupported.extend(
                    rule_workflows.status(self, self.mechanics[spec_id], definition)
                )
            if self.mechanics[spec_id].kind == "derived_statistics":
                unsupported.extend(rule_projection.status(self.mechanics[spec_id]))
            if self.mechanics[spec_id].kind not in MECHANICS:
                unsupported.append(self.mechanics[spec_id].kind)
        for identifier in definition.mechanic_ids:
            mechanic = self.mechanics[identifier]
            if (
                mechanic.kind == "transformation"
                and mechanic.casting == "feature_exception"
                and not mechanic.casting_exception_conditions
            ):
                unsupported.append("form_casting_feature_exception")
            if mechanic.kind in {"summoned_entities", "transformation"}:
                from .rule_entities import block

                for catalogue_id in mechanic.catalogue_ids:
                    try:
                        block(self, catalogue_id)
                    except ValueError:
                        unsupported.append("unbound_statblock:" + catalogue_id)
            if mechanic.kind == "summoned_entities":
                if mechanic.placement_range_ft is None:
                    unsupported.append("missing_placement_range")
                if mechanic.control.controller == "party_delegate":
                    unsupported.append("party_delegate_selection")
                if any(s.statistic in {"count"} for s in mechanic.scaling):
                    unsupported.append("entity_scaling_adapter")
            if mechanic.kind == "decision_windows" and (
                mechanic.timeout != "wait"
                or mechanic.on_stale != "revalidate_and_reoffer"
                or mechanic.ordering != "priority_then_active_controller"
                or mechanic.resolution != "last_in_first_out"
            ):
                unsupported.append("window_policy_adapter")
            if mechanic.kind == "decision_windows" and mechanic.authority not in {
                "owner",
                "gm",
                "target_controller",
            }:
                unsupported.append("window_authority")
            if mechanic.kind == "external_statblocks":
                for entry in mechanic.entries:
                    try:
                        self.resolve_external(entry.id)
                    except ValueError:
                        unsupported.append("unbound_catalogue:" + entry.id)
        binding = self.bindings[definition.id]
        # A context declaration is not a producer. Only these server-owned values
        # exist; lexical choice/roll references are checked by the contract.
        actor_fields = {
            "id",
            "name",
            "hp",
            "max_hp",
            "ac",
            "dex_mod",
            "con_mod",
            "level",
            "hit_die",
            "detailed_rules",
            "grapple_sources",
            "grappled_targets",
            "class_id",
            "subclass",
            "proficiency",
            "spell_dc",
            "spell_attack",
            "conditions",
            "armor",
            "shield",
            "grants",
            "prepared",
            "weapons",
            "skills",
            "saves",
            "mobile",
            "dead",
            "npc",
            "creature_type",
            "grounded",
            "speed.current",
            "speed.maximum",
            "spellcasting.slot_table",
            "spellcasting.modifier",
            "arcane_recovery_window",
        }
        from . import dnd_catalog

        actor_fields |= {"class_levels." + k for k in dnd_catalog.CLASSES}
        actor_fields |= {"abilities." + k for k in dnd_catalog.ABILITIES}
        actor_fields |= {"modifiers." + k for k in dnd_catalog.ABILITIES}
        event_fields = {
            "feature_id",
            "map_combat",
            "slot_level",
            "spell_id",
            "cast_has_components",
            "triggering_event_id",
            "source_kind",
            "school",
            "wizard_spell",
            "channel_divinity",
            "healed_others",
            "cast_id",
            "actor_id",
            "target_id",
            "rest_kind",
            "roll.purpose",
            "roll.maximum_total",
            "roll.handle",
            "id",
            "window.accepted",
            "window.choice",
            "damage.amount",
            "result.success",
            "result.total",
            "result.dc",
            "effect.id",
            "effect.level",
            "effect.source",
            "effect.definition_id",
            "zone.id",
            "task.id",
            "task.phase",
            "task.transition",
            "table.row_id",
            "table.result",
            "environment.kind",
            "environment.elapsed_seconds",
        }
        reference_paths = set(core.references(definition))
        for identifier in definition.mechanic_ids:
            reference_paths.update(core.references(self.mechanics[identifier]))
        resource_ids = {
            cost.resource_id
            for program in definition.programs
            for cost in program.costs
            if cost.resource_id
        }
        for identifier in resource_ids:
            resource = self.resources.get(identifier)
            if resource:
                reference_paths.update(core.references(resource))
                if any(
                    recovery.event not in {"short_rest", "long_rest"}
                    for recovery in resource.recoveries
                ):
                    unsupported.append("resource_recovery_event")
        for path in reference_paths:
            root, _, suffix = path.partition(".")
            if root in {"actor", "target"} and suffix not in actor_fields:
                unsupported.append("context:" + path)
            elif root == "event" and suffix not in event_fields:
                unsupported.append("context:" + path)
            elif root == "world" and suffix != "clock.seconds" or root == "resource":
                unsupported.append("context:" + path)
        if not binding.get("op"):
            unsupported.append("unpublished_entry")
        if binding.get("op") == "passive":
            if not definition.triggers or any(
                t.event != "passive_sync"
                or t.optional
                or t.window != "none"
                or t.conditions
                or t.limit
                for t in definition.triggers
            ):
                unsupported.append("invalid_passive_lifecycle")
            if any(
                p.costs
                or p.target.entity != "self"
                or p.duration.kind != "permanent"
                or any(
                    step.type
                    not in {
                        "apply_derived",
                        "apply_perception",
                        "apply_combat_style",
                        "apply_martial_training",
                        "psionic_power",
                        "battle_maneuver",
                        "eldritch_knight",
                        "complete",
                    }
                    for step in core.walk_steps(p.steps)
                )
                for p in definition.programs
            ):
                unsupported.append("unsafe_passive_grant")
        if self.bindings[definition.id].get("op") == "passive":
            for p in definition.programs:
                for step in core.walk_steps(p.steps):
                    if step.type == "eldritch_knight" and self.mechanics[
                        step.spec_id
                    ].operation not in {"training", "eldritch_strike", "spellcasting"}:
                        unsupported.append("active_eldritch_operation_in_passive")
                    if (
                        step.type == "battle_maneuver"
                        and self.mechanics[step.spec_id].operation != "training"
                    ):
                        unsupported.append("active_maneuver_in_passive")
                    if (
                        step.type == "psionic_power"
                        and self.mechanics[step.spec_id].operation != "training"
                    ):
                        unsupported.append("active_psionic_operation_in_passive")
        return dict(
            definition_id=definition.id,
            source_review=definition.provenance.review,
            runtime_binding="active" if not unsupported else "unsupported",
            execution_ready=not unsupported,
            unsupported=sorted(set(unsupported)),
        )

    def alias(self, op, key):
        return self.legacy.get((op, key))

    def require(self, identifier):
        if identifier not in self.definitions:
            raise ValueError("未注册的规则模板")
        if not self.status[identifier]["execution_ready"]:
            raise ValueError(
                "规则模板尚缺执行适配："
                + ",".join(self.status[identifier]["unsupported"])
            )
        return self.definitions[identifier]


@lru_cache
def library():
    return Library()


def digest(raw):
    return hashlib.sha256(
        json.dumps(
            raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).hexdigest()


def version_root():
    return (
        Path(os.environ.get("GM_WEB_DATA", ROOT.parents[3] / ".runtime"))
        / "rule-versions"
    )


def pin(lib):
    directory = version_root()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / (lib.digest + ".json")
    if not path.exists():
        import tempfile

        fd, name = tempfile.mkstemp(dir=directory, prefix=".rule-")
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump(lib.snapshot(), stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, path)
        finally:
            if os.path.exists(name):
                os.unlink(name)


def pinned(identifier):
    if not re.fullmatch(r"[a-f0-9]{64}", identifier):
        raise ValueError("无效规则版本")
    path = version_root() / (identifier + ".json")
    if not path.is_file():
        raise ValueError("待决规则版本不可用，请恢复对应规则版本文件")
    raw = core.read_pack(path)
    if digest(raw) != identifier:
        raise ValueError("规则版本文件校验失败")
    return Library.from_snapshot(raw)
