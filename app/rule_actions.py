"""Inventory components, grants, adjudication, revival and attack substitution."""

import copy
from .rule_eval import integer, boolean, number
from .store import uid
from . import rule_contract as core

KINDS = {
    "ongoing_effects",
    "material_casting",
    "objects_inventory",
    "narrative_adjudication",
    "death_restoration",
    "attack_replacement",
    "growth_retraining",
    "spellcasting_scaling",
    "damage_pipeline",
}
STEPS = {
    "ongoing_effect",
    "consume_components",
    "object_operation",
    "adjudicate",
    "restore_life",
    "replace_attack",
    "trade_damage_dice",
    "apply_growth",
    "cast_from_source",
    "apply_damage",
}


def status(lib, spec):
    missing = []
    if spec.kind == "material_casting" and (
        spec.inventory_owner != "caster"
        or spec.free_hand == "feature_exception"
        and not spec.hand_exception_conditions
    ):
        missing.append("component_supplier_or_hand_exception")
    if spec.kind == "material_casting" and spec.consume_at != "attempt":
        missing.append("component_commit_at_cast_complete")
    if spec.kind == "objects_inventory" and spec.expiration == "restore_original":
        missing.append("object_original_state_restoration")
    if spec.kind == "objects_inventory" and spec.object_kind not in {"item", "lock", "container", "obstacle"}:
        missing.append("non_item_world_geometry")
    if spec.kind == "attack_replacement" and (
        spec.scope != "attack_action" or spec.dice_trades
    ):
        missing.append("damage_dice_trade_timing")
    if (
        spec.kind == "growth_retraining"
        and spec.multiclass_slots != "single_class_only"
    ):
        missing.append("multiclass_progression")
    if spec.kind == "spellcasting_scaling":
        if spec.authorization == "item":
            missing.append("item_casting_source_binding")
        if spec.metamagic_group and spec.max_modifications < 1:
            missing.append("metamagic_missing_combination_limit")
    if spec.kind == "damage_pipeline":
        from .rule_mechanics import DAMAGE_STAGES

        if spec.stages != list(DAMAGE_STAGES):
            missing.append("noncanonical_reduction_stage")
    return missing


def programs_to_skip(lib, definition):
    out = set()
    for spec in lib.pack.mechanics:
        if definition.id not in spec.applies_to:
            continue
        if spec.kind == "narrative_adjudication":
            out.update(r.program for r in spec.outcomes)
        if spec.kind == "attack_replacement":
            out.update(r.program for r in spec.replacements)
        if spec.kind == "death_restoration" and spec.penalty_program:
            out.add(spec.penalty_program)
        if spec.kind == "ongoing_effects" and spec.continuation_program:
            out.add(spec.continuation_program)
    return out


def handle(execution, step, program, targets, target_id, results):
    from . import dnd2024 as dnd, inventory
    from .rule_auxiliary import invoke

    spec = execution.lib.mechanics[step.spec_id]
    room = execution.room
    c = execution.actor
    ev = lambda value: execution.ev(value, dnd.actor(room, target_id), results)
    if step.type == "ongoing_effect":
        from .rule_ongoing import handle as ongoing

        return ongoing(execution, step, spec, program, target_id)
    if step.type == "consume_components":
        return components(execution, spec)
    if step.type == "object_operation":
        return objects(execution, step, spec, target_id, results)
    if step.type == "adjudicate":
        from .rule_decisions import offer

        actor = (
            dnd.actor(room, target_id) if spec.authority == "target_controller" else c
        )
        answer = offer(
            room,
            actor,
            execution.definition,
            key=spec.id,
            choices=[r.id for r in spec.outcomes] + ["clarify"],
            decline="clarify",
            authority=spec.authority,
            title=spec.question,
        )
        if not answer["accepted"]:
            raise ValueError("请补充裁定依据，再选择规则声明的结果")
        outcome = next(r for r in spec.outcomes if r.id == answer["choice"])
        invoke(execution, outcome.program, targets, target_id, results)
        return dict(outcome=outcome.id)
    if step.type == "restore_life":
        from .rule_decisions import offer, Cancelled

        target = dnd.actor(room, target_id)
        if not target["dnd"]["death"]["dead"]:
            raise ValueError("复活必须选择死亡生物")
        death = target["dnd"]["death"]
        if spec.maximum_dead_seconds is not None:
            died = death.get("died_at_hours")
            if died is None:
                answer = offer(
                    room,
                    c,
                    execution.definition,
                    key=spec.id + ":eligibility",
                    choices=["eligible", "ineligible"],
                    decline="ineligible",
                    authority="gm",
                    title="复活条件：请核验死亡时间、遗体、死因与灵魂自由状态",
                )
                if not answer["accepted"]:
                    raise Cancelled("复活条件不满足")
            elif (
                room.get("elapsed_hours", 0) - died
            ) * 3600 > spec.maximum_dead_seconds:
                raise ValueError("死亡时间超过此能力限制")
        if spec.excludes_old_age and death.get("cause") == "old_age":
            raise ValueError("此能力不能复活老死生物")
        if spec.requires_free_soul and death.get("soul_free") is False:
            raise ValueError("灵魂并非自由状态")
        if (
            spec.body in {"present", "part_sufficient"}
            and death.get("body_available") is False
        ):
            raise ValueError("缺少所需遗体")
        if spec.willing_soul:
            answer = offer(
                room,
                target,
                execution.definition,
                key=spec.id + ":soul",
                choices=["accept", "decline"],
                title="是否愿意接受复活？",
            )
            if not answer["accepted"]:
                raise Cancelled("目标灵魂拒绝复活")
        hp = integer(ev(spec.restore_hp), 1, 10000)
        if spec.restore_maximum_hp:
            maximum = target["dnd"].get("original_max_hp")
            if maximum is None:
                raise ValueError("缺少可核验的原最大HP记录")
            target["max_hp"] = integer(maximum, 1, 10000)
        target["dnd"]["death"] = dict(successes=0, failures=0, stable=False, dead=False)
        target["hp"] = min(target["max_hp"], hp)
        for condition in set(spec.remove_conditions) | {"unconscious"}:
            dnd.add_condition(room, target, condition, True)
        if spec.penalty_program:
            invoke(execution, spec.penalty_program, [target_id], target_id, results)
        return dict(revived=target_id, hp=target["hp"])
    if step.type == "apply_growth":
        state = []
        previous = c["dnd"].get("rule_grant_sources", {}).get(spec.id)
        if previous is not None and not (
            (
                execution.event.get("rest_kind") == "long"
                and "long_rest" in spec.retrain_at
            )
            or (
                "class_level" in spec.retrain_at
                and c["dnd"].get("rule_grant_levels", {}).get(spec.id, 0)
                < c["dnd"]["level"]
            )
        ):
            raise ValueError("尚未到允许重训的时机")
        eligible = [
            r
            for r in spec.grants
            if r.class_id == c["dnd"]["class_id"] and r.at_level <= c["dnd"]["level"]
        ]
        for grant in eligible:
            if grant.choose_count is not None and grant.choose_count < len(
                grant.definition_ids
            ):
                from .rule_decisions import offer

                selected = []
                for i in range(grant.choose_count):
                    options = [
                        key for key in grant.definition_ids if key not in selected
                    ]
                    choice = offer(
                        room,
                        c,
                        execution.definition,
                        key=spec.id + ":" + str(grant.at_level) + ":" + str(i),
                        choices=options + ["cancel"],
                        decline="cancel",
                        title="选择本级获得的能力",
                    )
                    if not choice["accepted"]:
                        from .rule_decisions import Cancelled

                        raise Cancelled("成长选择已取消")
                    selected.append(choice["choice"])
            else:
                selected = grant.definition_ids
            for identifier in selected:
                if identifier not in execution.lib.definitions:
                    raise ValueError("成长引用了未注册能力")
                if identifier not in state:
                    state.append(identifier)
        if (
            previous is not None
            and len(set(state) - set(previous)) > spec.retrain_count
        ):
            raise ValueError("本次替换的能力超过重训额度")
        proposal = dict(
            id=uid(),
            source=spec.id,
            definitions=state,
            confirmed=False,
            names=[execution.lib.definitions[key].name for key in state],
            library_digest=execution.lib.digest,
            level=c["dnd"]["level"],
        )
        from .rule_library import pin

        pin(execution.lib)
        c["dnd"]["rule_growth_pending"] = proposal
        return dict(granted=state, requires_confirmation=True)
    if step.type == "replace_attack":
        replacement = next(
            (r for r in spec.replacements if r.id == step.replacement), None
        )
        if not replacement or not all(boolean(ev(p)) for p in replacement.conditions):
            raise ValueError("攻击替代不可用")
        budget = room["combat"]["budgets"][c["id"]]
        if not budget["attacks"]:
            restricted = bool(budget.get("nonmagic_actions", 0))
            if not any(cost.kind == "action" for cost in program.costs):
                dnd.turn_budget(room, c, "action")
            budget["attack_source_nonmagic"] = (
                restricted
                or "magic" in execution.event.get("forbidden_budget_tags", [])
            )
            budget["attacks"] = integer(ev(spec.attack_count), 1, 20)
        if budget["attacks"] < replacement.consume_attacks:
            raise ValueError("剩余攻击次数不足")
        budget["attacks"] -= replacement.consume_attacks
        invoke(
            execution,
            replacement.program,
            targets,
            target_id,
            results,
            dict(
                attack_sequence=dict(
                    id=execution.cast_id,
                    as_part_of_attack=True,
                    forbidden_magic=budget.get("attack_source_nonmagic", False),
                )
            ),
        )
        return dict(attacks_remaining=budget["attacks"])
    if step.type == "trade_damage_dice":
        raise ValueError("伤害骰交换需要攻击伤害阶段适配")
    if step.type == "cast_from_source":
        return cast_from_source(execution, step, spec, targets, results)
    if step.type == "apply_damage":
        target = dnd.actor(room, target_id)
        parts = []
        for part in step.parts:
            amount = max(0, integer(ev(part.amount), -1000000, 1000000))
            if target_id in execution.choices.get("sculpt", []):
                amount = 0
            applied = dnd.resisted_damage(
                target,
                amount,
                (
                    (
                        getattr(execution, "parent_casting", None).overrides.damage_type
                        or part.damage_type
                    )
                    if getattr(execution, "parent_casting", None)
                    else part.damage_type
                ),
                spell="spell" in part.tags or execution.definition.kind == "spell",
            )
            parts.append(
                dict(damage_type=part.damage_type, incoming=amount, applied=applied)
            )
        result = dnd.damage(
            room,
            target,
            sum(p["applied"] for p in parts),
            "untyped",
            bool(execution.event.get("critical")),
            _after_resistance=True,
            damage_source=execution.actor,
        )
        return dict(
            applied=result["applied"],
            effect_id=uid(),
            parts=parts,
            **{k: v for k, v in result.items() if k != "applied"}
        )
    raise ValueError("未知规则动作")


def components(execution, spec, *, dry_run=False):
    from . import inventory as inv
    from .rule_decisions import Cancelled

    c = execution.actor
    room = execution.room
    if execution.ignore_material_components and spec.requirements:
        spec = spec.model_copy(update={"requirements": []})
    parent = getattr(execution, "parent_casting", None)
    if parent:
        spec = spec.model_copy(
            update=dict(
                verbal=spec.verbal and not parent.overrides.ignore_verbal,
                somatic=spec.somatic and not parent.overrides.ignore_somatic,
                requirements=(
                    [] if parent.overrides.ignore_material else spec.requirements
                ),
            )
        )
    from .rule_entities import casting_permissions

    ignored = casting_permissions(c)
    if ignored:
        spec = spec.model_copy(
            update=dict(
                verbal=spec.verbal and "verbal" not in ignored,
                somatic=spec.somatic and "somatic" not in ignored,
                requirements=[] if "material" in ignored else spec.requirements,
            )
        )
    if spec.free_hand == "feature_exception" and not all(
        boolean(execution.ev(p)) for p in spec.hand_exception_conditions
    ):
        raise ValueError("角色不满足姿势成分的特性例外")
    if spec.verbal and (
        "silenced" in c["conditions"]
        or any(e.get("type") == "silence" for e in c["dnd"]["effects"])
    ):
        raise ValueError("无法提供言语成分")
    from .rule_entities import check_cast

    if spec.verbal:
        check_cast(c, True)
    if spec.somatic and not spec.requirements and spec.free_hand == "required":
        check_cast(c, False, somatic=True)
    slots = c["dnd"].get("equipment_slots", {})
    free = not slots.get("main_hand") or not slots.get("off_hand")
    held = {slots.get("main_hand"), slots.get("off_hand")}
    focus = next(
        (
            i
            for i in inv.items(c)
            if i["id"] in held
            and "focus" in inv.definition(room, i["definition_id"]).get("tags", [])
        ),
        None,
    )
    if (
        spec.somatic
        and spec.free_hand == "required"
        and spec.requirements
        and not free
        or spec.somatic
        and spec.free_hand == "focus_hand_allowed"
        and not free
        and not focus
        and not spec.requirements
    ):
        raise ValueError("没有满足姿势成分的空闲手或法器手")
    plan = []
    available = {i["id"]: i["quantity"] for i in inv.items(c)}
    for requirement in spec.requirements:
        if requirement.allow_focus and focus:
            continue
        if (free and requirement.minimum_value_cp_each == 0 and not requirement.consumed
                and any(i["quantity"] > 0 and "component_pouch" in inv.definition(room, i["definition_id"]).get("tags", [])
                        for i in inv.items(c))):
            continue
        left = requirement.quantity
        for item in inv.items(c):
            definition = inv.definition(room, item["definition_id"])
            tags = set(definition.get("tags", [])) | {definition["id"]}
            if (
                not set(requirement.tags) <= tags
                or (definition.get("base_price_cp") or 0)
                < requirement.minimum_value_cp_each
                or spec.free_hand in {"required", "focus_hand_allowed"}
                and not free and item["id"] not in held
            ):
                continue
            form = c["dnd"].get("rule_form")
            if (
                form
                and form["equipment"] == "merge"
                and item["id"] in form["original"].get("equipment_slots", {}).values()
            ):
                continue
            count = min(left, available[item["id"]])
            left -= count
            available[item["id"]] -= count
            if count and requirement.consumed:
                plan.append((item["id"], count))
            if not left:
                break
        if left:
            raise ValueError("材料不足或每件价值未达到规则要求：" + requirement.id)
    from .rule_decisions import journal

    if dry_run:
        return dict(consumed=[])
    run = journal()
    if run and not spec.failure_releases_reservation:
        run.cancel_commits.extend(
            dict(kind="material", actor_id=c["id"], item_id=key, amount=n)
            for key, n in plan
        )
    for identifier, count in plan:
        item = inv.find(c, identifier)
        item["quantity"] -= count
        if not item["quantity"]:
            inv.items(c).remove(item)
            c["dnd"]["equipment_slots"] = {
                k: v for k, v in slots.items() if v != identifier
            }
    if plan:
        inv.touch(c)
        inv.sync(room, c)
    return dict(consumed=[dict(item_id=k, quantity=n) for k, n in plan])


def objects(execution, step, spec, target_id, results):
    from . import inventory as inv, dnd2024 as dnd
    from .rule_entities import expiration
    from .rule_library import pin

    room = execution.room
    c = execution.actor
    if step.operation not in spec.operations:
        raise ValueError("此规则未允许该物件操作")
    owner = dnd.actor(room, target_id) if spec.ownership == "target" else c
    if step.operation == "create":
        bound = execution.lib.resolve_external(spec.catalogue_id)
        if bound["kind"] != "item":
            raise ValueError("此物件不是物品目录条目")
        definition = bound["data"]
        quantity = integer(execution.ev(spec.quantity, results=results), 1, 10000)
        identifier = uid()
        row = dict(
            id=identifier,
            source=c["id"],
            target=owner["id"],
            definition_id=execution.definition.id,
            library_digest=execution.lib.digest,
            spec=spec.model_dump(mode="json"),
            spec_id=spec.id,
            cast_id=execution.cast_id,
            item_ids=[],
        )
        row.update(expiration(execution, spec.duration))
        pin(execution.lib)
        row["item_ids"] = inv.add(
            room,
            inv.items(owner),
            definition["id"],
            quantity,
            dict(
                origin="rule",
                conjured_by=identifier,
                trade_forbidden=spec.trade != "catalogue_price",
            ),
        )
        room.setdefault("rule_runtime", {}).setdefault("objects", []).append(row)
        inv.touch(owner)
        inv.sync(room, owner)
        return dict(effect_id=identifier, object_id=identifier)
    identifier = (
        execution.ev(step.object_reference, results=results)
        if step.object_reference
        else None
    )
    record = next(
        (
            o
            for o in room.get("rule_runtime", {}).get("objects", [])
            if o["id"] == identifier
        ),
        None,
    )
    if not record:
        raise ValueError("世界物件不存在")
    holder = dnd.actor(room, record["target"])
    if step.operation in {"unlock", "lock"}:
        if spec.object_kind not in {"lock", "container", "obstacle"}:
            raise ValueError("此物件不是可锁定目标")
        locked = step.operation == "lock"
        record["locked"] = locked
        obstacle_id = record.get("obstacle_id")
        if obstacle_id:
            obstacle = next((o for o in room.get("combat", {}).get("map", {}).get("obstacles", []) if o.get("id") == obstacle_id), None)
            if obstacle is not None:
                obstacle["locked"] = locked
    elif step.operation == "destroy":
        holder["dnd"]["inventory"][:] = [
            i for i in inv.items(holder) if i.get("conjured_by") != identifier
        ]
        holder["dnd"]["equipment_slots"] = {
            k: v
            for k, v in holder["dnd"].get("equipment_slots", {}).items()
            if v not in record["item_ids"]
        }
        room["rule_runtime"]["objects"].remove(record)
    elif step.operation == "drop":
        from .rule_entities import drop_items

        selected = [i for i in inv.items(holder) if i.get("conjured_by") == identifier]
        drop_items(room, holder, selected)
        holder["dnd"]["inventory"][:] = [
            i for i in inv.items(holder) if i not in selected
        ]
    elif step.operation == "transfer":
        selected = [i for i in inv.items(holder) if i.get("conjured_by") == identifier]
        for item in selected:
            inv.remove(holder, item["id"], item["quantity"])
            inv.add(
                room, inv.items(owner), item["definition_id"], item["quantity"], item
            )
        record["target"] = owner["id"]
        inv.capacity(room, owner)
    elif step.operation == "equip":
        slot = next(
            (
                p
                for p in inv.definition(
                    room, inv.find(holder, record["item_ids"][0])["definition_id"]
                )["equipment_slots"]
                if p not in holder["dnd"]["equipment_slots"]
            ),
            None,
        )
        if slot is None:
            raise ValueError("没有可用装备槽")
        inv.equip(room, holder, record["item_ids"][0], slot)
    else:
        raise ValueError("此物件类型不支持该操作")
    inv.touch(holder)
    inv.sync(room, holder)
    return dict(effect_id=identifier, object_id=identifier)


def cast_from_source(execution, step, spec, targets, results):
    from . import dnd2024 as dnd, dnd_catalog
    from .rule_runtime import Execution, legacy_intent, selection_values
    from .rule_protocol import RuleIntent

    identifier = (
        execution.ev(step.spell, results=results)
        if isinstance(step.spell, core.Reference)
        else step.spell
    )
    source = (
        identifier
        if identifier in execution.lib.definitions
        else execution.lib.alias("cast", identifier.split(":", 1)[-1])
    )
    if not source:
        raise ValueError("该法术尚未迁移到数据执行器")
    definition = execution.lib.require(source)
    actor = execution.actor
    native_key = execution.lib.bindings[source].get(
        "key", definition.provenance.content_ids[0].split(":", 1)[-1]
    )
    names = {identifier, source, native_key}
    authorized = (
        spec.authorization in {"feature_list", "always_prepared"}
        and bool(names & set(spec.spell_ids))
        or spec.authorization == "prepared"
        and native_key in actor["dnd"]["prepared"]
        or spec.authorization in {"known", "spellbook"}
        and native_key in actor["dnd"].get(spec.authorization, [])
    )
    if not authorized:
        raise ValueError("施法来源未授权此法术")
    if spec.classes and not set(spec.classes) & set(definition.classes):
        raise ValueError("法术不在授权职业列表")
    if spec.overrides.action == "as_part_of_parent" and (
        execution.event.get("attack_sequence", {}).get("forbidden_magic")
        or "magic" in execution.event.get("forbidden_budget_tags", [])
    ):
        raise ValueError("此额外动作禁止使用魔法，替代攻击也不能绕过")
    costs = {cost.kind for p in definition.programs for cost in p.costs}
    if costs & set(spec.forbidden_casting_times):
        raise ValueError("此来源禁止该施法时间")
    rank = integer(execution.ev(step.rank, results=results), 0, 9)
    if not spec.minimum_level <= rank <= spec.maximum_level or rank < definition.level:
        raise ValueError("法术环阶不符合施法来源限制")
    original = copy.deepcopy(actor["dnd"])
    actor["dnd"]["prepared"] = list(set(actor["dnd"]["prepared"]) | {native_key})
    actor["dnd"]["spellcasting"] = spec.ability
    dnd.refresh(actor)
    command = dict(slot_level=rank, targets=targets)
    choices = {}
    for parameter in definition.parameters:
        if parameter.kind == "actor":
            choices[parameter.id] = list(targets)
        elif parameter.kind == "integer":
            choices[parameter.id] = rank
        elif parameter.id in execution.choices:
            choices[parameter.id] = copy.deepcopy(execution.choices[parameter.id])
        elif parameter.required:
            raise ValueError("施法来源缺少法术选择：" + parameter.id)
    for parameter in definition.parameters:
        if parameter.id in execution.choices and parameter.kind not in {
            "actor",
            "integer",
        }:
            choices[parameter.id] = copy.deepcopy(execution.choices[parameter.id])
    child = Execution(execution.room, actor, definition, choices, execution.lib)
    child.parent_casting = spec
    if spec.metamagic_group:
        groups = execution.event.setdefault("metamagic_groups", {})
        if groups.get(spec.metamagic_group, 0) >= spec.max_modifications:
            raise ValueError("同一施法的超魔修改数量已达上限")
        groups[spec.metamagic_group] = groups.get(spec.metamagic_group, 0) + 1
        child.event["metamagic_groups"] = groups
    if spec.slot_pool and spec.slot_pool not in execution.lib.resource_bindings:
        raise ValueError("施法法术位池未绑定")
    try:
        result = child.run("use")
    finally:
        actor["dnd"]["prepared"] = original["prepared"]
        actor["dnd"]["spellcasting"] = original["spellcasting"]
        dnd.refresh(actor)
    execution.effects.extend(result["effects"])
    execution.trace.extend(result["trace"])
    return dict(cast_id=result["cast_id"])


def confirm_growth(room, c, identifier):
    from .rule_effects import all_effects, end

    proposal = c["dnd"].get("rule_growth_pending")
    if not proposal or proposal["id"] != identifier:
        raise ValueError("成长确认已经变化")
    sources = c["dnd"].setdefault("rule_grant_sources", {})
    previous = set(c["dnd"].get("rule_grants", []))
    sources[proposal["source"]] = proposal["definitions"]
    granted = set(key for values in sources.values() for key in values)
    c["dnd"]["rule_grants"] = sorted(granted)
    c["dnd"].setdefault("rule_grant_levels", {})[proposal["source"]] = proposal["level"]
    for kind, effect, holder in list(all_effects(room)):
        if effect.get("definition_id") in previous - granted and (
            effect.get("source") == c["id"] or holder and holder["id"] == c["id"]
        ):
            end(room, effect["id"])
    c["dnd"].pop("rule_growth_pending")
    return dict(confirmed=True, grants=sorted(granted))


def tick(room, event_name=None, actor_id=None):
    from . import dnd2024 as dnd, inventory

    from .rule_ongoing import tick as ongoing_tick

    ongoing_tick(room, event_name, actor_id)

    for obj in list(room.get("rule_runtime", {}).get("objects", [])):
        from .rule_lifetime import due

        if not due(room, obj, event_name, actor_id):
            continue
        if obj["spec"]["expiration"] == "remove_conjured_only":
            for actor in dnd.actors(room):
                s = actor["dnd"]
                removed = {
                    i["id"]
                    for i in s.get("inventory", [])
                    if i.get("conjured_by") == obj["id"]
                }
                if removed:
                    s["inventory"][:] = [
                        i for i in s["inventory"] if i["id"] not in removed
                    ]
                    s["equipment_slots"] = {
                        k: v
                        for k, v in s.get("equipment_slots", {}).items()
                        if v not in removed
                    }
                    inventory.touch(actor)
                    inventory.sync(room, actor)
            for pile in room.get("rule_runtime", {}).get("ground_items", []):
                pile["items"][:] = [
                    i for i in pile["items"] if i.get("conjured_by") != obj["id"]
                ]
            for merchant in room.get("merchants", {}).values():
                old = len(merchant["items"])
                merchant["items"][:] = [
                    i for i in merchant["items"] if i.get("conjured_by") != obj["id"]
                ]
                if len(merchant["items"]) != old:
                    merchant["revision"] += 1
        room["rule_runtime"]["objects"].remove(obj)
