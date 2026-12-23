"""Browser and model projections of the same kernel command protocol."""

import re

from pydantic import Field

from app import dnd_catalog, rules_content
from app.character_loadout import spells

from . import session
from .actions import (
    can_fly,
    check_move,
    combat_weapons,
    legal_attack_target,
    movement_routes,
    object_options,
)
from .casting import Spell
from .display_names import (
    ACTION_NAMES,
    ACTION_SUFFIXES,
    DECISION_NAMES,
    METAMAGIC_NAMES,
    decision_choice,
    decision_description,
    interaction_name,
)
from .engine import Act
from .fighter import HEROIC
from .geometry import at_distance, brightness, cell_at, sees_creature
from .state import AttackFrame, CastFrame, MoveFrame, Record, UtilityFrame

CORE = {
    "core.attack": "攻击",
    "core.light_attack": "轻型武器追加攻击",
    "core.move": "移动",
    "core.dash": "疾走",
    "core.stand": "起身",
    "core.disengage": "撤离",
    "core.dodge": "闪避",
    "core.hide": "躲藏",
    "core.help": "协助",
    "core.search": "搜索",
    "core.search_hidden": "搜索隐藏目标",
    "feat.alert.swap": "警觉 · 选择交换先攻的盟友",
    "feat.alert.consent": "警觉 · 同意交换先攻",
    "feat.durable.heal": "耐性 · 高速恢复",
    "feat.boon-of-speed.disengage": "神行无拘 · 逃脱大师",
    "feat.athlete.jump": "运动员 · 跳跃",
    "feat.observant.search": "观察力 · 搜索隐藏目标",
    "feat.lucky": "幸运 · 花费幸运点",
    HEROIC: "英雄激励 · 重掷",
    "feat.boon-of-combat-prowess": "英勇战斗 · 无双锁定",
    "feat.mage-slayer.guarded-mind": "巫师杀手 · 审慎护心",
    "feat.defensive-duelist.parry": "防御式决斗 · 格挡",
    "feat.savage-attacker": "凶蛮打手 · 再掷一组武器伤害骰",
    "feat.savage-attacker.choose": "凶蛮打手 · 选择武器伤害",
    "feat.grappler": "擒抱者 · 连擒带打",
    "feat.tavern-brawler.push": "酒馆斗殴者 · 推离",
    "feat.tavern-brawler.reroll": "酒馆斗殴者 · 重掷伤害骰",
    "feat.telekinetic.shove": "念动力 · 念力推撞",
    "feat.slasher.slow": "劈砍者 · 伤筋",
    "feat.crusher.move": "粉碎者 · 选择移动位置",
    "feat.piercer": "穿刺者 · 选择重掷的伤害骰",
    "feat.boon-of-fortitude": "超凡强韧 · 追加治疗",
    "feat.boon-of-irresistible-offense": "无敌攻势 · 无阻打击",
    "feat.boon-of-recovery": "强力恢复 · 背水一战",
    "feat.boon-of-recovery.dice": "强力恢复 · 重获生机",
    "feat.shield-master.bash": "盾牌大师 · 盾击",
    "feat.shield-master.interpose": "盾牌大师 · 介入盾牌",
    "feat.great-weapon-master.hew": "巨武器大师 · 砍伐者",
    "feat.boon-of-the-night-spirit": "暗夜精魂 · 融身入影",
    "feat.charger": "冲锋手 · 冲锋攻击",
    "feat.dual-wielder.attack": "双持客 · 强化双持",
    "feat.polearm-master.attack": "长柄武器大师 · 柄击",
    "feat.polearm-master.reaction": "长柄武器大师 · 反应打击",
    "feat.boon-of-energy-resistance.redirect": "能量抗性 · 能量重导",
    "feat.boon-of-dimensional-travel.step": "次元旅行 · 闪烁步",
    "feat.healer.battle-medic": "医疗师 · 战地医师",
    "feat.healer.consent": "医疗师 · 是否花费生命骰",
    "feat.healer.reroll": "医疗师 · 重掷治疗骰",
    "feat.boon-of-fate": "扭曲命运 · 时来运转",
    "feat.poisoner.coat": "毒师 · 涂毒",
    "feat.war-caster.cast": "战地施法者 · 反应施法",
    "item.chef-treat": "食用应急零嘴",
    "item.improvised-attack": "使用临时武器",
    "feat.sentinel.guardian": "哨兵 · 守卫借机攻击",
    "core.study": "研究",
    "core.influence": "影响",
    "core.ready": "预备",
    "core.utilize": "运用物件",
    "core.stabilize": "稳定濒死队友",
    "core.opportunity_attack": "借机攻击",
    "monk.unarmed.control": "徒手擒抱或推撞",
    "item.drink-healing": "使用治疗药水",
    "item.cast-scroll": "使用法术卷轴",
    "item.draw-weapon": "拔出武器",
    "item.stow-weapon": "收起武器",
    "item.throw-consumable": "投掷消耗品",
    "fighting-style.unarmed-fighting.grapple-damage": "徒手战斗：擒抱伤害",
}
OPTIONS = {
    "feat.telekinetic.shove": ["push", "pull"],
    "monk.unarmed.control": ["grapple", "shove"],
    "spell.bigby-s-hand": ["interpose", "fist", "push", "grapple"],
    "spell.bigby-s-hand.command": ["interpose", "fist", "push", "grapple", "crush"],
    "spell.eyebite": ["asleep", "panicked", "sickened"],
    "spell.eyebite.look": ["asleep", "panicked", "sickened"],
    "spell.summon-celestial": ["avenger", "defender"],
    "spell.summon-fiend": ["demon", "devil", "yugoloth"],
    "spell.summon-elemental": ["air", "earth", "fire", "water"],
    "spell.conjure-elemental": ["air", "earth", "fire", "water"],
    "spell.summon-beast": ["air", "land", "water"],
    "spell.summon-fey": ["fuming", "mirthful", "tricksy"],
    "spell.summon-aberration": ["beholderkin", "slaad", "star-spawn"],
    "spell.summon-undead": ["ghostly", "putrid", "skeletal"],
    "spell.otiluke-s-freezing-sphere": ["impact", "hold"],
    "spell.fire-shield": ["warm", "chill"],
    "spell.wall-of-fire": ["left", "right", "inside", "outside"],
    "spell.earthquake": ["fissures", "structures", "both"],
    "spell.wall-of-ice": ["line:left", "line:right", "dome:inside", "dome:outside"],
    "spell.prismatic-wall": ["line", "globe"],
    "spell.greater-restoration": [
        "charmed",
        "petrified",
        "curse",
        "max-hp",
        "befuddlement",
    ],
    "spell.melf-s-acid-arrow": [],
}
WEAPONS = {"strike": "主要攻击", "backup": "近战攻击", "unarmed": "徒手打击"}
OUTCOMES = {
    "victory": "胜利",
    "defeat": "失败",
    "ended": "交战结束",
    "aborted": "主持者结束交战",
}


class Intent(Act):
    actor_id: str | None = None
    revision: int | None = None


class Command(Record):
    encounter_id: str = Field(min_length=1, max_length=100)
    revision: int = Field(ge=0)
    op: str
    intent: Intent | None = None
    window_id: str | None = Field(default=None, max_length=500)
    accept: bool | None = None
    target_id: str | None = Field(default=None, max_length=200)
    radiant: bool = False
    lunar_bonus: bool = True

    def validate_operation(self):
        match self.op:
            case "act" if (
                self.intent is not None
                and self.window_id is None
                and self.accept is None
                and self.target_id is None
            ):
                if (
                    self.intent.revision is None
                    or self.intent.revision == self.revision
                ):
                    return
            case "end_turn" if (
                self.intent is None
                and self.window_id is None
                and self.accept is None
                and self.target_id is None
            ):
                return
            case "answer" if (
                self.intent is None and self.window_id and self.accept is not None
            ):
                return
        raise ValueError("请选择动作、结束回合或回应当前选择窗口")


def label(key, source=None, sheet_names=None):
    if key in CORE:
        return CORE[key]
    if key in ACTION_NAMES:
        return ACTION_NAMES[key]
    if key in DECISION_NAMES:
        return DECISION_NAMES[key]
    if sheet_names and key in sheet_names:
        return sheet_names[key]

    prefix, _, rest = key.partition(".")
    suffix = key.rsplit(".", 1)[-1]
    detail = ACTION_SUFFIXES.get(suffix)
    if prefix == "condition" and rest in dnd_catalog.CONDITION_NAMES:
        return dnd_catalog.CONDITION_NAMES[rest]
    if key.startswith("fighter.battle_master."):
        from .fighter_maneuvers import MANEUVERS

        maneuver = MANEUVERS.get(rest.split(".")[1])
        if maneuver:
            return maneuver[0]
    if prefix == "metamagic" and rest in METAMAGIC_NAMES:
        return f"超魔法 · {METAMAGIC_NAMES[rest]}法术"
    if prefix == "spell" or (source or "").startswith("spell:"):
        spell_id = source[6:] if (source or "").startswith("spell:") else rest.split(".")[0]
        if spell := spells().get(spell_id):
            name = spell.get("name_zh") or spell["name"]
            return f"{name} · {detail}" if detail and key != f"spell.{spell_id}" else name
    if key.startswith("warlock.invocation.") or (source or "").startswith("invocation:"):
        from .warlock import INVOCATIONS

        invocation_id = (
            "warlock." + source.replace(":", ".", 1)
            if (source or "").startswith("invocation:") else ".".join(key.split(".")[:3])
        )
        if invocation := INVOCATIONS.get(invocation_id):
            return f"{invocation.name} · {detail}" if detail else invocation.name
    if key.startswith("sorcerer.wild.surge."):
        return DECISION_NAMES["sorcerer.wild.surge"]
    if entry := rules_content.entries().get(source):
        name = entry["name"]
        if re.search(r"[\u3400-\u9fff]", name):
            return f"{name} · {detail}" if detail else name
    return None


def rule_name(registry, key, names=None, *, fallback):
    entry = (
        registry.actions.get(key)
        or registry.decisions.get(key)
        or registry.rules.get(key)
        or registry.test_reactions.get(key)
        or registry.test_replacements.get(key)
        or registry.buffs.get(key)
        or registry.area_rules.get(key)
    )
    return label(key, entry.source if entry else None, names) or fallback


def weapon_name(weapon_id, weapon=None):
    base_id = weapon.base_id if weapon else None
    return (
        WEAPONS.get(weapon_id)
        or ACTION_NAMES.get(weapon_id)
        or dnd_catalog.WEAPONS.get(base_id or weapon_id, {}).get("name")
    )


def browser_decision(state, actor, window, decision, registry, names):
    def option_name(key):
        if unit := state.creatures.get(key):
            return unit.name
        if obj := state.objects.get(key):
            return obj.name
        if item := actor.items.get(key):
            return item.name
        if name := weapon_name(key, weapons.get(key)):
            return name
        return rule_name(registry, key, names, fallback=None)

    weapons = combat_weapons(actor, include_stowed=True)
    decision["description"] = decision_description(
        window, lambda key: option_name(key) or "该法术"
    )
    decision["target_labels"] = {
        key: decision_choice(window, key, option_name) or f"选项 {index + 1}"
        for index, key in enumerate(window.target_ids)
    }


# The combat kernel and the party sheet name a few counters differently.
SHEET_KEYS = {"fighter.second_wind": "second_wind", "fighter.superiority": "superiority"}


def sheet_character(room, unit):
    return next((c for c in room["characters"] if c["id"] == unit.id and c.get("dnd")), None)


def sheet_pools(room, unit):
    from app import party_resources

    c = sheet_character(room, unit)
    return {row["id"]: row for row in party_resources.display(room, c)} if c else {}


def resource_row(key, remaining, known, pools):
    pool = pools.get(key) or pools.get(SHEET_KEYS.get(key, ""), {})
    return dict(
        name=known.get(key) or pool.get("name") or label(key) or "职业资源",
        remaining=remaining,
        maximum=pool.get("maximum"),
        recovery=pool.get("recovery"),
    )


def slot_details(room, unit, live):
    """Slot maxima from the sheet; pact magic comes back on a short rest."""
    c = sheet_character(room, unit)
    if not c:
        return dict(spell_slot_max={}, slot_recovery="long")
    sheet = c["dnd"].get("slots", {})
    return dict(
        spell_slot_max={
            rank: max(count, sheet.get(rank, {}).get("max", 0)) for rank, count in live.items()
        },
        slot_recovery="short" if c["dnd"].get("class_id") == "warlock" else "long",
    )


COSTS = {"Action": "action", "Bonus Action": "bonus", "Reaction": "reaction"}


def display_hints(spell, info, area):
    """Presentation hints only; the rules engine still validates every intent."""
    if not spell:
        return {}
    from .metamagic import traits

    rules = traits(spell)
    casting = (info or {}).get("casting_time", "")
    return dict(
        aim=(
            "self" if spell.area_origin_self else "area" if spell.preview_area or area
            else "self" if rules.range_kind == "self" else "creature"
        ),
        area_preview=bool(spell.preview_area),
        area_points_limit=spell.area_points_limit,
        cost=COSTS.get(casting.split(",")[0].strip(), "bonus" if spell.bonus else "long" if casting else "action"),
        elements=sorted(rules.damage),
        heals=bool(spell.heals),
    )


def preview_area(state, intent):
    from .area_spells import area_cells
    from .metamagic import validate
    from .spells.level_04.polymorph import validate_action

    actor = state.current
    ctx = session.engine().context(state)
    entry = ctx.registry.actions.get(intent.action_id)
    spell = getattr(entry.handler, "__self__", None) if entry else None
    if not isinstance(spell, Spell) or not spell.preview_area:
        return []
    validate_action(actor, spell.id)
    spell.check(ctx, actor, None)
    if not spell.rank <= intent.slot <= 9:
        raise ValueError("请选择有效的法术环阶")
    points = [intent.point, intent.companion_point, *intent.area_points]
    if any(point is not None and cell_at(state, point) is None for point in points):
        raise ValueError("落点超出地图")
    frame = CastFrame(
        id="area-preview",
        actor_id=actor.id,
        spell_id=spell.id,
        point=intent.point,
        companion_point=intent.companion_point,
        area_points=intent.area_points,
        slot=intent.slot,
        option=intent.option,
        metamagic=intent.metamagic,
        payment=intent.payment,
        dice_count=intent.dice_count,
        altitude=intent.altitude,
        through_gaze=intent.through_gaze,
        through_duplicate=intent.through_duplicate,
    )
    validate(ctx, actor, frame, spell)
    shape = spell.preview_area(ctx, frame)
    if shape is None:
        return []
    return shape if isinstance(shape, list) else area_cells(state, shape)


def context_names(room, unit):
    c = sheet_character(room, unit)
    if not c:
        return {}
    from .party import ability_options

    return {row["id"]: row["name"] for row in ability_options(c)}


LEGACY_ACTIONS = {
    "move": "core.move",
    "dash": "core.dash",
    "disengage": "core.disengage",
    "stood_up": "core.stand",
    "hidden": "core.hide",
    "help": "core.help",
    "stabilized": "core.stabilize",
}


def legacy_action(event):
    kind = event["kind"]
    if kind == "buff" and event.get("definition_id") == "core.dodge.effect":
        return "core.dodge"
    if kind in {"final_hit", "final_miss"}:
        parts = event.get("attack_id", "").split(":")
        if len(parts) == 3 and parts[1].isdigit() and parts[2] in spells():
            return f"spell.{parts[2]}"
        return "core.attack"
    return LEGACY_ACTIONS.get(kind)


def browser_events(room, state, registry):
    events = room["combat_v2"]["events"]
    names = {}
    seen = set()
    projected = []
    legacy = True

    def action_name(event):
        actor_id = event.get("actor_id")
        if actor_id not in names:
            unit = state.creatures.get(actor_id)
            names[actor_id] = context_names(room, unit) if unit else {}
        key = event["action_id"]
        fallback = "回应规则选择" if event["kind"] == "reaction_used" else "使用战斗行动"
        return rule_name(registry, key, names[actor_id], fallback=fallback)

    for event in events:
        kind = event["kind"]
        if kind in {"turn_started", "action_used"}:
            legacy = False
        if kind == "action_used":
            event = dict(event, action_name=action_name(event))
        elif kind == "decision" and event.get("accepted") and event.get("owner"):
            reaction = dict(
                event, kind="reaction_used", actor_id=event["owner"],
                action_id=event["rule_id"],
                targets=[event["chosen_target"]] if event.get("chosen_target") else [],
            )
            projected.append(dict(reaction, action_name=action_name(reaction)))
        elif legacy and (key := legacy_action(event)):
            signature = (event.get("attack_id"), event.get("actor_id"), key)
            if signature not in seen:
                seen.add(signature)
                action = dict(
                    event, kind="action_used", action_id=key,
                    targets=[event["target"]] if event.get("target") else [],
                )
                projected.append(dict(action, action_name=action_name(action)))
        if kind == "object_interaction" and (key := event.get("interaction")):
            obj = state.objects.get(event.get("target"))
            options = list(obj.interactions) if obj else []
            index = options.index(key) if key in options else None
            event = dict(event, interaction_name=interaction_name(key, index))
        projected.append(event)
    return projected


def action_rows(room, state, actor, ctx, *, include_text=False):
    from .area_spells import can_sculpt
    names = context_names(room, actor)
    result = []
    for key in session.engine().valid_act(state, actor.id):
        entry = ctx.registry.actions[key]
        mechanic = getattr(entry.handler, "__self__", None)
        spell = mechanic if isinstance(mechanic, Spell) else None
        if entry.frame is AttackFrame:
            form = "attack"
        elif entry.frame is MoveFrame:
            form = "move" if key == "core.move" else "movement"
        elif entry.frame is UtilityFrame:
            form = "utility"
        else:
            form = "cast" if spell else "ability"
        info = (
            spells().get(entry.source.removeprefix("spell:"))
            if entry.source.startswith("spell:")
            else None
        )
        slots = []
        if spell and not include_text:
            if spell.rank == 0:
                slots = [0]
            else:
                slots = [
                    int(rank)
                    for rank, left in actor.spell_slots.items()
                    if left and int(rank) >= spell.rank
                ]
                from .warlock import pact_slot

                pact = pact_slot(actor)
                if pact and not pact.isnumeric() and actor.spell_slots.get(pact):
                    rank = actor.classes.get("warlock", 0)
                    pact_rank = min(5, (rank + 1) // 2)
                    if pact_rank >= spell.rank:
                        slots.append(pact_rank)
                # Free-casting features can still offer the spell's base rank.
                slots = sorted(set(slots or [spell.rank]))
        spell_range = info.get("range") if info else None
        if spell_range and spell and "feat:spell-sniper" in actor.feature:
            from .metamagic import traits

            rules = traits(spell)
            if rules.attack and rules.range_kind == "point":
                match = re.search(r"\d+", spell_range)
                if match and int(match[0]) >= 10:
                    spell_range = spell_range[:match.start()] + str(int(match[0]) + 60) + spell_range[match.end():]
        row = dict(
            id=key,
            name=label(key, entry.source, names) or (key if include_text else "战斗行动"),
            form=form,
            rank=spell.rank if spell else None,
            options=OPTIONS.get(key, []),
            range=spell_range,
            sculpt=entry.allows_protection and can_sculpt(actor),
            haste=entry.allows_haste,
            **display_hints(spell, info, entry.allows_protection),
        )
        if include_text:
            if spell:
                row["cast_parameters"] = spell.check(ctx, actor, None, describe=True)
        else:
            row["slots"] = slots
        if spell and not include_text:
            row["feat_payments"] = [
                payment for payment in actor.feat_spell_payments.get(key, ())
                if actor.resources.get(payment, 0)
            ]
            if (
                spell.rank and info and actor.resources.get("feat.ritual-caster.quick", 0)
                and "feat.ritual-caster.quick" not in row["feat_payments"]
            ):
                from app.character_loadout import ritual_spell

                if ritual_spell(info):
                    row["feat_payments"].append("feat.ritual-caster.quick")
        if key in {"item.draw-weapon", "item.stow-weapon"}:
            from .equipment import hand_options

            row["items"] = [
                dict(id=weapon_id, name=weapon_name(weapon_id, weapon) or "武器", quantity=1)
                for weapon_id, weapon in hand_options(actor, key == "item.draw-weapon").items()
            ]
            if "feat:dual-wielder" in actor.feature:
                row["options"] = [
                    item["id"] for item in row["items"]
                    if actor.weapons[item["id"]].hands == 1
                ]
        effects = {"item.drink-healing": "heal", "item.cast-scroll": "scroll",
                   "feat.healer.battle-medic": "healers-kit",
                   "feat.poisoner.coat": "feat-poison",
                   "item.chef-treat": "chef-treat",
                   "item.throw-consumable": "throw-save"}
        if effect := effects.get(key):
            row["items"] = [
                dict(id=item_id, name=item.name, quantity=item.quantity)
                for item_id, item in actor.items.items()
                if item.effect == effect and item.quantity
                and (item.expires_round is None or state.round < item.expires_round)
            ]
        if key == "feat.poisoner.coat":
            from .feats import poison_targets

            row["options"] = poison_targets(actor)
        if key == "item.improvised-attack":
            from .equipment import improvised_objects

            row["items"] = [
                dict(id=item.id, name=item.name, quantity=1)
                for item in improvised_objects(ctx, actor).values()
            ]
        if include_text and info:
            row["rules"] = re.sub(
                r"<[^>]*>", "", info.get("text_zh") or info.get("text", "")
            )[:1700]
        result.append(row)
    return result


def route_rows(state, actor, altitude=None):
    ctx = session.engine().context(state)
    routes = []
    reactors = (
        [
            (
                unit,
                [w.reach for w in combat_weapons(unit).values() if w.mode == "melee"],
            )
            for unit in state.creatures.values()
            if unit.hp
            and unit.reactions
            and not state.allied(unit, actor)
            and sees_creature(state, unit, actor)
        ]
        if f"disengage:{actor.id}" not in state.used_this_turn
        else []
    )
    landing_altitude = actor.altitude if altitude is None else altitude
    for cost, path in movement_routes(
        state, actor, min(actor.movement, 300), altitude=altitude
    ).values():
        try:
            check_move(
                ctx,
                actor,
                MoveFrame(
                    id="preview", actor_id=actor.id, path=path, altitude=altitude
                ),
            )
        except ValueError:
            continue
        warnings = []
        for unit, reaches in reactors:
            distances = [
                at_distance(
                    state, unit.location, actor.location, unit.altitude, actor.altitude
                )
            ]
            distances.extend(
                at_distance(state, unit.location, p, unit.altitude, landing_altitude)
                for p in path
            )
            if any(
                before <= reach < after
                for before, after in zip(distances, distances[1:])
                for reach in reaches
            ):
                warnings.append(unit.name)
        routes.append(
            dict(
                destination=path[-1].model_dump(),
                path=[p.model_dump() for p in path],
                cost=cost,
                opportunity=warnings,
            )
        )
    return routes


def weapon_rows(state, actor):
    from .equipment import attack_variants
    from .actions import checked_weapons

    if actor.familiar and not actor.ranger_beast:
        return []
    return [
        dict(
            id=weapon.id,
            name=weapon_name(weapon.id, weapon) or "武器",
            reach=weapon.reach,
            normal_reach=weapon.normal_reach,
            mode=weapon.mode,
            variants=[
                dict(use=use, two_handed=grip, reach=variant.reach,
                     normal_reach=variant.normal_reach, targets=[
                         unit.id for unit in state.creatures.values()
                         if legal_attack_target(state, actor, unit, variant)
                     ])
                for use, grip, variant in attack_variants(actor, weapon)
            ],
            targets=[
                unit.id
                for unit in state.creatures.values()
                if legal_attack_target(state, actor, unit, weapon)
            ],
        )
        for weapon in checked_weapons(actor, None).values()
        if any(attack_variants(actor, weapon))
    ]


def terrain_view(state):
    terrain = state.terrain
    return {
        **terrain,
        "obstacles": [
            (
                {**wall, "is_open": door.condition == "open"}
                if (door := state.objects.get(f"map:{wall['id']}"))
                else wall
            )
            for wall in terrain["obstacles"]
        ],
        "scene_entities": [],
    }


def stair_edges(terrain, objects=()):
    """Expose actual walkable crossings of a region-level height transition."""
    from app import battlefield as grid

    # Live scene entities moved out of map.scene_entities at combat start.
    # Re-project their current footprints so stair decoration tracks temporary platforms.
    scene = [
        {
            "kind": "passage" if obj.kind == "door" else "bridge" if obj.supports_ground else "barrier",
            "cells": [point.model_dump() for point in obj.footprint],
            "is_open": obj.condition not in {"closed", "locked"},
        }
        for obj in objects
        if not obj.map_obstacle_id and not obj.carried_by and obj.hp != 0
        and obj.condition != "destroyed"
        and (obj.supports_ground or (obj.blocks_movement and obj.condition != "open"))
    ]
    terrain = {**terrain, "scene_entities": scene}
    steps = []
    for transition in terrain["transitions"]:
        lower, upper = sorted(
            (r for r in terrain["regions"] if r["id"] in transition["regions"]),
            key=lambda r: r["elevation_ft"],
        )
        if lower["elevation_ft"] == upper["elevation_ft"]:
            continue
        for y, x, count in lower["runs"]:
            for column in range(x, x + count):
                origin = {"x": column, "y": y}
                if not grid.standable(terrain, origin):
                    continue
                for target in grid.adjacent(terrain, origin):
                    if grid.region(terrain, target)["id"] == upper["id"] and grid.edge(terrain, origin, target, "movement"):
                        steps.append({"from": origin, "to": target})
    return steps


def lighting_rows(state):
    """Ground-level lighting for the browser. Unit visibility is resolved separately."""
    width = state.terrain["width"]
    levels = [brightness(state, cell.location) for cell in state.cells]
    return [levels[start : start + width] for start in range(0, len(levels), width)]


def miniature_form(unit):
    """Project active creature forms for the board without changing the combatant."""
    if unit.beast_form:
        return unit.beast_form.name
    if unit.form:
        return "wolf"
    if unit.ranger_beast:
        return {"land": "wolf", "sea": "shark", "sky": "giant-eagle"}[unit.ranger_beast]
    if unit.familiar:
        return "owl"
    spell, option = unit.summon_spell, unit.summon_option
    if spell == "spell.summon-beast":
        return {"land": "wolf", "water": "shark", "air": "giant-eagle"}.get(option)
    if spell == "spell.summon-undead":
        return {"ghostly": "ghost", "skeletal": "skeleton", "putrid": "zombie"}.get(option)
    if spell == "spell.summon-elemental":
        return option if option in ("air", "water", "fire", "earth") else None
    if spell == "spell.giant-insect":
        return option if option in ("spider", "wasp", "centipede") else "insect"
    if spell == "spell.summon-aberration":
        return option if option in ("beholderkin", "slaad", "mind-flayer") else "aberration"
    return {
        "spell.summon-dragon": "dragon", "spell.summon-fey": "fey",
        "spell.summon-fiend": "fiend", "spell.summon-celestial": "celestial",
        "spell.summon-construct": "construct",
    }.get(spell)


def view(room, state, token=None, *, for_model=False):
    battle = room["combat"]
    actor = session.focus(state)
    focus_controller = session.reserve_controller(state, room)
    host_takeover = session.host_controls(room, state, actor)
    permitted = (
        token == focus_controller
        and battle["active"]
        and not room["busy"]
        and not room["paused"]
    )
    has_turn = permitted and not state.decision
    ctx = session.engine().context(state)
    known = context_names(room, actor)
    pools = sheet_pools(room, actor)
    active = state.current
    rows = (
        action_rows(room, state, actor, ctx, include_text=for_model) if has_turn else []
    )
    can_move = any(row["id"] == "core.move" for row in rows)
    current = state.creatures[actor.id]
    decision = None
    if window := state.decision:
        decision = window.model_dump(exclude={"controller"}, mode="json")
        decision["label"] = rule_name(
            ctx.registry, window.rule_id, known,
            fallback=window.rule_id if for_model else "规则选择",
        )
        if not permitted:
            decision["target_ids"] = []
            decision["option"] = None
        elif not for_model:
            browser_decision(state, actor, window, decision, ctx.registry, known)
    seen = actor
    observers = (
        [actor]
        if for_model or has_turn or (permitted and host_takeover)
        else [
            unit
            for unit in state.creatures.values()
            if unit.hp and not unit.banished and state.controller_for(unit) == token
        ]
    )
    if not observers:
        observers = [
            unit
            for unit in state.creatures.values()
            if unit.side == "party" and unit.hp and not unit.banished
        ]
    visible_ids = {
        u.id
        for u in state.creatures.values()
        if any(
            u is observer
            or (not for_model and state.allied(u, observer))
            or sees_creature(state, observer, u)
            for observer in observers
        )
    }
    companion_ids = {
        c["id"]: c["companion_id"]
        for c in room["characters"]
        if c.get("companion_id") and c["mode"] == "ai"
    } if not for_model else {}
    human_ids = {
        c["id"] for c in room["characters"] if c["mode"] == "human"
    } if not for_model else set()
    terrain = terrain_view(state)
    if not for_model:
        terrain["stair_edges"] = stair_edges(terrain, state.objects.values())
    return dict(
        encounter_id=state.id,
        revision=state.revision,
        phase="rescue" if battle.get("care_mode") else "battle",
        active=battle["active"],
        outcome=battle.get("outcome"),
        outcome_label=OUTCOMES.get(battle.get("outcome")),
        busy=room["busy"],
        paused=room["paused"],
        error=room["error"],
        round=state.round,
        current_id=active.id,
        focus_id=actor.id,
        can_act=permitted,
        host_takeover=host_takeover,
        driver=(
            "human"
            if focus_controller.startswith("player:")
            else "dm" if focus_controller == session.DM else "companion"
        ),
        control_source=state.command_source(actor).id,
        can_fly=bool(can_fly(actor)) if has_turn else False,
        metamagic=list(actor.metamagic) if has_turn else [],
        map=terrain,
        **({} if for_model else {"lighting": lighting_rows(state)}),
        order=state.order,
        units=[
            dict(
                id=u.id,
                name=u.name,
                **({"companion_id": companion_ids[u.id]} if u.id in companion_ids else {}),
                **({"human": True} if u.id in human_ids else {}),
                **({"miniature_form": form} if not for_model and u.id in visible_ids
                   and (form := miniature_form(u)) else {}),
                hp=u.hp,
                max_hp=u.max_hp,
                temp_hp=u.temp_hp,
                ac=u.ac,
                side=u.side,
                allied=state.allied(seen, u),
                position=u.location.model_dump(),
                altitude=u.altitude,
                initiative=u.initiative,
                dead=u.dead,
                banished=u.banished,
                stable=u.stable,
                prone=u.prone,
                visible=u.id in visible_ids,
                conditions=[
                    rule_name(ctx.registry, e.definition_id, fallback="战斗状态")
                    for e in u.buff
                    if e.definition_id.startswith(("condition.", "spell."))
                ],
                controlled=(
                    focus_controller == token if u is actor else state.controller_for(u) == token
                ),
                distance=at_distance(
                    state, seen.location, u.location, seen.altitude, u.altitude
                ),
            )
            for u in state.creatures.values()
            if not for_model or u.id in visible_ids or state.allied(seen, u)
        ],
        objects=[
            dict(
                id=o.id,
                name=o.name,
                condition=o.condition,
                hp=o.hp,
                ac=o.ac,
                map_obstacle=bool(o.map_obstacle_id),
                position=o.location.model_dump(),
                cells=[p.model_dump() for p in o.footprint],
                carried_by=o.carried_by,
                **({} if for_model else {
                    "display_kind": "door" if o.kind == "door" else "bridge" if o.supports_ground
                    else "barrier" if o.blocks_movement else o.kind,
                }),
                interactions=list(object_options(ctx, actor, o)) if has_turn else [],
                **(
                    {"interaction_labels": {
                        key: interaction_name(key, index)
                        for index, key in enumerate(o.interactions)
                    }}
                    if not for_model and has_turn else {}
                ),
            )
            for o in state.objects.values()
            if o.condition != "destroyed"
        ],
        zones=[
            dict(
                id=z.effect.instance_id,
                label=rule_name(
                    ctx.registry, z.effect.spell_id or z.effect.definition_id, fallback="战斗区域"
                ),
                cells=[p.model_dump() for p in z.cells],
                center=z.center.model_dump() if z.center else None,
            )
            for z in state.zones
        ],
        budget=dict(
            actions=current.actions,
            bonus_actions=current.bonus_actions,
            reactions=current.reactions,
            movement=current.movement,
            extra_attacks=max(
                current.summon_attacks,
                current.fighter_attacks,
                current.ranger_attacks,
                current.monk_attacks,
                current.bard_attacks,
                current.paladin_attacks,
            ),
        ),
        spell_slots=current.spell_slots,
        **slot_details(room, actor, current.spell_slots),
        resources=(
            {
                k: resource_row(k, v, known, pools)
                for k, v in current.resources.items()
            }
            if permitted
            else {}
        ),
        decisions=decision,
        actions=rows,
        weapons=weapon_rows(state, actor) if has_turn else [],
        reachable=route_rows(state, actor) if can_move else [],
        end_conditions=battle["end_conditions"],
        events=(
            [e for e in room["combat_v2"]["events"] if e["kind"] not in {"action_used", "turn_started"}][-100:]
            if for_model
            else browser_events(room, state, ctx.registry)
        ),
    )
