"""Level 1 spell effects."""

from __future__ import annotations

from ..level_05.control import save_damage
from collections import Counter
from functools import partial

from app.battlefield import center

from ... import wizard
from ...actions import actor_for, check_turn, legal_attack_target, reveal
from ...casting import (
    Spell,
    check_self,
    heal_with_dice,
    spell_damage,
    spend_spell_slot,
    targets,
)
from ...d20 import ask
from ...druid_traits import can_cast
from ...effects import (
    BLESS,
    GREASE,
    LAUGHTER,
    buff,
    clear_matching,
    disabled,
    drop_concentration,
    effect_expiry,
    has,
    movement_budget,
    save,
    trigger_zones,
)
from ...geometry import at_distance, cell_at
from ...metamagic import SpellTraits, active_cast, damage_roll, traits
from ...registry import Action, Buff, Decision, Rule
from ...state import CastFrame, Effect, MoveFrame, Weapon, Zone

FAERIE = "spell.faerie-fire.effect"


def inflict(ctx, frame):
    owner = ctx.state.creatures[frame.actor_id]
    target = targets(ctx, frame, 5, requires_sight=False)[0]
    amount = damage_roll(ctx, frame, [10] * (frame.slot + 1), "damage")
    if save(ctx, frame, target, "con", owner.spell_dc, spell=True):
        amount //= 2
    ctx.damage(frame, target, amount, damage_type="necrotic", spell=True)


def faerie(ctx, frame):
    from ...area_spells import make_area, area_creatures

    area = make_area(ctx, frame, "cube", 20)
    unit = ctx.state.creatures[frame.actor_id]
    for target in area_creatures(ctx.state, area):
        if not save(ctx, frame, target, "dex", unit.spell_dc, spell=True):
            buff(ctx, frame, target, FAERIE, seconds=60, concentration=True)
    for obj in ctx.state.objects.values():
        if not obj.carried_by and area.reaches(
            ctx.state, obj.location, object_id=obj.id
        ):
            effect = Effect(
                instance_id=f"{frame.id}:{obj.id}:faerie",
                definition_id=FAERIE,
                source_id=unit.id,
                concentration_id=frame.id,
                spell_id=frame.spell_id,
                spell_rank=frame.slot,
                expires_round=ctx.state.round + 10,
            )
            obj.light[:] = [
                e
                for e in obj.light
                if e.definition_id != FAERIE or e.source_id != unit.id
            ]
            obj.light.append(effect)


def check_faerie(ctx, frame):
    from ...area_spells import make_area

    make_area(ctx, frame, "cube", 20)


def can_shield(ctx, frame, owner):
    from ..level_08.protection import can_use_magic
    from ..level_02.areas import blocks_verbal

    return (
        owner.id == frame.target_id
        and frame.hit
        and not disabled(owner)
        and can_use_magic(owner)
        and can_cast(owner, SHIELD)
        and not blocks_verbal(ctx.state, owner)
        and f"spellslot:{owner.id}" not in ctx.state.used_this_turn
        and owner.reactions > 0
        and owner.spell_slots.get("1", 0) > 0
    )


def shield(ctx, frame, owner):
    end_sanctuary(ctx, frame, owner)
    reveal(ctx, frame, owner, "verbal_spell")
    spend_spell_slot(ctx, frame, owner, 1, SHIELD, budget="reactions")
    ctx.refresh_self_buff(frame, owner, SHIELD_BUFF, spell_id=SHIELD, rank=1)
    ctx.adjudicate(frame)
    ctx.emit("attack_rejudged", frame, rule_id=SHIELD, hit=frame.hit, total=frame.total)


def shield_ac(owner):
    return 5


AGATHYS = "spell.armor-of-agathys"
FROST_ARMOR = AGATHYS + ".effect"
SANCTUARY = "spell.sanctuary"
WARD = SANCTUARY + ".effect"
LONGSTRIDER = "spell.longstrider"
STRIDER = LONGSTRIDER + ".effect"
RETREAT = "spell.expeditious-retreat"
RETREATING = RETREAT + ".effect"
RETREAT_DASH = RETREAT + ".dash"
FAVOR = "spell.divine-favor"
FAVORED = FAVOR + ".effect"
HEROISM = "spell.heroism"
HEROIC = HEROISM + ".effect"
BANE = "spell.bane"
BANED = BANE + ".effect"
WHISPERS = "spell.dissonant-whispers"
NO_REACTIONS = "spell.arms-of-hadar.no_reactions"
DAMAGE_SPELLS = {
    "spell.magic-missile",
    "spell.inflict-wounds",
    WHISPERS,
    "spell.witch-bolt",
    "spell.blight",
    "spell.finger-of-death",
    "spell.toll-the-dead",
    "spell.mind-sliver",
    "spell.sacred-flame",
}


def current_effect(unit, key):
    return next(
        (effect for effect in reversed(unit.buff) if effect.definition_id == key), None
    )


def self_buff(ctx, frame, *, key, seconds, concentration=False):
    buff(
        ctx,
        frame,
        actor_for(ctx, frame),
        key,
        seconds=seconds,
        concentration=concentration,
    )


def agathys(ctx, frame):
    caster = actor_for(ctx, frame)
    ctx.grant_temp_hp(frame, caster, 5 * frame.slot)
    buff(ctx, frame, caster, FROST_ARMOR, seconds=3600, dc=5 * frame.slot)


def armor_retaliation(ctx, frame, attacker, target, amount):
    if amount and attacker.hp:
        cast = CastFrame(id=frame.id + ":agathys", actor_id=target.id, spell_id=AGATHYS)
        ctx.damage(cast, attacker, amount, damage_type="cold", spell=True)


def refresh_armor(ctx, frame, unit):
    if not unit.temp_hp:
        clear_matching(ctx, frame, unit, lambda e: e.definition_id == FROST_ARMOR)


def check_sanctuary(ctx, frame):
    targets(ctx, frame, 30)


def sanctuary(ctx, frame):
    target = targets(ctx, frame, 30)[0]
    buff(ctx, frame, target, WARD, seconds=60, dc=actor_for(ctx, frame).spell_dc)


def end_sanctuary(ctx, frame, unit):
    if unit and has(unit, WARD):
        clear_matching(ctx, frame, unit, lambda effect: effect.definition_id == WARD)


def ward_allows(ctx, frame, actor, target):
    effect = current_effect(target, WARD)
    return actor is target or not effect or save(ctx, frame, actor, "wis", effect.dc)


def redirect_attack(ctx, frame, actor, target, weapon):
    from ..level_04.vine import VINE

    cast = active_cast(ctx, frame)
    if cast and target.id in cast.sanctuary_targets:
        return target
    tried = {target.id}
    while not ward_allows(ctx, frame, actor, target):
        # A reaction attack already specified the moving creature as its target.
        if frame.opportunity or frame.confused_strike or frame.spell_id == VINE:
            choices = []
        elif frame.spell_id == "spell.chromatic-orb" and cast:
            from .attacks import orb_candidates

            choices = orb_candidates(ctx, frame, caster=actor, excluded=tried)
        else:
            choices = [
                unit.id
                for unit in ctx.state.creatures.values()
                if unit.id not in tried
                and legal_attack_target(ctx.state, actor, unit, weapon)
            ]
        choice = (
            ask(
                ctx,
                frame,
                actor,
                SANCTUARY,
                target,
                "redirect-attack",
                target_ids=choices,
            )
            if choices and ctx.journal
            else None
        )
        if not choice:
            ctx.emit("sanctuary_prevented", frame, target=target.id)
            return None
        if cast and frame.spell_id == "spell.chromatic-orb":
            cast.orb_targets[cast.orb_targets.index(target.id)] = choice
        target = ctx.state.creatures[choice]
        tried.add(choice)
    return target


def redirect_spell(ctx, frame, spell):
    info = traits(spell)
    direct_damage = spell.id != "spell.power-word-kill" and (
        spell.id in DAMAGE_SPELLS or info.damage and not info.attack
    )
    if frame.point is not None or not frame.targets or not direct_damage:
        return True
    caster = actor_for(ctx, frame)
    for original in tuple(dict.fromkeys(frame.targets)):
        target = ctx.state.creatures.get(original)
        if target is None:
            continue
        tried = set(frame.targets)
        while not ward_allows(ctx, frame, caster, target):
            choices = []
            for candidate in ctx.state.creatures:
                if candidate in tried:
                    continue
                alternate = [
                    candidate if key == target.id else key for key in frame.targets
                ]
                try:
                    spell.validate(ctx, frame.model_copy(update={"targets": alternate}))
                except ValueError:
                    continue
                choices.append(candidate)
            answer = (
                ask(
                    ctx,
                    frame,
                    caster,
                    SANCTUARY,
                    target,
                    "redirect-spell",
                    target_ids=choices,
                )
                if choices and ctx.journal
                else None
            )
            if not answer:
                ctx.emit("sanctuary_prevented", frame, target=target.id)
                return False
            frame.targets = [
                answer if key == target.id else key for key in frame.targets
            ]
            target = ctx.state.creatures[answer]
            tried.add(answer)
        frame.sanctuary_targets.append(target.id)
    return True


def touch_group(ctx, frame, *, willing=False):
    return targets(
        ctx, frame, 5, maximum=frame.slot, willing=willing, requires_sight=False
    )


def longstrider(ctx, frame):
    for unit in touch_group(ctx, frame):
        buff(ctx, frame, unit, STRIDER, seconds=3600)


def dash(ctx, frame, actor):
    actor.dashes += 1
    actor.movement = movement_budget(actor)
    ctx.emit("dash", frame, actor=actor.id, movement=actor.movement)


def retreat(ctx, frame):
    actor = actor_for(ctx, frame)
    buff(ctx, frame, actor, RETREATING, seconds=600, concentration=True)
    dash(ctx, frame, actor)


def check_retreat_dash(ctx, actor, frame):
    check_turn(ctx, actor)
    if not actor.bonus_actions or not has(actor, RETREATING):
        raise ValueError("需要维持脚底抹油，并有一个附赠动作")


def retreat_dash(ctx, frame):
    actor = actor_for(ctx, frame)
    ctx.spend(frame, actor, action="bonus_actions")
    dash(ctx, frame, actor)
    ctx.finish()


def heroism(ctx, frame):
    for unit in touch_group(ctx, frame, willing=True):
        caster = actor_for(ctx, frame)
        buff(
            ctx,
            frame,
            unit,
            HEROIC,
            seconds=60,
            concentration=True,
            dc=max(0, caster.spell_modifier),
        )


def bane_targets(ctx, frame):
    return targets(ctx, frame, 30, maximum=frame.slot + 2)


def bane(ctx, frame):
    for unit in bane_targets(ctx, frame):
        if not save(
            ctx, frame, unit, "cha", actor_for(ctx, frame).spell_dc, spell=True
        ):
            buff(ctx, frame, unit, BANED, seconds=60, concentration=True)


def bane_penalty(ctx, frame, unit):
    return ctx.roll(frame, 4, BANE) if has(unit, BANED) else 0


def whispers_targets(ctx, frame):
    return targets(ctx, frame, 60)


def whispers(ctx, frame):
    from ...actions import movement_routes
    from ...effects import speed
    from ...casting import spell_damage

    caster = actor_for(ctx, frame)
    target = whispers_targets(ctx, frame)[0]
    passed = save(ctx, frame, target, "wis", caster.spell_dc, spell=True)
    amount = spell_damage(ctx, frame, [6] * (frame.slot + 2), "damage")
    ctx.damage(
        frame,
        target,
        save_damage(ctx, target, passed, amount),
        damage_type="psychic",
        spell=True,
    )
    if passed or disabled(target) or not target.reactions or not speed(target):
        return

    def distance(position):
        return at_distance(
            ctx.state, caster.location, position, caster.altitude, target.altitude
        )

    routes = movement_routes(
        ctx.state,
        target,
        speed(target),
        can_step=lambda a, b: distance(b) >= distance(a),
        avoid_hazards=True,
    )
    if routes:
        _, path = max(
            routes.values(), key=lambda route: (distance(route[1][-1]), -route[0])
        )
        ctx.spend(frame, target, action="reactions")
        ctx.state.reaction_moves.append(
            MoveFrame(
                id=frame.id + ":flee",
                actor_id=target.id,
                path=path,
                free_movement=speed(target),
            )
        )


def start_turn(ctx, frame, unit):
    effect = current_effect(unit, HEROIC)
    if effect and unit.hp:
        ctx.grant_temp_hp(frame, unit, effect.dc, source=HEROIC)


def expired_buffs(unit, removed):
    if (
        unit.temp_hp_source == HEROIC
        and any(effect.definition_id == HEROIC for effect in removed)
        and not has(unit, HEROIC)
    ):
        unit.temp_hp = 0
        unit.temp_hp_source = None


SHIELD = "spell.shield"
SHIELD_BUFF = "spell.shield.ac"
MISSILE_SHIELD = "spell.shield.magic_missile"


def missiles(ctx, frame):
    from ..level_02.areas import blocks_verbal
    from ..level_08.protection import can_use_magic

    for key, count in Counter(frame.targets).items():
        unit = ctx.state.creatures[key]
        if has(unit, SHIELD_BUFF) or has(unit, "sorcerer.wild.surge.shield"):
            continue
        if (
            key not in frame.missile_targets
            and SHIELD in unit.feature
            and not disabled(unit)
            and can_use_magic(unit)
            and can_cast(unit, SHIELD)
            and not blocks_verbal(ctx.state, unit)
            and unit.reactions
            and unit.spell_slots.get("1", 0)
            and f"spellslot:{unit.id}" not in ctx.state.used_this_turn
        ):
            frame.missile_targets.append(key)
            ctx.offer(frame, unit, MISSILE_SHIELD, key)
            return False
    exposed = {
        key: count
        for key, count in Counter(frame.targets).items()
        if not (
            has(ctx.state.creatures[key], SHIELD_BUFF)
            or has(ctx.state.creatures[key], "sorcerer.wild.surge.shield")
        )
    }
    if exposed:
        dart = spell_damage(ctx, frame, [4], "missile_damage", empower=False) + 1
        empowered = frame.option or next(iter(exposed))
        for key, count in exposed.items():
            bonus = wizard.evocation_bonus(ctx, frame) if key == empowered else 0
            ctx.damage(
                frame,
                ctx.state.creatures[key],
                max(0, dart * count + bonus),
                damage_type="force",
                spell=True,
            )
    return True


def shield_missiles(ctx, frame, unit):
    end_sanctuary(ctx, frame, unit)
    reveal(ctx, frame, unit, "verbal_spell")
    spend_spell_slot(ctx, frame, unit, 1, SHIELD, budget="reactions")
    ctx.refresh_self_buff(frame, unit, SHIELD_BUFF, spell_id=SHIELD, rank=1)


def laughter(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    for unit in targets(ctx, frame, 30, maximum=frame.slot):
        if not save(ctx, frame, unit, "wis", caster.spell_dc, spell=True):
            unit.prone = True
            buff(
                ctx,
                frame,
                unit,
                LAUGHTER,
                seconds=60,
                concentration=True,
                dc=caster.spell_dc,
            )
            drop_concentration(ctx, frame, unit)
            if unit.form:
                from ...forms import revert

                revert(ctx, frame, unit)


def grease_point(ctx, frame):
    from ...metamagic import range_for

    caster = ctx.state.creatures[frame.actor_id]
    if (
        frame.point is None
        or frame.targets
        or cell_at(ctx.state, frame.point) is None
        or at_distance(ctx.state, caster.location, frame.point, caster.altitude)
        > range_for(frame, 60)
    ):
        raise ValueError("Select a ground cell within 60 feet")


def grease(ctx, frame):

    origin = center(frame.point.model_dump())
    cells = []
    for cell in ctx.state.cells:
        pos = center(cell.location.model_dump())
        if abs(pos["x"] - origin["x"]) <= 5 and abs(pos["y"] - origin["y"]) <= 5:
            cells.append(cell.location)
    caster = ctx.state.creatures[frame.actor_id]
    zone = Zone(
        cells=cells,
        effect=Effect(
            instance_id=frame.id,
            definition_id=GREASE,
            source_id=caster.id,
            expires_round=effect_expiry(ctx.state, 60),
            dc=caster.spell_dc,
            spell_id=frame.spell_id,
            spell_rank=frame.slot,
        ),
    )
    from ...rogue_paths import protect_zone

    protect_zone(ctx, frame, zone)
    ctx.state.zones.append(zone)
    ctx.emit(
        "zone", frame, definition_id=GREASE, cells=[cell.model_dump() for cell in cells]
    )
    for unit in ctx.state.creatures.values():
        trigger_zones(ctx, frame, unit, only=zone)


SHIELD_OF_FAITH = "spell.shield-of-faith.effect"


def healing_word(ctx, frame):
    heal_with_dice(ctx, frame, targets(ctx, frame, 60), 2 * frame.slot, 4)


def cure_wounds_targets(ctx, frame):
    return targets(ctx, frame, 5, requires_sight=False)


def cure_wounds(ctx, frame):
    heal_with_dice(ctx, frame, cure_wounds_targets(ctx, frame), 2 * frame.slot, 8)


def false_life(ctx, frame):
    from ...warlock import VIGOR

    caster = ctx.state.creatures[frame.actor_id]
    amount = (
        (
            8
            if frame.payment == VIGOR
            else sum(ctx.roll(frame, 4, "temp_hp") for _ in range(2))
        )
        + 4
        + 5 * (frame.slot - 1)
    )
    ctx.grant_temp_hp(frame, caster, amount)


def shield_of_faith_targets(ctx, frame):
    return targets(ctx, frame, 60, requires_sight=False)


def shield_of_faith(ctx, frame):
    from ...cleric import WAR_GOD
    from ...effects import clear_matching

    (unit,) = shield_of_faith_targets(ctx, frame)
    for other in ctx.state.creatures.values():
        clear_matching(
            ctx,
            frame,
            other,
            lambda e: e.definition_id == SHIELD_OF_FAITH
            and e.option == WAR_GOD
            and e.source_id == frame.actor_id,
        )
    divine = frame.payment == WAR_GOD
    buff(
        ctx,
        frame,
        unit,
        SHIELD_OF_FAITH,
        seconds=60 if divine else 600,
        concentration=not divine,
        option=WAR_GOD if divine else None,
    )


def bless(ctx, frame):
    for unit in targets(ctx, frame, 30, maximum=frame.slot + 2):
        buff(ctx, frame, unit, BLESS, seconds=60, concentration=True)


def guiding_bolt_targets(ctx, frame):
    (target,) = targets(ctx, frame, 120, requires_sight=False)
    from ...geometry import separated

    caster = ctx.state.creatures[frame.actor_id]
    if not target.hp or separated(ctx.state, caster.location, target.location):
        raise ValueError("Guiding Bolt requires a living target without total cover")
    return target


def guiding_bolt(ctx, frame):
    from ...spell_attacks import spell_strike

    caster = ctx.state.creatures[frame.actor_id]
    spell_strike(
        ctx,
        frame,
        guiding_bolt_targets(ctx, frame),
        Weapon(
            id="guiding-bolt",
            kind="spell",
            mode="ranged",
            reach=120,
            attack_bonus=caster.spell_attack,
            damage_dice=3 + frame.slot,
            damage_sides=6,
            damage_type="radiant",
        ),
        spell_id="spell.guiding-bolt",
    )
    return False


def mage_target(ctx, frame):
    target = targets(ctx, frame, 5, willing=True)[0]
    if target.armor_worn:
        raise ValueError("Mage Armor requires a target wearing no armor")
    return target


def cast_mage_armor(ctx, frame):
    buff(ctx, frame, mage_target(ctx, frame), wizard.MAGE_ARMOR, seconds=28800)


ACTIONS = (
    Spell(
        "spell.inflict-wounds",
        1,
        lambda c, f: targets(c, f, 5, requires_sight=False),
        inflict,
    ).action(),
    Spell("spell.faerie-fire", 1, check_faerie, faerie, concentration=True).action(),
    Spell(
        AGATHYS,
        1,
        check_self,
        agathys,
        bonus=True,
        traits=SpellTraits(range_kind="self", duration=3600),
    ).action(),
    Spell(
        SANCTUARY,
        1,
        check_sanctuary,
        sanctuary,
        bonus=True,
        traits=SpellTraits(duration=60),
    ).action(),
    Spell(
        LONGSTRIDER,
        1,
        touch_group,
        longstrider,
        traits=SpellTraits(range_kind="touch", duration=3600, upcast_targets=True),
    ).action(),
    Spell(
        RETREAT,
        1,
        check_self,
        retreat,
        bonus=True,
        concentration=True,
        traits=SpellTraits(range_kind="self", duration=600),
    ).action(),
    Action(
        RETREAT_DASH,
        "spell:expeditious-retreat",
        check_retreat_dash,
        retreat_dash,
        CastFrame,
    ),
    Spell(
        FAVOR,
        1,
        check_self,
        partial(self_buff, key=FAVORED, seconds=60),
        bonus=True,
        traits=SpellTraits(range_kind="self", duration=60),
    ).action(),
    Spell(
        HEROISM,
        1,
        partial(touch_group, willing=True),
        heroism,
        concentration=True,
        traits=SpellTraits(range_kind="touch", duration=60, upcast_targets=True),
    ).action(),
    Spell(
        BANE,
        1,
        bane_targets,
        bane,
        concentration=True,
        traits=SpellTraits(save=True, duration=60, upcast_targets=True),
    ).action(),
    Spell(
        WHISPERS,
        1,
        whispers_targets,
        whispers,
        traits=SpellTraits(save=True, damage=frozenset({"psychic"})),
    ).action(),
    Spell("spell.guiding-bolt", 1, guiding_bolt_targets, guiding_bolt).action(),
    Spell(
        "spell.magic-missile",
        1,
        lambda ctx, f: targets(
            ctx, f, 120, minimum=f.slot + 2, maximum=f.slot + 2, repeated=True
        ),
        missiles,
    ).action(),
    Spell(
        "spell.hideous-laughter",
        1,
        lambda ctx, f: targets(ctx, f, 30, maximum=f.slot),
        laughter,
        concentration=True,
    ).action(),
    Spell(
        "spell.bless",
        1,
        lambda ctx, f: targets(ctx, f, 30, maximum=f.slot + 2),
        bless,
        concentration=True,
    ).action(),
    Spell("spell.grease", 1, grease_point, grease).action(),
    Spell(
        "spell.healing-word",
        1,
        lambda ctx, f: targets(ctx, f, 60),
        healing_word,
        bonus=True,
        heals=True,
    ).action(),
    Spell(
        "spell.cure-wounds", 1, cure_wounds_targets, cure_wounds, heals=True
    ).action(),
    Spell("spell.false-life", 1, check_self, false_life).action(),
    Spell(
        "spell.shield-of-faith",
        1,
        shield_of_faith_targets,
        shield_of_faith,
        bonus=True,
        concentration=True,
    ).action(),
    Spell("spell.mage-armor", 1, mage_target, cast_mage_armor).action(),
)

BUFFS = (
    Buff(GREASE, "spell:grease"),
    Buff(LAUGHTER, "spell:hideous-laughter"),
    Buff(BLESS, "spell:bless"),
    Buff(SHIELD_BUFF, "spell:shield", shield_ac),
    Buff(SHIELD_OF_FAITH, "spell:shield-of-faith", lambda _: 2),
    Buff(FAERIE, "spell:faerie-fire"),
    *(
        Buff(effect, "spell:" + spell.removeprefix("spell."))
        for spell, effect in (
            (AGATHYS, FROST_ARMOR),
            (SANCTUARY, WARD),
            (LONGSTRIDER, STRIDER),
            (RETREAT, RETREATING),
            (FAVOR, FAVORED),
            (HEROISM, HEROIC),
            (BANE, BANED),
            ("spell.arms-of-hadar", NO_REACTIONS),
        )
    ),
)

DECISIONS = (Decision(MISSILE_SHIELD, "spell:shield", shield_missiles),)


RULES = (
    Rule(SHIELD, "spell:shield", "optional", "attack.initial_hit", shield, can_shield),
)
