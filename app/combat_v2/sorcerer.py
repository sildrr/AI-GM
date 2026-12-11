"""Sorcerer resources, subclass actions and shared event handlers."""

from .actions import check_turn, forced_move, movement_routes
from .d20 import ask
from .effects import (
    buff,
    clear_matching,
    disabled,
    drop_concentration,
    has,
    has_concentration_effect,
    save,
)
from .geometry import at_distance, open_cell, sees_creature, separated, visible
from .metamagic import INNATE, POINTS, charisma, level, sorcerer_spell
from .registry import Action, Buff, DamageFilter
from .state import CastFrame

INNATE_ACTION = "sorcerer.innate_sorcery"
RESTORATION = "sorcerer.sorcerous_restoration"
CREATE_SLOT = "sorcerer.font.create_slot"
TO_POINTS = "sorcerer.font.convert_slot"
BALANCE = "sorcerer.clockwork.restore_balance"
BASTION = "sorcerer.clockwork.bastion_of_law"
BASTION_EFFECT = BASTION + ".ward"
TRANCE = "sorcerer.clockwork.trance_of_order"
CAVALCADE = "sorcerer.clockwork.clockwork_cavalcade"
TIDES = "sorcerer.wild.tides_of_chaos"
BEND = "sorcerer.wild.bend_luck"
TAMED = "sorcerer.wild.tamed_surge"
PSIONIC = "sorcerer.aberrant.psionic_sorcery"
FLESH = "sorcerer.aberrant.revelation_in_flesh"
FLESH_ESCAPE = FLESH + ".escape"
IMPLOSION = "sorcerer.aberrant.warping_implosion"
WINGS = "sorcerer.draconic.dragon_wings"
DRAGON = "spell.summon-dragon"
DRAGON_FREE = "sorcerer.draconic.dragon_companion"
RESET = "sorcerer.restore_subclass_feature"
END_WINGS = WINGS + ".dismiss"
SLOT_TABLE = {1: (2, 2), 2: (3, 3), 3: (5, 5), 4: (6, 7), 5: (7, 9)}
SUBCLASSES = {
    "aberrant": {
        3: "arms-of-hadar calm-emotions detect-thoughts dissonant-whispers mind-sliver",
        5: "hunger-of-hadar sending",
        7: "evard-s-black-tentacles summon-aberration",
        9: "rary-s-telepathic-bond telekinesis",
    },
    "clockwork": {
        3: "aid alarm lesser-restoration protection-from-evil-and-good",
        5: "dispel-magic protection-from-energy",
        7: "freedom-of-movement summon-construct",
        9: "greater-restoration wall-of-force",
    },
    "draconic": {
        3: "alter-self chromatic-orb command dragon-s-breath",
        5: "fear fly",
        7: "arcane-eye charm-monster",
        9: "legend-lore summon-dragon",
    },
    "wild": {},
}


def subclass_key(value):
    key = (
        (value or "")
        .removesuffix("-sorcery")
        .removesuffix("-magic")
        .removesuffix("-bloodline")
    )
    return key if key in SUBCLASSES else None


def subclass(unit, key, minimum):
    return level(unit) >= minimum and subclass_key(unit.sorcerer_subclass) == key


def known_at(key, rank):
    return {
        spell
        for minimum, row in SUBCLASSES.get(key, {}).items()
        if rank >= minimum
        for spell in row.split()
    }


def pools(key, rank, mod):
    yield INNATE_ACTION, "先天术法", 2, 0
    if rank >= 2:
        yield POINTS, "术法点", rank, 0
    if rank >= 5:
        yield RESTORATION, "术法复苏", 1, 0
    for name, minimum, resource, label, amount in (
        ("clockwork", 3, BALANCE, "复归平衡", max(1, mod)),
        ("clockwork", 14, TRANCE, "序列意识", 1),
        ("clockwork", 18, CAVALCADE, "时械矩阵", 1),
        ("wild", 3, TIDES, "混沌之潮", 1),
        ("wild", 18, TAMED, "驯服浪涌", 1),
        ("aberrant", 18, IMPLOSION, "扭曲爆裂", 1),
        ("draconic", 14, WINGS, "龙翼", 1),
        ("draconic", 18, DRAGON_FREE, "龙伴", 1),
    ):
        if subclass_key(key) == name and rank >= minimum:
            yield resource, label, amount, 0


def effect_key(key):
    return key + ".effect"


def check(ctx, unit, minimum, *, group=None, budget=None, resource=None, cost=1):
    check_turn(ctx, unit)
    if level(unit) < minimum or group and not subclass(unit, group, minimum):
        raise ValueError("术士等级或子职不足")
    if (
        budget
        and not getattr(unit, budget)
        or resource
        and unit.resources.get(resource, 0) < cost
    ):
        raise ValueError("动作或术法资源不足")


def check_innate(ctx, unit, frame):
    check(ctx, unit, 1, budget="bonus_actions")
    if has(unit, INNATE) or (
        not unit.resources.get(INNATE_ACTION)
        and (level(unit) < 7 or unit.resources.get(POINTS, 0) < 2)
    ):
        raise ValueError("先天术法正在生效或次数不足")


def innate(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    free_uses = unit.resources.get(INNATE_ACTION)
    ctx.spend(
        frame,
        unit,
        action="bonus_actions",
        resource=INNATE_ACTION if free_uses else POINTS,
        resource_amount=1 if free_uses else 2,
    )
    buff(ctx, frame, unit, INNATE, seconds=60)
    ctx.finish()


def check_create(ctx, unit, frame):
    check(ctx, unit, 2, budget="bonus_actions")
    ranks = [
        rank
        for rank, (cost, minimum) in SLOT_TABLE.items()
        if level(unit) >= minimum and unit.resources.get(POINTS, 0) >= cost
    ]
    if not ranks or frame and frame.slot not in ranks:
        raise ValueError("请选择可创建的法术位环阶")


def create(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    rank = str(frame.slot)
    ctx.spend(
        frame,
        unit,
        action="bonus_actions",
        resource=POINTS,
        resource_amount=SLOT_TABLE[frame.slot][0],
    )
    unit.spell_slots[rank] = unit.spell_slots.get(rank, 0) + 1
    unit.created_slots[rank] = unit.created_slots.get(rank, 0) + 1
    ctx.emit("created_spell_slot", frame, owner=unit.id, rank=frame.slot)
    ctx.finish()


def check_convert(ctx, unit, frame):
    check(ctx, unit, 2)
    if (
        unit.resources.get(POINTS, 0) >= level(unit)
        or not any(unit.spell_slots.values())
        or (frame and (not frame.slot or not unit.spell_slots.get(str(frame.slot))))
    ):
        raise ValueError("术法点已满或所选法术位不可用")


def convert(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, slot=str(frame.slot))
    unit.resources[POINTS] = min(
        level(unit), unit.resources.get(POINTS, 0) + frame.slot
    )
    ctx.emit(
        "recovered_resource",
        frame,
        owner=unit.id,
        resource=POINTS,
        remaining=unit.resources[POINTS],
    )
    ctx.finish()


def psionic_eligible(unit, spell_id, rank):
    return (
        rank > 0
        and subclass(unit, "aberrant", 6)
        and spell_id.removeprefix("spell.") in known_at("aberrant", level(unit))
        and unit.resources.get(POINTS, 0) >= rank
    )


def innate_dc(ctx, frame, source, dc):
    from .metamagic import active_cast

    cast = active_cast(ctx, frame)
    if cast and has(source, INNATE) and sorcerer_spell(source, cast.spell_id):
        return dc + 1
    return dc


def innate_attack(ctx, frame, unit):
    return bool(has(unit, INNATE) and sorcerer_spell(unit, frame.spell_id))


def distance(ctx, a, b):
    return at_distance(ctx.state, a.location, b.location, a.altitude, b.altitude)


def d20_mode(ctx, frame, unit, purpose, advantage, disadvantage, minimum):
    if has(unit, effect_key(TRANCE)):
        minimum = max(10, minimum)
    target = ctx.state.creatures.get(getattr(frame, "target_id", None))
    if purpose == "attack" and target and has(target, effect_key(TRANCE)) and advantage:
        advantage = False
    if not ctx.journal:
        return advantage, disadvantage, minimum
    if (
        subclass(unit, "wild", 3)
        and not advantage
        and unit.resources.get(TIDES)
        and not disabled(unit)
    ):
        if ask(ctx, frame, unit, TIDES, unit, purpose):
            ctx.spend(frame, unit, resource=TIDES)
            advantage = True
    if advantage != disadvantage:
        for key in ctx.state.order:
            owner = ctx.state.creatures[key]
            if (
                subclass(owner, "clockwork", 3)
                and not disabled(owner)
                and owner.reactions
                and owner.resources.get(BALANCE)
                and distance(ctx, owner, unit) <= 60
                and sees_creature(ctx.state, owner, unit)
                and ask(ctx, frame, owner, BALANCE, unit, purpose)
            ):
                ctx.spend(frame, owner, action="reactions", resource=BALANCE)
                advantage = disadvantage = False
                break
    return advantage, disadvantage, minimum


def d20_after(ctx, frame, unit, purpose, natural):
    if not ctx.journal:
        return 0
    result = 0
    for key in ctx.state.order:
        owner = ctx.state.creatures[key]
        if (
            owner is unit
            or not subclass(owner, "wild", 6)
            or disabled(owner)
            or not owner.reactions
            or not owner.resources.get(POINTS)
            or not sees_creature(ctx.state, owner, unit)
        ):
            continue
        choice = ask(
            ctx,
            frame,
            owner,
            BEND,
            unit,
            purpose,
            option=str(natural),
            target_ids=("add", "subtract"),
        )
        if choice:
            ctx.spend(frame, owner, action="reactions", resource=POINTS)
            amount = ctx.roll(frame, 4, BEND)
            result += amount if choice == "add" else -amount
    return result


def check_bastion(ctx, unit, frame):
    check(ctx, unit, 6, group="clockwork", budget="actions", resource=POINTS)
    if frame:
        from .casting import targets

        targets(ctx, frame, 30)
        if not 1 <= (frame.dice_count or 0) <= min(5, unit.resources[POINTS]):
            raise ValueError("律令之壁需要1至5枚防护骰")


def bastion(ctx, frame):
    source = ctx.state.creatures[frame.actor_id]
    ctx.spend(
        frame,
        source,
        action="actions",
        resource=POINTS,
        resource_amount=frame.dice_count,
    )
    for unit in ctx.state.creatures.values():
        clear_matching(
            ctx,
            frame,
            unit,
            lambda e: e.definition_id == BASTION_EFFECT and e.source_id == source.id,
        )
    buff(
        ctx,
        frame,
        ctx.state.creatures[frame.targets[0]],
        BASTION_EFFECT,
        option=str(frame.dice_count),
    )
    ctx.finish()


def ward_damage(ctx, frame, target, amount):
    if not ctx.journal or not amount:
        return amount
    for effect in list(target.buff):
        if effect.definition_id != BASTION_EFFECT or not amount:
            continue
        available = int(effect.option)
        choice = ask(
            ctx,
            frame,
            target,
            BASTION,
            target,
            "reduce-damage",
            option=str(amount),
            target_ids=[str(i) for i in range(1, available + 1)],
        )
        if choice:
            used = int(choice)
            effect.option = str(available - used)
            amount = max(
                0, amount - sum(ctx.roll(frame, 8, BASTION) for _ in range(used))
            )
            if available == used:
                clear_matching(ctx, frame, target, lambda e: e is effect)
    return amount


def check_trance(ctx, unit, frame):
    check(ctx, unit, 14, group="clockwork", budget="bonus_actions", resource=TRANCE)


def trance(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions", resource=TRANCE)
    buff(ctx, frame, unit, effect_key(TRANCE), seconds=60)
    ctx.finish()


def matrix_area(ctx, frame):
    from .area_spells import make_area

    shape = make_area(
        ctx, frame.model_copy(update={"targets": []}), "cube", 30, cast_range=25
    )
    if not shape.reaches(ctx.state, ctx.state.creatures[frame.actor_id].location):
        raise ValueError("立方区域必须从术士所在格延伸")
    return shape


def check_cavalcade(ctx, unit, frame):
    check(ctx, unit, 18, group="clockwork", budget="actions", resource=CAVALCADE)
    if frame:
        area = matrix_area(ctx, frame)
        if sum(frame.allocations.values()) > 100 or any(
            hp < 1 for hp in frame.allocations.values()
        ):
            raise ValueError("时械矩阵的治疗总量不能超过100")
        for key in set(frame.targets) | frame.allocations.keys():
            entity = ctx.state.creatures.get(key) or ctx.state.objects.get(key)
            if not entity or not area.reaches(
                ctx.state, entity.location, getattr(entity, "altitude", 0)
            ):
                raise ValueError("目标不在时械矩阵内")
            if key in frame.allocations and key not in ctx.state.creatures:
                raise ValueError("物件使用修复效果")


def cavalcade(ctx, frame):
    source = ctx.state.creatures[frame.actor_id]
    area = matrix_area(ctx, frame)
    ctx.spend(frame, source, action="actions", resource=CAVALCADE)
    for key, hp in frame.allocations.items():
        ctx.heal(frame, ctx.state.creatures[key], hp)
    for obj in ctx.state.objects.values():
        if obj.max_hp is not None and area.reaches(
            ctx.state, obj.location, object_id=obj.id
        ):
            obj.hp = obj.max_hp
            if obj.condition == "destroyed":
                obj.condition = "intact"
            ctx.emit("repair", frame, target=obj.id, hp=obj.hp)
    for key in frame.targets:
        if unit := ctx.state.creatures.get(key):
            clear_matching(
                ctx,
                frame,
                unit,
                lambda e: e.spell_id and e.spell_rank is not None and e.spell_rank <= 6,
            )
            if unit.summon_spell and unit.summon_rank <= 6 and unit.hp:
                unit.hp = 0
                owner = ctx.state.creatures[unit.summoner]
                if owner.concentration == unit.summon_cast:
                    drop_concentration(ctx, frame, owner)
        else:
            obj = ctx.state.objects[key]
            obj.light[:] = [
                e for e in obj.light if e.spell_rank is None or e.spell_rank > 6
            ]
    for unit in ctx.state.creatures.values():
        if (
            unit.concentration
            and not unit.ritual
            and not has_concentration_effect(ctx.state, unit.concentration)
        ):
            drop_concentration(ctx, frame, unit)
    ctx.finish()


FLESH_OPTIONS = {"swim", "fly", "see", "squeeze"}


def flesh_has(unit, key):
    return any(
        e.definition_id == effect_key(FLESH) and key in e.option.split(",")
        for e in unit.buff
    )


def check_flesh(ctx, unit, frame):
    check(ctx, unit, 14, group="aberrant", budget="bonus_actions", resource=POINTS)
    if frame:
        choices = (frame.option or "").split(",")
        if (
            not set(choices) <= FLESH_OPTIONS
            or len(choices) != len(set(choices))
            or len(choices) > unit.resources[POINTS]
        ):
            raise ValueError("请选择可支付且不重复的血肉启示选项")


def flesh(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(
        frame,
        unit,
        action="bonus_actions",
        resource=POINTS,
        resource_amount=len(frame.option.split(",")),
    )
    buff(ctx, frame, unit, effect_key(FLESH), option=frame.option)
    ctx.finish()


def escape_effects(unit):
    return [
        e
        for e in unit.buff
        if e.definition_id in {"condition.restrained", "condition.grappled"}
        and not e.spell_id
    ]


def check_escape(ctx, unit, frame):
    check(ctx, unit, 14, group="aberrant")
    effects = escape_effects(unit)
    if (
        not flesh_has(unit, "squeeze")
        or (unit.speed - unit.movement_spent < 5)
        or not effects
    ):
        raise ValueError("需要非魔法束缚或受擒状态及5尺移动力")
    if frame and frame.option not in {e.instance_id for e in effects}:
        raise ValueError("请选择要脱离的效果")


def escape(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    unit.movement_spent += 5
    clear_matching(ctx, frame, unit, lambda e: e.instance_id == frame.option)
    ctx.finish()


def check_implosion(ctx, unit, frame):
    check(ctx, unit, 18, group="aberrant", budget="actions", resource=IMPLOSION)
    if frame and (
        not frame.point
        or not open_cell(ctx.state, frame.point)
        or at_distance(ctx.state, unit.location, frame.point, unit.altitude) > 120
        or not visible(ctx.state, unit, frame.point)
    ):
        raise ValueError("请选择120尺内可见的空格")


def implosion(ctx, frame):
    from .spells.level_02.step import teleport

    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="actions", resource=IMPLOSION)
    origin, z = teleport(ctx, frame, unit, frame.point)
    amount = None
    for target in list(ctx.state.creatures.values()):
        if (
            target is unit
            or target.banished
            or not target.hp
            or at_distance(ctx.state, origin, target.location, z, target.altitude) > 30
            or separated(ctx.state, origin, target.location)
        ):
            continue
        from .spells.level_05.control import save_damage

        passed = save(ctx, frame, target, "str", unit.spell_dc, magical=True)
        if amount is None:
            amount = sum(ctx.roll(frame, 10, IMPLOSION) for _ in range(3))
        ctx.damage(
            frame, target, save_damage(ctx, target, passed, amount), damage_type="force"
        )
        if not passed and target.hp:

            def separation(point):
                return at_distance(ctx.state, origin, point, z, target.altitude)

            routes = movement_routes(
                ctx.state,
                target,
                40,
                can_step=lambda a, b: separation(b) < separation(a),
            )
            if routes:
                _, path = min(
                    routes.values(),
                    key=lambda r: (separation(r[1][-1]), r[0], r[1][-1].key()),
                )
                forced_move(ctx, frame, target, path)
    ctx.finish()


def check_wings(ctx, unit, frame):
    check(ctx, unit, 14, group="draconic", budget="bonus_actions", resource=WINGS)


def wings(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions", resource=WINGS)
    buff(ctx, frame, unit, effect_key(WINGS))
    ctx.finish()


def check_end_wings(ctx, unit, frame):
    check(ctx, unit, 14, group="draconic")
    if not has(unit, effect_key(WINGS)):
        raise ValueError("龙翼尚未展开")


def end_wings(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    clear_matching(ctx, frame, unit, lambda e: e.definition_id == effect_key(WINGS))
    ctx.finish()


RESETTABLE = {
    TRANCE: ("clockwork", 14, 5),
    CAVALCADE: ("clockwork", 18, 7),
    IMPLOSION: ("aberrant", 18, 5),
    WINGS: ("draconic", 14, 3),
}


def check_reset(ctx, unit, frame):
    check(ctx, unit, 14)
    available = [
        key
        for key, (group, rank, cost) in RESETTABLE.items()
        if subclass(unit, group, rank)
        and not unit.resources.get(key)
        and unit.resources.get(POINTS, 0) >= cost
    ]
    if not available or frame and frame.option not in available:
        raise ValueError("未找到可用术法点恢复的特性")


def reset(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, resource=POINTS, resource_amount=RESETTABLE[frame.option][2])
    unit.resources[frame.option] = 1
    ctx.emit("recovered_resource", frame, owner=unit.id, resource=frame.option)
    ctx.finish()


def affinity_damage(ctx, frame, unit, kind, amount):
    cast = getattr(frame, "spell_id", None)
    if not cast or not subclass(unit, "draconic", 6) or unit.sorcerer_affinity != kind:
        return amount
    from .metamagic import active_cast

    origin = active_cast(ctx, frame)
    marker = f"elemental-affinity:{origin.id if origin else frame.id}"
    if marker not in ctx.state.used_this_turn:
        ctx.state.used_this_turn.append(marker)
        return max(0, amount + charisma(unit))
    return amount


SORCERER_ACTIONS = (
    Action(
        INNATE_ACTION,
        "feature:sorcerer-1-innate-sorcery",
        check_innate,
        innate,
        CastFrame,
    ),
    Action(
        CREATE_SLOT, "feature:sorcerer-2-font-of-magic", check_create, create, CastFrame
    ),
    Action(
        TO_POINTS, "feature:sorcerer-2-font-of-magic", check_convert, convert, CastFrame
    ),
    Action(
        BASTION,
        "feature:clockwork-sorcery-6-bastion-of-law",
        check_bastion,
        bastion,
        CastFrame,
    ),
    Action(
        TRANCE,
        "feature:clockwork-sorcery-14-trance-of-order",
        check_trance,
        trance,
        CastFrame,
    ),
    Action(
        CAVALCADE,
        "feature:clockwork-sorcery-18-clockwork-cavalcade",
        check_cavalcade,
        cavalcade,
        CastFrame,
    ),
    Action(
        FLESH,
        "feature:aberrant-sorcery-14-revelation-in-flesh",
        check_flesh,
        flesh,
        CastFrame,
    ),
    Action(
        FLESH_ESCAPE,
        "feature:aberrant-sorcery-14-revelation-in-flesh",
        check_escape,
        escape,
        CastFrame,
    ),
    Action(
        IMPLOSION,
        "feature:aberrant-sorcery-18-warping-implosion",
        check_implosion,
        implosion,
        CastFrame,
    ),
    Action(
        WINGS, "feature:draconic-sorcery-14-dragon-wings", check_wings, wings, CastFrame
    ),
    Action(
        END_WINGS,
        "feature:draconic-sorcery-14-dragon-wings",
        check_end_wings,
        end_wings,
        CastFrame,
    ),
    Action(RESET, "feature:sorcerer", check_reset, reset, CastFrame),
)
SORCERER_BUFFS = tuple(
    Buff(k, k)
    for k in (
        INNATE,
        BASTION_EFFECT,
        effect_key(TRANCE),
        effect_key(FLESH),
        effect_key(WINGS),
    )
)
SORCERER_DAMAGE = (
    DamageFilter(
        BASTION + ".damage", "feature:clockwork-sorcery-6-bastion-of-law", ward_damage
    ),
)
