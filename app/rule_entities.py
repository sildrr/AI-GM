"""Trusted stat blocks, summoned actors, and reversible form overlays."""

import copy
import math
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .rule_eval import integer, number, boolean
from .store import uid


class NaturalAttack(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=80)
    bonus: int = Field(ge=-20, le=40)
    damage: str = Field(max_length=40)
    damage_type: str
    range: tuple[int, int] = (5, 5)

    @model_validator(mode="after")
    def validate_attack(self):
        from . import rules, dnd2024 as dnd

        n, s, mod, keep, count, adv, dis = rules.dice.parse_notation(self.damage)
        if (
            not 1 <= n <= 20
            or not 2 <= s <= 100
            or abs(mod) > 100
            or self.damage_type not in dnd.DAMAGE_TYPES
            or not 0 < self.range[0] <= self.range[1] <= 600
            or keep
            or adv
            or dis
        ):
            raise ValueError("数据卡攻击无效")
        return self


class Statblock(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str = Field(min_length=1, max_length=80)
    edition: Literal["2024"] = "2024"
    source_entry: str
    hp: int = Field(ge=1, le=10000)
    ac: int = Field(ge=1, le=30)
    abilities: dict[str, int]
    speed: int = Field(ge=0, le=300)
    size: int = Field(ge=0, le=5)
    creature_type: str = "beast"
    skills: list[str] = Field(default_factory=list)
    saves: list[str] = Field(default_factory=list)
    proficiency: int = Field(default=2, ge=0, le=10)
    senses: dict[str, int] = Field(default_factory=dict)
    languages: list[str] = Field(default_factory=list)
    can_speak: bool = False
    equipment_slots: list[str] = Field(default_factory=list)
    resistances: list[str] = Field(default_factory=list)
    immunities: list[str] = Field(default_factory=list)
    attacks: list[NaturalAttack] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def values(self):
        from . import dnd_catalog as cat, dnd2024 as dnd

        if set(self.abilities) != set(cat.ABILITIES) or any(
            type(v) is not int or not 1 <= v <= 30 for v in self.abilities.values()
        ):
            raise ValueError("数据卡属性无效")
        if set(self.skills) - set(cat.SKILLS) or set(self.saves) - set(cat.ABILITIES):
            raise ValueError("数据卡熟练项无效")
        if set(self.resistances + self.immunities) - dnd.DAMAGE_TYPES or any(
            type(v) is not int or not 0 <= v <= 600 for v in self.senses.values()
        ):
            raise ValueError("数据卡类型或感官无效")
        if len({a.id for a in self.attacks}) != len(self.attacks):
            raise ValueError("数据卡攻击ID重复")
        return self


def block(lib, identifier):
    raw = lib.catalogue.get(identifier)
    if not raw:
        raise ValueError("外部数据卡未绑定：" + identifier)
    value = Statblock.model_validate(raw)
    if value.id != identifier:
        raise ValueError("数据卡ID不一致")
    from .rule_library import source_provenance

    source_provenance(value.source_entry)
    return value


def world_point(room, point):
    from . import battlefield as grid

    b = room.get("combat") or {}
    if not b.get("map"):
        raise ValueError("当前没有可定位的战场地图")
    if point["plane_id"] != "material" or point["map_id"] != b["encounter_id"]:
        raise ValueError("落点不属于当前地图／位面")
    y = round((point["y_ft"] - grid.RADIUS) / grid.ROW_STEP)
    x = round((point["x_ft"] - grid.CELL / 2) / grid.CELL - (y % 2) * 0.5)
    result = grid.point(dict(x=x, y=y), b["map"])
    center = grid.center(result)
    if (
        abs(center["x"] - point["x_ft"]) > 0.01
        or abs(center["y"] - point["y_ft"]) > 0.01
    ):
        raise ValueError("落点必须对应六边形格子中心")
    if abs(point["z_ft"] - grid.elevation(b["map"], result)) > 0.01:
        raise ValueError("落点高度与地表高度不一致")

    return result


def expiration(execution, duration):
    room = execution.room
    parent = getattr(execution, "parent_casting", None)
    if (
        parent
        and parent.overrides.duration_multiplier is not None
        and duration.amount is not None
    ):
        from .rule_contract import Constant

        duration = duration.model_copy(
            update=dict(
                amount=Constant(
                    type="constant",
                    value=number(execution.ev(duration.amount))
                    * number(execution.ev(parent.overrides.duration_multiplier)),
                )
            )
        )
    value = dict(
        last_round=(room.get("combat") or {}).get("round", 0),
        created_serial=(room.get("combat") or {}).get("serial", 0),
        duration=duration.model_dump(mode="json"),
    )
    if duration.kind == "seconds":
        value["expires_hours"] = (
            room.get("elapsed_hours", 0) + number(execution.ev(duration.amount)) / 3600
        )
    elif duration.kind == "rounds":
        value["ticks"] = integer(execution.ev(duration.amount), 1, 100000)
        value["round_expires_hours"] = room.get("elapsed_hours", 0) + value["ticks"] / 600
    if duration.concentration:
        from . import dnd2024 as dnd

        existing = execution.actor["dnd"].get("concentration")
        if not existing or existing.get("cast_id") != execution.cast_id:
            dnd.drop_concentration(room, execution.actor)
            execution.actor["dnd"]["concentration"] = dict(
                rule_runtime=True,
                cast_id=execution.cast_id,
                spell=execution.definition.id,
                remaining_rounds=None,
            )
        value["concentration_source"] = execution.actor["id"]
        value["cast_id"] = execution.cast_id
    return value


def entities(room):
    return room.get("rule_runtime", {}).get("entities", [])


def natural_weapons(c):
    state = c["dnd"].get("rule_form")
    return (
        state["block"]["attacks"]
        if state and "attacks" in state["spec"]["replace"]
        else c.get("summon", {}).get("block", {}).get("attacks")
    )


def natural_weapon(c, key):
    weapons = natural_weapons(c)
    if weapons is None:
        return None
    selected = next((w for w in weapons if w["id"] == key), None)
    if not selected:
        raise ValueError("形态／召唤物未获得此攻击")
    return selected


def spawn(execution, step):
    from . import dnd2024 as dnd, tactical, battlefield as grid

    room, c, lib = execution.room, execution.actor, execution.lib
    spec = lib.mechanics[step.spec_id]
    template_id = (
        execution.ev(step.template_id)
        if not isinstance(step.template_id, str)
        else step.template_id
    )
    if template_id not in spec.catalogue_ids:
        raise ValueError("此能力不能召唤该数据卡")
    card = block(lib, template_id)
    maximum = integer(execution.ev(spec.maximum_count), 1, 32)
    existing = [
        a
        for a in entities(room)
        if a["summon"]["source"] == c["id"] and a["summon"]["spec_id"] == spec.id
    ]
    if existing and spec.on_replaced == "reject_new":
        raise ValueError("已有同来源召唤物")
    point = world_point(room, execution.choices[step.point_parameter])
    if spec.placement_range_ft is None:
        raise ValueError("召唤模板必须明确放置范围")
    terrain = room["combat"]["map"]
    origin = room["combat"]["positions"][c["id"]]
    if grid.distance(terrain, origin, point) > number(
        execution.ev(spec.placement_range_ft)
    ) or not grid.visible(terrain, origin, point):
        raise ValueError("召唤落点超出范围或被遮挡")
    if not grid.standable(room["combat"]["map"], point) or any(
        p == point and tactical.alive(dnd.actor(room, key))
        for key, p in room["combat"]["positions"].items()
    ):
        raise ValueError("召唤落点被占据或不可站立")
    if len(existing) >= maximum and spec.on_replaced == "allow_within_limit":
        raise ValueError("召唤数量已达上限")
    if spec.on_replaced == "dismiss_previous":
        for old in existing:
            dismiss(room, old["id"])
    value = dict(
        id=uid(),
        name=card.name,
        role="召唤物",
        hp=card.hp,
        max_hp=card.hp,
        ac=card.ac,
        conditions=[],
        owner=c.get("owner"),
        mode=c.get("mode", "human"),
        control_version=c.get("control_version", 0),
        persona="",
        profile_id=c.get("profile_id", "demo"),
    )
    dnd.initialize(value, preserve_hp=True)
    value["conditions"] = list(spec.initial_conditions)
    s = value["dnd"]
    s.update(
        npc=True,
        creature_type=card.creature_type,
        inventory_version=1,
        inventory_revision=0,
        equipment_slots={},
        npc_ac=card.ac,
        abilities=card.abilities.copy(),
        speed=card.speed,
        size=card.size,
        skills=card.skills,
        saves=card.saves,
        masteries=[],
        resistances=card.resistances,
        immunities=card.immunities,
        enemy_attack_bonus=0,
        enemy_damage="1d4",
        enemy_damage_type="bludgeoning",
        enemy_range=[5, 5],
    )
    if spec.creature_type_override:
        s["creature_type"] = execution.ev(spec.creature_type_override)
    meta = dict(
        id=uid(),
        source=c["id"],
        spec_id=spec.id,
        spec=spec.model_dump(mode="json"),
        block=card.model_dump(mode="json"),
        definition_id=execution.definition.id,
        library_digest=lib.digest,
        team=tactical.team(room, c["id"]),
        external_items=[],
        target=value["id"],
        cast_id=execution.cast_id,
        choices=copy.deepcopy(execution.choices),
    )
    meta.update(expiration(execution, spec.duration))
    value["summon"] = meta
    if spec.control.controller == "gm":
        value.update(owner=None, mode="ai")
    for scaling in spec.scaling:
        n = integer(execution.ev(scaling.value), 0, 10000)
        if scaling.statistic == "hp_max":
            value["hp"] = value["max_hp"] = n
        elif scaling.statistic == "ac":
            s["npc_ac"] = n
        elif scaling.statistic == "attack":
            for attack in meta["block"]["attacks"]:
                attack["bonus"] = n
        elif scaling.statistic == "damage_bonus":
            for attack in meta["block"]["attacks"]:
                from . import rules

                count, sides, bonus, *_ = rules.dice.parse_notation(attack["damage"])
                attack["damage"] = f"{count}d{sides}{bonus+n:+d}"
        elif scaling.statistic == "save_dc":
            meta.setdefault("scaling", {})["save_dc"] = n
            s["entity_save_dc"] = n
        elif scaling.statistic == "proficiency":
            meta.setdefault("scaling", {})["proficiency"] = n
            s["proficiency"] = n
        else:
            meta.setdefault("scaling", {})[scaling.statistic] = n
    dnd.refresh(value)
    room.setdefault("rule_runtime", {}).setdefault("entities", []).append(value)
    b = room["combat"]
    b["positions"][value["id"]] = point
    b["budgets"][value["id"]] = dnd.budget(value)
    owner_index = b["order"].index(c["id"])
    if spec.control.initiative == "independent":
        roll = dnd.d20(value, "dex", "check", dc=0)
        score = roll["total"]
        room.setdefault("initiative", []).append(
            dict(id=value["id"], name=value["name"], initiative=score)
        )
        # Insert in the cyclic order without resetting the current actor.
        scores = {r["id"]: r["initiative"] for r in room["initiative"]}
        index = next(
            (i for i, k in enumerate(b["order"]) if score > scores.get(k, 0)),
            len(b["order"]),
        )
    else:
        index = owner_index + 1
        score = next(
            (r["initiative"] for r in room.get("initiative", []) if r["id"] == c["id"]),
            0,
        )
        room.setdefault("initiative", []).append(
            dict(id=value["id"], name=value["name"], initiative=score)
        )
    b["order"].insert(index, value["id"])
    if index <= b["index"]:
        b["index"] += 1
    from .rule_library import pin

    pin(execution.lib)
    from .rule_world import callback

    callback(room, meta, "created", value["id"])
    return dict(actor_id=value["id"])


def drop_items(room, c, items):
    if not items:
        return
    point = (room.get("combat") or {}).get("positions", {}).get(c["id"])
    room.setdefault("rule_runtime", {}).setdefault("ground_items", []).append(
        dict(
            id=uid(),
            source=c["id"],
            position=copy.deepcopy(point),
            items=copy.deepcopy(items),
        )
    )


def dismiss(room, identifier, *, during_turn_end=False):
    from . import dnd2024 as dnd

    c = next((a for a in entities(room) if a["id"] == identifier), None)
    if not c:
        return
    from .rule_world import callback

    meta = c["summon"]
    if meta.get("ending"):
        return
    meta["ending"] = True
    if meta.get("cast_id"):
        if not c["hp"]:
            callback(room, meta, "death", c["id"])
        callback(room, meta, "ended", c["id"])
    drop_items(
        room,
        c,
        [i for i in c["dnd"].get("inventory", []) if i.get("conjured_by") != identifier]
        + c["summon"].get("external_items", []),
    )
    dnd.drop_concentration(room, c)
    room["rule_runtime"]["entities"][:] = [
        a for a in entities(room) if a["id"] != identifier
    ]
    b = room.get("combat") or {}
    if identifier in b.get("order", []):
        index = b["order"].index(identifier)
        removed_current = index == b["index"]
        b["order"].remove(identifier)
        if index < b["index"]:
            b["index"] -= 1
        if b["order"]:
            b["index"] %= len(b["order"])
            if removed_current and not during_turn_end:
                b["serial"] += 1
                b.pop("prepared_serial", None)
                next_actor = dnd.actor(room, b["order"][b["index"]])
                b["budgets"][next_actor["id"]] = dnd.budget(next_actor)
    b.get("positions", {}).pop(identifier, None)
    b.get("budgets", {}).pop(identifier, None)
    room["initiative"] = [
        r for r in room.get("initiative", []) if r["id"] != identifier
    ]


def transform(execution, step, recipient=None):
    from . import dnd2024 as dnd
    from .rule_decisions import offer

    from . import dnd2024 as dnd

    c = recipient or (
        execution.event_target() if step.subject == "target" else execution.actor
    )
    spec = execution.lib.mechanics[step.spec_id]
    identifier = (
        execution.ev(step.template_id)
        if not isinstance(step.template_id, str)
        else step.template_id
    )
    if identifier not in spec.catalogue_ids:
        raise ValueError("该能力不能选择此形态")
    card = block(execution.lib, identifier)
    if not all(boolean(execution.ev(p)) for p in spec.eligibility):
        raise ValueError("形态前置条件不满足")
    if c["dnd"].get("rule_form"):
        raise ValueError("请先结束当前形态")
    equipment = spec.equipment
    if equipment == "merge_drop_or_wear_choice":
        answer = offer(
            execution.room,
            c,
            execution.definition,
            key=step.id + ":equipment",
            choices=["merge", "drop", "retain", "cancel"],
            decline="cancel",
            title="变形：选择装备处理方式",
        )
        if not answer["accepted"]:
            return dict(effect_id="cancelled")
        equipment = answer["choice"]
    if equipment == "retain" and set(c["dnd"].get("equipment_slots", {})) - set(
        card.equipment_slots
    ):
        raise ValueError("形态没有穿戴当前装备所需的槽位")
    s = c["dnd"]
    keys = [
        "abilities",
        "size",
        "speed",
        "skills",
        "saves",
        "proficiency",
        "armor",
        "shield",
        "weapons",
        "equipment_slots",
        "resistances",
        "immunities",
        "senses",
        "languages",
        "creature_type",
    ]
    original = {k: copy.deepcopy(s[k]) for k in keys if k in s}
    state = dict(
        id=uid(),
        spec=spec.model_dump(mode="json"),
        block=card.model_dump(mode="json"),
        source=execution.actor["id"],
        target=c["id"],
        spec_id=spec.id,
        cast_id=execution.cast_id,
        choices=copy.deepcopy(execution.choices),
        original=original,
        original_hp=c["hp"],
        original_max_hp=c["max_hp"],
        projection_snapshot={
            k: copy.deepcopy(s[k])
            for k in ("rule_projection_base", "rule_projection_last")
            if k in s
        },
        definition_id=execution.definition.id,
        library_digest=execution.lib.digest,
        equipment=equipment,
        missing_original=[k for k in keys if k not in s],
    )
    state.update(expiration(execution, spec.duration))
    if "concentration" not in spec.retain:
        dnd.drop_concentration(execution.room, c)
    from .rule_library import pin

    pin(execution.lib)
    s["rule_form"] = state
    if "mental_abilities" not in spec.retain:
        s["abilities"].update({k: card.abilities[k] for k in ("int", "wis", "cha")})
    if "physical_abilities" in spec.replace:
        s["abilities"].update({k: card.abilities[k] for k in ("str", "dex", "con")})
    if "size" in spec.replace:
        s["size"] = card.size
    if "creature_type" in spec.replace:
        s["creature_type"] = card.creature_type
    if "senses" in spec.replace:
        s["senses"] = copy.deepcopy(card.senses)
    if "languages" not in spec.retain:
        s["languages"] = card.languages.copy()
    if "movement" in spec.replace:
        s["speed"] = card.speed
    if spec.proficiency_merge != "own":
        for key in ("skills", "saves"):
            s[key] = (
                sorted(set(s[key]) | set(getattr(card, key)))
                if spec.proficiency_merge == "higher_own_or_form"
                else getattr(card, key).copy()
            )
    if equipment in {"merge", "drop"}:
        slots = s.get("equipment_slots", {})
        if equipment == "drop":
            selected = set(slots.values())
            drop_items(
                execution.room, c, [i for i in s["inventory"] if i["id"] in selected]
            )
            s["inventory"][:] = [i for i in s["inventory"] if i["id"] not in selected]
            state["original"]["equipment_slots"] = {}
        s["equipment_slots"] = {}
        s["armor"] = "none"
        s["shield"] = False
    if spec.hp_model == "temporary_buffer":
        s["temp_hp"] = max(s["temp_hp"], integer(execution.ev(spec.temporary_hp)))
    if spec.hp_model == "replacement_pool":
        c["hp"] = c["max_hp"] = card.hp
    if s.get("rule_projection_base"):
        changed = (
            ["str", "dex", "con"] if "physical_abilities" in spec.replace else []
        ) + (["int", "wis", "cha"] if "mental_abilities" not in spec.retain else [])
        for key in changed:
            s["rule_projection_base"]["abilities"][key] = card.abilities[key]
            s.setdefault("rule_projection_last", {}).setdefault("abilities", {})[
                key
            ] = card.abilities[key]
    dnd.refresh(c)
    return dict(effect_id=state["id"])


def refresh_form(c):
    state = c["dnd"].get("rule_form")
    if not state:
        if c.get("summon"):
            c["dnd"]["proficiency"] = (
                c["summon"]
                .get("scaling", {})
                .get("proficiency", c["summon"]["block"]["proficiency"])
            )
            if "save_dc" in c["summon"].get("scaling", {}):
                c["dnd"]["spell_dc"] = c["summon"]["scaling"]["save_dc"]
                c["dnd"]["spell_attack"] = c["dnd"]["spell_dc"] - 8
        return
    spec, card = state["spec"], state["block"]
    if "ac" in spec["replace"]:
        c["ac"] = card["ac"]
    if "proficiency" not in spec["retain"]:
        c["dnd"]["proficiency"] = card["proficiency"]


def end_form(room, c, overflow=0):
    from . import dnd2024 as dnd

    s = c["dnd"]
    state = s.pop("rule_form", None)
    if not state:
        return
    if state.get("spec_id") and not state.get("ending"):
        state["ending"] = True
        from .rule_world import callback

        callback(room, state, "ended", c["id"])
    s.update(copy.deepcopy(state["original"]))
    s.update(copy.deepcopy(state.get("projection_snapshot", {})))
    for missing in state.get("missing_original", []):
        s.pop(missing, None)
    if s.get("inventory_version") == 1:
        from . import inventory

        available = {i["id"] for i in s["inventory"]}
        s["equipment_slots"] = {
            slot: key
            for slot, key in s.get("equipment_slots", {}).items()
            if key in available
        }
        inventory.sync(room, c)
    if state["spec"]["hp_model"] == "replacement_pool":
        c["max_hp"] = state["original_max_hp"]
        c["hp"] = max(
            0,
            state["original_hp"]
            - (overflow if state["spec"]["overflow"] == "apply_to_original" else 0),
        )
    dnd.refresh(c)


def after_damage(room, c, before_hp, loss):
    state = c["dnd"].get("rule_form")
    if not state:
        return
    spec = state["spec"]
    if spec["hp_model"] == "replacement_pool" and c["hp"] == 0:
        end_form(room, c, max(0, loss - before_hp))
    elif spec["end_on_buffer_depleted"] and c["dnd"]["temp_hp"] == 0:
        end_form(room, c)


def expire(room, event_name=None, actor_id=None):
    from . import dnd2024 as dnd
    from .rule_mechanics import Entity

    serial = (room.get("combat") or {}).get("serial", 0)

    def expired(state):
        from .rule_lifetime import due

        return due(room, state, event_name, actor_id)

    for c in list(dnd.actors(room)):
        form = c["dnd"].get("rule_form")
        if form:
            form["actor_id"] = c["id"]
            form.setdefault("source", c["id"])
            form.setdefault("target", c["id"])
            end_when = form["spec"]["end_when"]
            if (
                expired(form)
                or "dead" in end_when
                and c["dnd"]["death"]["dead"]
                or "incapacitated" in end_when
                and set(c["conditions"]) & dnd.INCAP
            ):
                end_form(room, c)
    for c in list(entities(room)):
        meta = c["summon"]
        owner = next((a for a in dnd.actors(room) if a["id"] == meta["source"]), None)
        spec = Entity.model_validate(meta["spec"])
        if (
            not owner
            or expired(meta)
            or c["hp"] == 0
            and spec.at_zero_hp == "disappear"
            or owner
            and spec.on_owner_incapacitated == "dismiss"
            and (not owner["hp"] or set(owner["conditions"]) & dnd.INCAP)
        ):
            dismiss(room, c["id"], during_turn_end=event_name == "turn_end")
            continue
        if spec.control.controller == "owner" and not (
            set(owner["conditions"]) & dnd.INCAP
            and spec.on_owner_incapacitated == "gm_controls"
        ):
            c.update(
                owner=owner.get("owner"),
                mode=owner.get("mode", "ai"),
                control_version=owner.get("control_version", 0),
            )
        elif (
            spec.control.controller == "gm"
            or spec.on_owner_incapacitated == "gm_controls"
            and (not owner["hp"] or set(owner["conditions"]) & dnd.INCAP)
        ):
            c.update(owner=None, mode="ai")


def validate_action(room, c, command):
    from . import tactical, dnd2024 as dnd

    meta = c.get("summon")
    if not meta:
        return
    spec = meta["spec"]
    tags = (
        {"attack"}
        if command.get("op") in {"attack", "unarmed"}
        else (
            {"magic"}
            if command.get("op") in {"cast", "rule"}
            else {command.get("action", command.get("op", ""))}
        )
    )
    if set(spec["control"]["forbidden_action_tags"]) & tags:
        raise ValueError("召唤物不能执行此类动作")
    if spec["control"]["command_cost"] != "none" and meta.get("command_serial") != (
        room.get("combat") or {}
    ).get("round"):
        if command.get("op") == "move":
            return
        if (
            spec["control"]["uncommanded"] == "continue_last_order"
            and meta.get("command_serial") is not None
        ):
            return
        if (
            spec["control"]["uncommanded"] == "defend_self"
            and command.get("op") == "attack"
            and command.get("target_id") in meta.get("attacked_by", [])
        ):
            return
        if spec["control"]["uncommanded"] == "gm_decides" and c.get("mode") == "ai":
            return
        if (
            command.get("op") == "end_turn"
            or command.get("op") == "action"
            and command.get("action") == "dodge"
        ):
            return
        raise ValueError("召唤物尚未收到本轮指令")


def command_entity(room, c, target_id):
    from . import dnd2024 as dnd, tactical

    target = dnd.actor(room, target_id)
    if target.get("summon", {}).get("source") != c["id"]:
        raise ValueError("只能指挥自己的召唤物")
    control = target["summon"]["spec"]["control"]
    if control["command_range_ft"] is not None:
        from .rule_eval import evaluate
        from .rule_runtime import context
        from .rule_mechanics import Entity

        limit = number(
            evaluate(
                Entity.model_validate(
                    target["summon"]["spec"]
                ).control.command_range_ft,
                context(room, c),
            )
        )
        if tactical.distance(room, c["id"], target_id) > limit:
            raise ValueError("召唤物超出指挥范围")
    if control["command_requires_sight"] and not tactical.can_see(
        room, c["id"], target_id
    ):
        raise ValueError("无法看见召唤物")
    if control["command_cost"] in {"action", "bonus"}:
        dnd.turn_budget(room, c, control["command_cost"])
    target["summon"]["command_serial"] = room["combat"]["round"]
    return dict(commanded=target_id)


def check_cast(c, verbal=True, *, somatic=False):
    form = c["dnd"].get("rule_form")
    permitted = casting_permissions(c)
    if form and form["spec"]["casting"] != "retain" and permitted is None:
        raise ValueError("当前形态不允许施法，或不满足已声明的施法特性例外")
    if (
        form
        and verbal
        and "verbal" not in (permitted or [])
        and form["spec"]["speech"] == "form_capability"
        and not form["block"]["can_speak"]
    ):
        raise ValueError("当前形态不能提供言语成分")
    if somatic and "somatic" not in (permitted or []):
        slots = c["dnd"].get("equipment_slots", {})
        if slots.get("main_hand") and slots.get("off_hand"):
            from .character_rules import has
            from . import inventory
            from .rule_context import current_room
            room = current_room.get()
            held = [inventory.find(c, key) for key in {slots["main_hand"], slots["off_hand"]}]
            if not (has(c["dnd"], "war-caster") and room is not None and all(
                    inventory.definition(room, item["definition_id"])["kind"] in {"weapon", "shield"}
                    for item in held)):
                raise ValueError("没有满足姿势成分的空闲手")


def attach_to_battle(room):
    from . import dnd2024 as dnd, tactical, battlefield as grid

    b = room["combat"]
    for c in entities(room):
        if c["id"] in b["order"] or not tactical.alive(c):
            continue
        owner = dnd.actor(room, c["summon"]["source"])
        origin = b["positions"][owner["id"]]
        cells = [
            dict(x=x, y=y)
            for y in range(b["map"]["height"])
            for x in range(b["map"]["width"])
        ]
        occupied = {(p["x"], p["y"]) for p in b["positions"].values()}
        cells = [
            p
            for p in cells
            if (p["x"], p["y"]) not in occupied and grid.standable(b["map"], p)
        ]
        cells.sort(key=lambda p: grid.distance(b["map"], origin, p))
        if not cells:
            raise ValueError("新战场没有召唤物可站立的位置")
        b["positions"][c["id"]] = cells[0]
        b["budgets"][c["id"]] = dnd.budget(c)
        index = b["order"].index(owner["id"]) + 1
        if c["summon"]["spec"]["control"]["initiative"] == "independent":
            score = dnd.d20(c, "dex", "check", dc=0)["total"]
            scores = {r["id"]: r["initiative"] for r in room["initiative"]}
            index = next(
                (i for i, k in enumerate(b["order"]) if score > scores.get(k, 0)),
                len(b["order"]),
            )
            room["initiative"].append(
                dict(id=c["id"], name=c["name"], initiative=score)
            )
        b["order"].insert(index, c["id"])
        if index <= b["index"]:
            b["index"] += 1


FORM_KEYS = {
    "abilities",
    "size",
    "speed",
    "skills",
    "saves",
    "proficiency",
    "armor",
    "shield",
    "weapons",
    "equipment_slots",
    "resistances",
    "immunities",
    "senses",
    "languages",
    "creature_type",
}


def validate_instance(state):
    from .rule_contract import Duration

    Duration.model_validate(state["duration"])
    integer(state.get("created_serial", 0), 0, 100000000)
    if "expires_hours" in state and (
        not math.isfinite(state["expires_hours"]) or state["expires_hours"] < 0
    ):
        raise ValueError("效果到期时间无效")
    if "ticks" in state:
        integer(state["ticks"], 0, 1000000)
    if "round_expires_hours" in state and (type(state["round_expires_hours"]) not in (int, float)
            or not math.isfinite(state["round_expires_hours"]) or state["round_expires_hours"] < 0):
        raise ValueError("轮数效果的战斗外到期时间无效")
    if not isinstance(state.get("id"), str) or len(state["id"]) > 160:
        raise ValueError("效果实例ID无效")
    if not re.fullmatch(r"[a-f0-9]{64}", state.get("library_digest", "")):
        raise ValueError("效果版本无效")


def restore_state(fresh, original, member, profile):
    from . import dnd2024 as dnd
    from .rule_mechanics import Entity, Form

    raw = copy.deepcopy(original.get("rule_runtime", {}))
    state = {}
    summons = raw.get("entities", [])
    if not isinstance(summons, list) or len(summons) > 32:
        raise ValueError("召唤记录无效")
    for c in summons:
        dnd.validate_sheet(c)
        if (
            not c["dnd"].get("npc")
            or not isinstance(c["id"], str)
            or not 0 <= c["hp"] <= c["max_hp"] <= 10000
        ):
            raise ValueError("召唤物状态无效")
        meta = c["summon"]
        validate_instance(meta)
        Entity.model_validate(meta["spec"])
        Statblock.model_validate(meta["block"])
        if meta["source"] not in {
            a["id"]
            for a in fresh["characters"]
            + (original.get("combat") or {}).get("enemies", [])
        }:
            raise ValueError("召唤物来源无效")
        source = next(
            (a for a in fresh["characters"] if a["id"] == meta["source"]), None
        )
        c.update(
            owner=source.get("owner") if source else None,
            mode=source["mode"] if source else "ai",
            profile_id=profile,
            control_version=0,
        )
    if summons:
        state["entities"] = summons
    for c in fresh["characters"]:
        form = c["dnd"].get("rule_form")
        if form:
            validate_instance(form)
            if (
                set(form["original"]) - FORM_KEYS
                or set(form.get("missing_original", [])) - FORM_KEYS
            ):
                raise ValueError("形态恢复字段无效")
            projection = form.get("projection_snapshot", {})
            if set(projection) - {"rule_projection_base", "rule_projection_last"}:
                raise ValueError("形态派生属性快照字段无效")
            for snapshot in projection.values():
                if snapshot is not None and set(snapshot) - {
                    "abilities",
                    "skills",
                    "saves",
                    "expertise",
                    "max_hp",
                }:
                    raise ValueError("形态派生属性字段无效")
            integer(form["original_hp"], 0, 10000)
            integer(form["original_max_hp"], 1, 10000)
            if form["original_hp"] > form["original_max_hp"]:
                raise ValueError("形态原始HP无效")
            Form.model_validate(form["spec"])
            Statblock.model_validate(form["block"])
            trial = copy.deepcopy(c)
            trial["dnd"].update(form["original"])
            trial["dnd"].pop("rule_form", None)
            dnd.validate_sheet(trial)
    if raw.get("ground_items"):
        state["ground_items"] = raw["ground_items"]
        if (
            not isinstance(state["ground_items"], list)
            or len(state["ground_items"]) > 1000
        ):
            raise ValueError("落地物品记录无效")
    # Replaying executable commands from an imported document is never trusted.
    # Preserve the idle game state; pending local commands remain restart-safe in SQLite.
    if raw.get("pending"):
        from .store import emit

        emit(
            fresh,
            "system",
            "导入存档中的待决指令已取消；未提交的成本与效果均未执行，可重新发起。",
        )
    if state:
        fresh["rule_runtime"] = state


def proficiency_bonus(c, ability, kind, skill, current):
    state = c["dnd"].get("rule_form")
    if not state or state["spec"]["proficiency_merge"] == "own":
        return current
    block = state["block"]
    key = skill if kind == "check" else ability
    field = "skills" if kind == "check" else "saves"
    if kind not in {"check", "save"} or key not in block[field]:
        return current
    value = (block["abilities"][ability] - 10) // 2 + block["proficiency"]
    return (
        max(value, current)
        if state["spec"]["proficiency_merge"] == "higher_own_or_form"
        else value
    )


def casting_permissions(c):
    state = c["dnd"].get("rule_form")
    if not state or state["spec"]["casting"] != "feature_exception":
        return None
    from .rule_mechanics import Form
    from .rule_eval import evaluate
    from .rule_runtime import context
    from .rule_context import current_room

    spec = Form.model_validate(state["spec"])
    if not spec.casting_exception_conditions or not all(
        boolean(evaluate(p, context(current_room.get() or {}, c)))
        for p in spec.casting_exception_conditions
    ):
        return None
    return spec.casting_ignores
