"""Effect lifecycle, turn budgets and common checks."""

from .geometry import cell_at
from .state import ActionFrame, Effect

SLOW = "weapon.mastery.slow.effect"
BLINDED = "spell.color-spray.blinded"
CLOUD = "spell.cloud-of-daggers.zone"
BLESS = "spell.bless.effect"
FLY = "spell.fly.effect"
HASTE = "spell.haste.effect"
LETHARGY = "spell.haste.lethargy"
LAUGHTER = "spell.hideous_laughter.effect"
GREASE = "spell.grease.zone"
LIGHT = "spell.light.object"
POISONED = "condition.poisoned"


def effect_expiry(state, seconds):
    """Long effects do not expire on the combat clock."""
    if seconds is None or seconds >= 600:
        return None
    if seconds <= 0:
        raise ValueError("Timed effects require a positive duration")
    return state.round + (seconds + 5) // 6


def expired(effect, round_number):
    return effect.expires_round is not None and effect.expires_round <= round_number


def blessing_bonus(ctx, frame, unit, check):
    # Identical blessings can coexist by source but grant only one die.
    return ctx.roll(frame, 4, f"bless:{check}") if has(unit, BLESS) else 0


def has(unit, key):
    from .spells.level_08.protection import suppressed

    if key == BLINDED and any(effect.definition_id=="prismatic.violet.blinded" and not suppressed(unit,effect) for effect in unit.buff):
        return True
    if key == POISONED:
        from .spells.level_03.hazards import SICK

        return any(effect.definition_id in {POISONED, SICK} and not suppressed(unit,effect) for effect in unit.buff)
    from .spells.level_04.freedom import suppresses_condition

    return any(
        effect.definition_id == key and not suppressed(unit,effect) and not suppresses_condition(unit, key, effect.spell_id)
        for effect in unit.buff
    )


def disabled(unit):
    return (
        not unit.hp
        or unit.banished
        or unit.incapacitated
        or unit.unconscious
        or has(unit, "condition.unconscious")
        or has(unit, "spell.eyebite.asleep")
        or has(unit, "condition.petrified")
        or has(unit, "rogue.cunning_strike.unconscious")
        or has(unit, LAUGHTER)
        or has(unit, "spell.sleep.incapacitated")
        or has(unit, "spell.sleep.unconscious")
        or has(unit, LETHARGY)
        or has(unit, "cleric.turn_undead.turned")
        or has(unit, "condition.stunned")
        or has(unit, "condition.paralyzed")
        or has(unit, "sorcerer.wild.surge.plant")
    )


def speed(unit, *, ignore_grapple=False):
    from .paladin import STOP, restrained, walking_speed
    from .monk import GRAPPLE
    from .barbarian_paths import STOPPED
    from .rogue import aiming_stops
    from .spells.level_04.freedom import EFFECT as FREEDOM
    from .spells.level_04.insects import WEB as INSECT_WEB
    from .spells.level_04.vine import GRAPPLE as VINE_GRAPPLE
    from .spells.level_05.hand import HELD as HAND_GRAPPLE

    if (
        disabled(unit)
        or unit.sentinel_stopped
        or (has(unit, "spell.power-word-stun.immobile") and not has(unit, FREEDOM))
        or (has(unit, INSECT_WEB) and not has(unit, FREEDOM))
        or has(unit, STOP)
        or restrained(unit)
        or has(unit, "spell.flesh-to-stone.immobile")
        or has(unit, VINE_GRAPPLE)
        or has(unit, HAND_GRAPPLE)
        or (not ignore_grapple and has(unit, GRAPPLE))
        or has(unit, STOPPED)
        or aiming_stops(unit)
    ):
        return 0
    return effective_speed(
        unit,
        max(
            walking_speed(unit),
            flight_speed(unit),
            flesh_swim_speed(unit),
            unit.swim_speed,
            unit.climb_speed,
        ),
    )


def flesh_swim_speed(unit):
    from .paladin import walking_speed
    from .sorcerer import flesh_has

    return 2 * walking_speed(unit) if flesh_has(unit, "swim") else 0


def flight_speed(unit):
    from .druid_traits import extra_flight

    from .paladin import ANGEL, buff_id

    from .sorcerer import WINGS, effect_key, flesh_has
    from .monk_subclasses import ATTUNEMENT
    from .barbarian_paths import flies
    from .paladin import walking_speed

    return max(
        unit.speed if flesh_has(unit, "fly") else 0,
        60 if has(unit, effect_key(WINGS)) else 0,
        (
            walking_speed(unit)
            if unit.classes.get("monk", 0) >= 11
            and has(unit, ATTUNEMENT)
            and not disabled(unit)
            else 0
        ),
        unit.natural_flight,
        walking_speed(unit) if flies(unit) else 0,
        60 if has(unit, FLY) or has(unit, buff_id(ANGEL)) else 0,
        extra_flight(unit),
        (
            2 * walking_speed(unit)
            if has(unit, "fighter.psi_warrior.psi_powered_leap.effect")
            else 0
        ),
    )


def effective_speed(unit, base):
    from .feats import SLASHER_SLOW
    from .barbarian import HAMSTRING
    from .spells.cantrips.effects import FROST_SLOW
    from .spells.level_03.conditions import SLOWED
    from .spells.level_04.freedom import EFFECT as FREEDOM
    from .spells.level_04.spirits import LETHARGY as STONE_LETHARGY

    free = has(unit, FREEDOM)
    penalty = 10 * (int(has(unit, SLOW)) + int(not free and has(unit, FROST_SLOW))) + (
        15 if has(unit, HAMSTRING) else 0
    )
    if has(unit, SLASHER_SLOW):
        penalty += 10
    value = max(0, base - penalty) * (2 if has(unit, HASTE) else 1)
    return (
        value // 2
        if not free and (
            has(unit, "spell.spirit-guardians.slowed")
            or has(unit, "monk.stunning_strike.stagger")
            or has(unit, SLOWED)
            or has(unit, STONE_LETHARGY)
        )
        else value
    )


def movement_budget(unit):
    return max(0, dash_budget(unit, speed(unit)) - unit.movement_spent)


def dash_budget(unit, base):
    bonus = 10 if base and "feat:charger" in unit.feature else 0
    return base + (base + bonus) * unit.dashes


def save(
    ctx,
    frame,
    unit,
    ability,
    dc,
    *,
    advantage=False,
    disadvantage=False,
    concentration=False,
    spell=False,
    magical=False,
    condition=None,
):
    from .rogue_paths import affected_cast, clear_veil, spell_blocked
    from . import fighter
    from .rogue import level as rogue_level, stroke

    if spell and spell_blocked(ctx, frame, unit):
        ctx.emit(
            "save",
            frame,
            target=unit.id,
            ability=ability,
            dc=dc,
            success=True,
            automatic=True,
        )
        return True
    from . import ranger

    from .spells.level_09.effects import affected

    if spell or magical:
        affected(ctx,frame,unit)
    source = ctx.state.creatures.get(frame.actor_id)
    if source is not unit:
        clear_veil(ctx, frame, source)
    bonus = unit.saves.get(ability, (unit.ability_scores.get(ability, 10) - 10) // 2)
    from .actions import dodging
    from .d20 import test
    from .monk import level as monk_level, modifier, reroll_save
    from .weapon_mastery import proficiency_bonus

    if monk_level(unit) >= 14 or rogue_level(unit) >= 15 and ability in {"wis", "cha"}:
        bonus = max(bonus, modifier(unit, ability) + proficiency_bonus(unit))
    if ranger.subclass(unit, "gloom-stalker", 7) and ability in {
        "wis",
        unit.ranger_iron_mind,
    }:
        bonus = max(bonus, modifier(unit, ability) + proficiency_bonus(unit))
    if ability in {"str", "dex"} and (
        has(unit, "condition.stunned")
        or has(unit, "condition.paralyzed")
        or has(unit, "rogue.cunning_strike.unconscious")
        or has(unit, "spell.sleep.unconscious")
        or has(unit, "spell.eyebite.asleep")
        or has(unit, "condition.petrified")
    ):
        ctx.emit(
            "save",
            frame,
            target=unit.id,
            ability=ability,
            dc=dc,
            success=False,
            automatic=True,
        )
        return False
    from .druid_traits import circle, constellation, sanctuary_source, wisdom

    from .wizard import school
    from .warlock import MIND, invoked
    from .spells.level_01.hex import hex_disadvantage

    from .cleric import corona_penalty

    from .metamagic import save_mode
    from .sorcerer import innate_dc, subclass

    from .barbarian import check_total, save_options, sustain
    from .barbarian_paths import fanatical

    source = ctx.state.creatures.get(frame.actor_id)
    sustain(ctx, source, unit)
    modes = save_mode(ctx, frame, unit) if spell else set()
    if "protected" in modes:
        ctx.emit(
            "save",
            frame,
            target=unit.id,
            ability=ability,
            dc=dc,
            success=True,
            automatic=True,
        )
        return True
    if source and spell:
        dc = innate_dc(ctx, frame, source, dc)
    barbarian_advantage, barbarian_disadvantage = save_options(
        ctx, frame, unit, ability
    )
    fighter_strike = bool(
        spell
        and source
        and fighter.consume_mark(ctx, frame, source, unit, fighter.STRIKE)
    )
    disadvantage = (
        disadvantage
        or barbarian_disadvantage
        or ability == "str"
        and has(unit, "spell.ray-of-enfeeblement.effect")
        or fighter_strike
        or bool(
            spell
            and (cast := affected_cast(ctx, frame))
            and unit.id in cast.rogue_ambush
            and source is not unit
        )
        or "disadvantage" in modes
        or hex_disadvantage(unit, ability, saving=True)
        or bool(spell and source and corona_penalty(ctx, frame, unit, source))
    )
    from .spells.level_03.conjurations import strength_advantage
    from .spells.level_03.support import HOPEFUL
    from .spells.level_04.protection import purity_advantage
    from .spells.level_05.control import protected_by_circle
    from .spells.level_08.protection import holy_source

    advantage = (
        (
            concentration
            and (
                invoked(unit, MIND)
                or "feat:war-caster" in unit.feature
                or unit.extended_concentration is not None
                and unit.extended_concentration == unit.concentration
            )
        )
        or advantage
        or holy_source(ctx.state,unit) is not None
        or barbarian_advantage
        or (ability == "str" and strength_advantage(ctx.state, unit))
        or (ability == "wis" and has(unit, HOPEFUL))
        or purity_advantage(ctx.state, unit, condition)
        or (spell or magical) and protected_by_circle(ctx, unit)
        or condition == "poisoned"
        and has(unit, "spell.protection-from-poison.effect")
        or (
            condition in {"charmed", "frightened"}
            and (
                subclass(unit, "aberrant", 6)
                or ranger.subclass(unit, "fey-wanderer", 7)
            )
        )
        or ((spell or magical) and unit.magic_resistance or spell and school(unit, "abjurer", 14))
        or (ability == "dex" and (has(unit, HASTE) or dodging(unit)))
    )
    from .paladin import aura_save_adjustment, restrained, save_bonus, legend_reroll

    nimbus, elder = aura_save_adjustment(ctx, frame, unit, spell=spell)
    advantage |= nimbus
    disadvantage |= elder or (ability == "dex" and restrained(unit))
    roll, omen = test(
        ctx,
        frame,
        unit,
        f"save:{ability}",
        advantage=advantage,
        disadvantage=disadvantage,
        minimum=10 if concentration and constellation(unit) == "dragon" else 1,
        concentration=concentration,
    )
    bonus += omen
    if ability == "con" and unit.form and circle(unit, "moon", 6):
        bonus += wisdom(unit)
    if ability == "dex":
        from .spells.level_03.conditions import SLOWED
        from .paladin import half_cover

        if has(unit, SLOWED):
            bonus -= 2
        from .spells.level_05.hand import cover as hand_cover
        from .spells.level_06.walls import BLADE, cover as blade_cover

        bonus += max(
            half_cover(ctx, unit),
            hand_cover(ctx, unit, source),
            0 if getattr(frame, "spell_id", None) == BLADE else blade_cover(ctx.state, unit, source),
            2 if next(sanctuary_source(ctx.state, unit), None) else 0,
        )
    from .spells.level_01.effects import bane_penalty

    bonus += blessing_bonus(ctx, frame, unit, "save") + save_bonus(ctx, frame, unit)
    bonus -= bane_penalty(ctx, frame, unit)
    from .spells.level_02.effects import bond_source

    bonus += int(bond_source(ctx.state, unit) is not None)
    from .warlock_patrons import dark_luck
    from .spells.cantrips.attacks import MIND_PENALTY

    if has(unit, MIND_PENALTY):
        bonus -= ctx.roll(frame, 4, MIND_PENALTY)
        clear_matching(ctx, frame, unit, lambda e: e.definition_id == MIND_PENALTY)
    bonus += dark_luck(ctx, frame, unit, f"save:{ability}", roll + bonus, dc)
    from .bard import countercharm, improve_failure

    total = improve_failure(
        ctx,
        frame,
        unit,
        f"save:{ability}",
        check_total(unit, ability, roll + bonus),
        dc,
    )
    counter = total < dc and countercharm(ctx, frame, unit, condition)
    extra = 0
    if total < dc and not (
        counter
        or legend_reroll(ctx, frame, unit, ability)
        or reroll_save(ctx, frame, unit, ability)
    ):
        extra = fanatical(ctx, frame, unit, ability)
        reroll = bool(extra)
    else:
        reroll = total < dc
    if reroll:
        roll, reroll_bonus = test(
            ctx,
            frame,
            unit,
            f"save:{ability}",
            advantage=advantage or counter,
            disadvantage=disadvantage,
            concentration=concentration,
        )
        bonus += reroll_bonus - omen
        total = check_total(unit, ability, roll + bonus + extra)
    if total < dc and (fighter_bonus := fighter.indomitable(ctx, frame, unit, ability)):
        roll, other_bonus = test(
            ctx,
            frame,
            unit,
            f"save:{ability}",
            advantage=advantage,
            disadvantage=disadvantage,
            concentration=concentration,
        )
        total = check_total(
            unit, ability, roll + bonus - omen + other_bonus + fighter_bonus
        )
    if total < dc and stroke(ctx, frame, unit, f"save:{ability}"):
        total += 20 - roll
    from .feats import fate, guarded_mind

    total = fate(ctx, frame, unit, f"save:{ability}", total)
    success = total >= dc or guarded_mind(ctx, frame, unit, ability)
    ctx.emit(
        "save",
        frame,
        target=unit.id,
        ability=ability,
        total=total,
        dc=dc,
        success=success,
    )
    if success:
        ranger.twist_save(ctx, frame, unit, condition)
    return success


def buff(
    ctx,
    frame,
    unit,
    key,
    *,
    seconds=None,
    concentration=False,
    dc=None,
    option=None,
    until_next_source_end=False,
    until_next_source_start=False,
):
    from .druid_traits import immune_to
    from .rogue_paths import spell_blocked
    from .spells.level_04.freedom import suppresses_condition

    if spell_blocked(ctx, frame, unit):
        return
    if key != "spell.telekinesis.restrained" and suppresses_condition(
        unit, key, getattr(frame, "spell_id", None)
    ):
        ctx.emit("buff_blocked", frame, target=unit.id, definition_id=key)
        return
    if key == POISONED and immune_to(unit, "poisoned"):
        ctx.emit("condition_immune", frame, target=unit.id, condition="poisoned")
        return
    from .spells.level_09.effects import affected

    affected(ctx,frame,unit)
    effect = Effect(
        instance_id=f"{frame.id}:{unit.id}:{key}",
        definition_id=key,
        source_id=frame.actor_id,
        expires_round=(
            ctx.state.round + 1
            if until_next_source_end
            else effect_expiry(ctx.state, seconds)
        ),
        expires_on_source_turn_end=until_next_source_end,
        expires_on_source_turn_start=until_next_source_start,
        concentration_id=frame.id if concentration else None,
        dc=dc,
        option=option,
        spell_source_point=frame.spell_source_point,
        spell_source_altitude=frame.spell_source_altitude,
        spell_id=getattr(frame, "spell_id", None),
        spell_rank=(
            getattr(frame, "slot", getattr(frame, "spell_rank", None))
            if getattr(frame, "spell_id", None)
            else None
        ),
    )
    clear_matching(
        ctx,
        frame,
        unit,
        lambda old: (old.definition_id, old.source_id)
        == (effect.definition_id, effect.source_id),
    )
    unit.buff.append(effect)
    if key=="spell.antimagic-field.field":
        from .spells.level_08.protection import refresh

        refresh(ctx.state)
    unit.movement = movement_budget(unit)
    ctx.emit("buff", frame, owner=unit.id, definition_id=key)


def clear_matching(ctx, frame, unit, predicate):
    removed = [effect for effect in unit.buff if predicate(effect)]
    if not removed:
        return
    unit.buff[:] = [effect for effect in unit.buff if not predicate(effect)]
    from .spells.level_01.effects import expired_buffs

    expired_buffs(unit, removed)
    keys = {effect.definition_id for effect in removed}
    if unit.beast_form and any(effect.instance_id == unit.beast_form.effect_id for effect in removed):
        from .spells.level_04.polymorph import restore_form

        restore_form(ctx, frame, unit)
    if "sorcerer.wild.surge.larger" in keys:
        unit.size = max(0, unit.size - 1)
    from .warlock_patrons import EXILED, return_exile
    from .spells.level_02.effects import AID
    from .spells.level_06.effects import MAX_HP_LOSS
    from .paladin import ANGEL, buff_id

    if AID in keys:
        aid = max(int(e.option) for e in removed if e.definition_id == AID)
        unit.max_hp = max(1, unit.max_hp - aid)
        unit.hp = min(unit.max_hp, max(0, unit.hp - aid))
    if MAX_HP_LOSS in keys:
        unit.max_hp += sum(int(effect.option) for effect in removed if effect.definition_id == MAX_HP_LOSS)
    from .spells.level_05.hand import LINK as HAND_LINK
    from .spells.level_05.strikes import BANISHED

    for effect in removed:
        if effect.definition_id == HAND_LINK:
            ctx.state.objects.pop(effect.option, None)
    if keys.intersection({EXILED, BANISHED}) and not (has(unit, EXILED) or has(unit, BANISHED)):
        return_exile(ctx, frame, unit)
    became_lethargic = HASTE in keys and not has(unit, HASTE)
    if became_lethargic:
        unit.haste_action = 0
        end = ctx.state.round + (ctx.state.order.index(unit.id) <= ctx.state.turn_index)
        unit.buff.append(
            Effect(
                instance_id=f"{frame.id}:{unit.id}:lethargy",
                definition_id=LETHARGY,
                source_id=unit.id,
                expires_round=end,
            )
        )
    unit.movement = movement_budget(unit)
    from .druid_traits import SEA_AURA, STARRY

    from .sorcerer import FLESH, WINGS, effect_key
    from .monk_subclasses import ATTUNEMENT
    from .barbarian import RAGING
    from .barbarian_paths import GODS_FORM, end_rage

    for effect in removed:
        if effect.definition_id == RAGING:
            end_rage(ctx, frame, effect)

    if keys.intersection(
        {
            FLY,
            ATTUNEMENT,
            RAGING,
            GODS_FORM,
            SEA_AURA,
            STARRY,
            buff_id(ANGEL),
            effect_key(FLESH),
            effect_key(WINGS),
            "fighter.psi_warrior.psi_powered_leap.effect",
            "spell.telekinesis.restrained",
        }
    ):
        settle_flight(ctx, frame, unit)
    if became_lethargic and unit.concentration:
        drop_concentration(ctx, frame, unit)
    for caster_id, concentration_id in sorted(
        {
            (effect.source_id, effect.concentration_id)
            for effect in removed
            if effect.concentration_id is not None
        }
    ):
        caster = ctx.state.creatures[caster_id]
        if caster.concentration == concentration_id and not has_concentration_effect(
            ctx.state, concentration_id
        ):
            drop_concentration(ctx, frame, caster)


def settle_flight(ctx, frame, unit):
    if (
        not flight_speed(unit)
        and not any(effect.definition_id == "spell.telekinesis.restrained" for effect in unit.buff)
        and unit.altitude
    ):
        from .geometry import open_cell, distance

        height = unit.altitude
        previous = (unit.location, height)
        unit.altitude = 0
        if not open_cell(ctx.state, unit.location, unit):
            free = [
                cell.location
                for cell in ctx.state.cells
                if open_cell(ctx.state, cell.location, unit)
            ]
            if free:
                unit.location = min(
                    free, key=lambda cell: distance(ctx.state, unit.location, cell)
                )
        fallen = sum(ctx.roll(frame, 6, "fall") for _ in range(min(height // 10, 20)))
        from .monk import slow_fall

        damage = slow_fall(ctx, frame, unit, fallen) if fallen else 0
        if damage or not fallen:
            unit.prone = True
        ctx.damage(frame, unit, damage, damage_type="bludgeoning")

        trigger_zones(ctx, frame, unit, previous=previous)


def has_concentration_effect(state, instance_id):
    if instance_id is None:
        return False
    return (
        any(
            unit.summon_cast == instance_id and unit.hp
            for unit in state.creatures.values()
        )
        or any(zone.effect.concentration_id == instance_id for zone in state.zones)
        or any(
            effect.concentration_id == instance_id
            for obj in state.objects.values()
            for effect in obj.light
        )
        or any(
            effect.concentration_id == instance_id
            for target in state.creatures.values()
            for effect in target.buff
        )
    )


def drop_concentration(ctx, frame, caster):
    active = caster.concentration
    caster.concentration = None
    caster.extended_concentration = None
    if caster.ritual and caster.ritual.id == active:
        caster.ritual = None
    if active is not None:
        from .spells.level_07.areas import BEAD, explode
        bead=next((zone for zone in ctx.state.zones if zone.effect.definition_id==BEAD
                  and zone.effect.concentration_id==active),None)
        from .spells.level_03.fey import FEY_CHARM
        from .spells.level_04.insects import INSECT, TRANSIENT_EFFECTS

        spirits = {
            unit.id
            for unit in ctx.state.creatures.values()
            if unit.summon_cast == active
        }
        insects = {key for key in spirits if ctx.state.creatures[key].summon_spell == INSECT}
        for key in spirits:
            unit = ctx.state.creatures[key]
            if unit.hp:
                unit.hp = unit.temp_hp = 0
                ctx.emit("summon_ended", frame, target=unit.id)
        ctx.state.zones[:] = [
            zone
            for zone in ctx.state.zones
            if zone.effect.concentration_id != active
            and zone.effect.source_id not in spirits
        ]
        for obj in ctx.state.objects.values():
            obj.light[:] = [
                effect for effect in obj.light if effect.concentration_id != active
            ]
        for unit in ctx.state.creatures.values():
            clear_matching(
                ctx,
                frame,
                unit,
                lambda effect: effect.concentration_id == active
                or (effect.definition_id == FEY_CHARM and effect.source_id in spirits)
                or (effect.definition_id in TRANSIENT_EFFECTS and effect.source_id in insects),
            )
        from .spells.level_06.summons import death_throes
        from .spells.level_06.walls import ice_objects

        for section in ice_objects(ctx.state, active):
            ctx.state.objects.pop(section.id, None)
        ctx.emit("concentration_ended", frame, caster=caster.id)
        from .spells.level_08.protection import refresh

        refresh(ctx.state)
        if bead is not None:
            explode(ctx,frame,bead)
        for key in sorted(spirits):
            death_throes(ctx, frame, ctx.state.creatures[key])


def damage_effects(ctx, frame, unit, amount):
    from .metamagic import continuing_effect
    from .spells.level_03.fey import FEY_CHARM
    from .cleric import turn_fades
    from .rogue import KNOCKED

    if amount:
        from .spells.level_06.control import after_damage as wake_eyebite

        wake_eyebite(ctx, frame, unit)
        clear_matching(ctx, frame, unit, lambda effect: effect.definition_id == KNOCKED)
    turn_fades(ctx, frame, unit, injured=True)
    clear_matching(ctx, frame, unit, lambda effect: effect.definition_id == FEY_CHARM)
    if unit.summon_cast and not unit.hp:
        caster = ctx.state.creatures[unit.summoner]
        if caster.concentration == unit.summon_cast:
            drop_concentration(ctx, frame, caster)
            ctx.emit("summon_ended", frame, target=unit.id)
    if disabled(unit):
        from .actions import refresh_conditions

        refresh_conditions(ctx, frame)
    from .spells.level_01.mark import concentrating_on_mark
    from .feats import has_feat

    source = ctx.state.creatures.get(frame.actor_id)
    if unit.concentration and (
        disabled(unit)
        or not concentrating_on_mark(ctx.state, unit)
        and not save(
            ctx, frame, unit, "con", min(30, max(10, amount // 2)), concentration=True,
            disadvantage=bool(source and has_feat(source, "mage-slayer")),
        )
    ):
        drop_concentration(ctx, frame, unit)
    if unit.form and not unit.hp:
        from .forms import revert

        revert(ctx, frame, unit)
    for effect in list(unit.buff):
        if (
            effect.definition_id == LAUGHTER
            and unit.hp
            and save(
                ctx,
                continuing_effect(frame, effect),
                unit,
                "wis",
                effect.dc,
                advantage=True,
                spell=True,
            )
        ):
            clear_matching(
                ctx, frame, unit, lambda row: row.instance_id == effect.instance_id
            )


def end_creature_turn(ctx, unit):
    from .metamagic import continuing_effect

    frame = ActionFrame(id=f"{ctx.state.id}:end:{ctx.state.revision}", actor_id=unit.id)

    from .paladin import expired_at_turn_end
    from .sorcerer_surge import end_turn as surge_end_turn
    from .monk import end_turn as monk_end_turn
    from .barbarian_paths import end_turn as barbarian_end_turn
    from .bard_colleges import end_turn as bard_end_turn
    from .rogue import end_turn as rogue_end_turn

    monk_end_turn(ctx, frame, unit)
    barbarian_end_turn(ctx, frame, unit)
    bard_end_turn(ctx, frame, unit)
    rogue_end_turn(ctx, frame, unit)
    from .spells.cantrips.effects import end_turn as cantrip_end_turn
    from .spells.level_01.areas import sleep_end_turn
    from .spells.level_01.attacks import smite_end_turn

    sleep_end_turn(ctx, frame, unit)
    smite_end_turn(ctx, frame, unit)

    cantrip_end_turn(ctx, unit)
    from .fighter_psi import end_turn as psi_end_turn
    from .fighter_maneuvers import end_turn as maneuvers_end_turn

    maneuvers_end_turn(ctx, frame, unit)
    psi_end_turn(ctx, frame, unit)
    from .ranger import LEAP, RESIST, TWIST
    from .ranger_companion import end_turn as beast_end_turn

    from .spells.level_03.effects import recover_from_fear

    recover_from_fear(ctx, frame, unit)
    beast_end_turn(ctx, unit)
    clear_matching(ctx, frame, unit, lambda effect: effect.definition_id == LEAP)
    if not unit.ranger_beast:
        for other in ctx.state.creatures.values():
            clear_matching(
                ctx, frame, other, lambda effect: effect.definition_id == RESIST
            )
    for effect in list(unit.buff):
        if (
            effect.option == TWIST
            and effect.dc is not None
            and unit.hp
            and not unit.banished
        ):
            condition = effect.definition_id.rsplit(".", 1)[-1]
            check = ActionFrame(
                id=f"{frame.id}:{effect.instance_id}", actor_id=effect.source_id
            )
            if save(ctx, check, unit, "wis", effect.dc, condition=condition):
                clear_matching(
                    ctx,
                    frame,
                    unit,
                    lambda current: current.instance_id == effect.instance_id,
                )

    surge_end_turn(ctx, frame, unit)
    from .spells.level_02 import (
        attacks as second_attacks,
        conditions as second_conditions,
        terrain as second_terrain,
    )

    second_attacks.end_turn(ctx, frame, unit)
    second_conditions.end_turn(ctx, frame, unit)
    second_terrain.end_turn(ctx, frame, unit)
    from .spells.level_03 import conditions, conjurations, hazards, weapons

    conditions.end_turn(ctx, frame, unit)
    hazards.end_turn(ctx, frame, unit)
    from .cloud_zones import trigger as cloud_trigger

    cloud_trigger(ctx, frame, unit)
    conjurations.end_turn(ctx, frame, unit)
    weapons.end_turn(ctx, frame, unit)
    from .spells.level_04 import areas as fourth_areas, control as fourth_control
    from .spells.level_04 import behavior as fourth_behavior

    fourth_areas.end_turn(ctx, frame, unit)
    fourth_control.end_turn(ctx, frame, unit)
    fourth_behavior.end_turn(ctx, frame, unit)
    from .spells.level_05 import areas as fifth_areas

    fifth_areas.end_turn(ctx, frame, unit)
    from .spells.level_05.zones import end_turn as fifth_end

    fifth_end(ctx, frame, unit)
    from .spells.level_08 import areas as eighth_areas

    eighth_areas.end_turn(ctx, frame, unit)
    from .spells.level_04.tentacles import trigger as trigger_tentacles

    trigger_tentacles(ctx, frame, unit)
    from .spells.level_04.fire_wall import trigger as trigger_fire_wall

    trigger_fire_wall(ctx, frame, unit)
    from .spells.level_04.auras import woodland_trigger

    woodland_trigger(ctx, frame, unit)
    from .spells.level_06.control import end_turn as sixth_end
    from .spells.level_07.areas import charge
    from .spells.level_07.prismatic import indigo_end
    from .spells.level_08.compulsion import recover
    from .spells.level_08.terrain import end as terrain_end
    from .spells.level_09.effects import repeat_weird

    charge(ctx,unit)
    indigo_end(ctx,frame,unit)
    recover(ctx,frame,unit)
    terrain_end(ctx,frame,unit)
    repeat_weird(ctx,frame,unit)

    sixth_end(ctx, frame, unit)
    trigger_zones(ctx, frame, unit)
    expired_at_turn_end(ctx, frame, unit)
    for target in ctx.state.creatures.values():
        clear_matching(
            ctx,
            frame,
            target,
            lambda row: (
                row.expires_on_source_turn_end
                and row.source_id == unit.id
                and expired(row, ctx.state.round)
            )
            or (target is unit and row.expires_on_target_turn_end and expired(row, ctx.state.round))
            or (row.definition_id == BLINDED and row.option == "end-current-turn"),
        )
    from .spells.level_08.effects import STUNNED

    for effect in list(unit.buff):
        if (
            effect.definition_id in {LAUGHTER, STUNNED}
            and effect.dc is not None
            and effect.option != "rogue.soulknife.rend_mind"
            and unit.hp
            and not unit.banished
            and save(
                ctx,
                continuing_effect(frame, effect),
                unit,
                "wis" if effect.definition_id == LAUGHTER else "con",
                effect.dc,
                spell=True,
            )
        ):
            clear_matching(
                ctx, frame, unit, lambda row: row.instance_id == effect.instance_id
            )
    clear_matching(
        ctx,
        frame,
        unit,
        lambda row: row.definition_id == LETHARGY and expired(row, ctx.state.round),
    )
    from .druid_traits import MOON_ADVANTAGE
    from .spells.level_03.fey import FEY_FUMING

    clear_matching(
        ctx, frame, unit, lambda row: row.definition_id in {MOON_ADVANTAGE, FEY_FUMING}
    )
    ctx.state.zones[:] = [
        zone
        for zone in ctx.state.zones
        if not (
            zone.effect.expires_on_source_turn_end
            and zone.effect.source_id == unit.id
            and expired(zone.effect, ctx.state.round)
        )
    ]
    if unit.ritual and unit.ritual.maintained_round != ctx.state.round:
        drop_concentration(ctx, frame, unit)


def start_creature_turn(ctx, unit):
    unit.used_until_turn_start.clear()
    unit.combat_prowess_used = False
    frame = ActionFrame(
        id=f"{ctx.state.id}:start:{ctx.state.revision}", actor_id=unit.id
    )
    from .spells.level_01.effects import start_turn as level_one_start
    from .spells.level_01.attacks import smite_start_turn
    from .spells.level_07.effects import ZOMBIFY, raise_zombie
    from .spells.level_04.effects import start_aberration_turn
    from .cleric import duplicate, vanish_duplicate

    from .spells.level_06.control import keep_petrified

    keep_petrified(ctx, unit)
    from .spells.level_07.areas import bead_for
    from .spells.level_07.prismatic import violet_start

    if (bead:=bead_for(ctx,unit)) and expired(bead.effect,ctx.state.round):
        drop_concentration(ctx,frame,unit)
    violet_start(ctx,frame,unit)
    illusion = duplicate(ctx.state, unit)
    if illusion and expired(illusion.effect, ctx.state.round):
        vanish_duplicate(ctx, frame, unit)

    for target in list(ctx.state.creatures.values()):
        if any(
            e.definition_id == ZOMBIFY
            and e.source_id == unit.id
            and expired(e, ctx.state.round)
            for e in target.buff
        ):
            raise_zombie(ctx, frame, unit, target)
        clear_matching(
            ctx,
            frame,
            target,
            lambda effect: (target is unit and effect.expires_on_owner_turn_start)
            or (effect.source_id == unit.id and effect.expires_on_source_turn_start)
            or (
                not effect.expires_on_source_turn_end
                and not effect.expires_on_target_turn_end
                and effect.definition_id != LETHARGY
                and effect.source_id == unit.id
                and expired(effect, ctx.state.round)
            ),
        )
    expired_zones = [
        zone
        for zone in ctx.state.zones
        if zone.effect.source_id == unit.id
        and not zone.effect.expires_on_source_turn_end
        and expired(zone.effect, ctx.state.round)
    ]
    ctx.state.zones[:] = [
        zone
        for zone in ctx.state.zones
        if not (
            zone.effect.source_id == unit.id
            and not zone.effect.expires_on_source_turn_end
            and expired(zone.effect, ctx.state.round)
        )
    ]
    if (
        any(
            zone.effect.concentration_id == unit.concentration for zone in expired_zones
        )
        and unit.concentration
        and not has_concentration_effect(ctx.state, unit.concentration)
    ):
        drop_concentration(ctx, frame, unit)
    for key, obj in list(ctx.state.objects.items()):
        if obj.expires_round is not None and obj.expires_round <= ctx.state.round:
            del ctx.state.objects[key]
            ctx.emit("object_expired", frame, target=key, name=obj.name)
    for summon in ctx.state.creatures.values():
        if (
            summon.hp
            and summon.summon_expires_round is not None
            and summon.summon_expires_round <= ctx.state.round
        ):
            summon.hp = summon.temp_hp = 0
            ctx.emit("summon_ended", frame, target=summon.id)
    for obj in ctx.state.objects.values():
        obj.light[:] = [
            effect
            for effect in obj.light
            if not (
                effect.source_id == unit.id
                and not effect.expires_on_source_turn_end
                and expired(effect, ctx.state.round)
            )
        ]
    if unit.form and expired(unit.form, ctx.state.round):
        from .forms import revert

        revert(ctx, frame, unit)
    level_one_start(ctx, frame, unit)
    from .spells.level_02.terrain import start_turn as terrain_start_turn
    from .spells.level_03.hazards import start_turn as hazard_start_turn
    from .spells.level_03.conditions import start_turn as condition_start_turn
    from .cloud_zones import drift

    drift(ctx, frame, unit)
    terrain_start_turn(ctx, frame, unit)
    hazard_start_turn(ctx, frame, unit)
    condition_start_turn(ctx, frame, unit)
    smite_start_turn(ctx, frame, unit)
    unit.haste_action = int(has(unit, HASTE) and not disabled(unit))
    unit.movement_spent = 0
    unit.walked_this_turn = 0
    unit.charge_origin = None
    unit.dashes = 0
    unit.light_starters.clear()
    unit.polearm_starters.clear()
    unit.summon_attacks = 0
    unit.pact_attacks = 0
    unit.paladin_attacks = 0
    unit.monk_attacks = 0
    unit.barbarian_attacks = 0
    unit.bard_attacks = 0
    unit.ranger_attacks = 0
    unit.fighter_attacks = 0
    unit.fighter_surge_actions = 0
    unit.fighter_war_magic = False
    unit.fighter_moved_straight = False
    unit.fighter_charge_ready = False
    from .fighter import start_turn as fighter_start_turn
    from .fighter_maneuvers import start_turn as maneuvers_start_turn
    from .fighter_psi import guarded_mind

    maneuvers_start_turn(ctx, frame, unit)
    fighter_start_turn(ctx, frame, unit)
    guarded_mind(ctx, frame, unit)
    unit.ranger_trail.clear()
    from .ranger import start_turn as ranger_start_turn
    from .ranger_companion import start_turn as beast_start_turn

    from .spells.level_01.weapon import vines_tick

    ranger_start_turn(ctx, frame, unit)
    vines_tick(ctx, frame, unit)
    beast_start_turn(ctx, frame, unit)
    unit.bard_used_cantrip = False
    from .rogue import start_turn as rogue_start_turn

    rogue_start_turn(ctx, frame, unit)
    unit.movement = movement_budget(unit)
    from .paladin import aura_start

    from .sorcerer_surge import start_turn as surge_start_turn

    aura_start(ctx, frame, unit)
    from .spells.level_03.undead import aura as undead_aura

    undead_aura(ctx, frame, unit)
    from .spells.level_04.spirits import start_turn as spirit_start_turn

    spirit_start_turn(ctx, frame, unit)
    from .spells.level_05.zones import start_turn as fifth_start

    fifth_start(ctx, frame, unit)
    start_aberration_turn(ctx, frame, unit)
    surge_start_turn(ctx, frame, unit)
    from .monk import start_turn as monk_start_turn

    monk_start_turn(ctx, frame, unit)
    from .barbarian_paths import start_turn as barbarian_start_turn

    barbarian_start_turn(ctx, frame, unit)
    from .spells.level_07.effects import regeneration
    from .spells.level_08.terrain import start as terrain_start
    from .spells.level_09.prismatic import start as prismatic_start

    regeneration(ctx,frame,unit)
    terrain_start(ctx,frame,unit)
    prismatic_start(ctx,frame,unit)


# Terrain, objects and spell zones


def burn_object(ctx, frame, obj, *, purpose):
    ctx.damage_object(frame, obj, ctx.roll(frame, 4, purpose), "fire")


def burn_objects_at_round_start(ctx):
    frame = ActionFrame(
        id=f"{ctx.state.id}:burning:{ctx.state.round}", actor_id=ctx.state.current.id
    )
    from .spells.level_06.freezing import round_start

    round_start(ctx, frame)
    for obj in list(ctx.state.objects.values()):
        if obj.burning and obj.hp and obj.condition != "destroyed":
            burn_object(ctx, frame, obj, purpose="object_burning")


def zone_contains(state, zone, position, altitude):
    if position not in zone.cells:
        return False
    if zone.effect.definition_id == GREASE:
        return altitude == 0
    if zone.effect.definition_id == CLOUD:
        floor = cell_at(state, zone.center).height
        elevation = cell_at(state, position).height + altitude
        return floor <= elevation < floor + 5
    return False


def trigger_zones(ctx, frame, unit, *, previous=None, only=None, traversed=False):
    """No previous position means appearance, zone relocation or end of turn."""
    from .spells.level_03.guardians import guard_zones
    from .metamagic import continuing_effect, damage_roll

    if only is None:
        from .spells.level_06.walls import trigger as sixth_walls

        from .spells.level_07.conjurations import moved as celestial_moved
        from .spells.level_08.protection import refresh as refresh_antimagic
        from .spells.level_08.terrain import trigger as terrain_moved
        from .spells.level_08.compulsion import moved as compulsion_moved
        from .spells.level_09.prismatic import moved as prismatic_moved
        from .spells.level_09.effects import moved as stop_moved

        if previous is not None:
            refresh_antimagic(ctx.state)
            compulsion_moved(ctx,frame,unit)
            stop_moved(ctx,frame,unit)
        terrain_moved(ctx,frame,unit,previous)
        prismatic_moved(ctx,frame,unit,previous,traversed=traversed)
        celestial_moved(ctx,frame,unit,previous)
        sixth_walls(ctx, frame, unit, previous, traversed=traversed)
        guard_zones(ctx, frame, unit, previous)
        if previous is not None:
            from .spells.level_02.terrain import position_changed
            from .spells.level_02.effects import refresh_bonds
            from .spells.level_02.prayer import maintain_targets
            from .spells.level_03.hazards import moved as hazard_moved
            from .spells.level_03.conjurations import position_changed as conjuration_moved
            from .spells.level_04.tentacles import trigger as trigger_tentacles
            from .spells.level_04.fire_wall import trigger as trigger_fire_wall
            from .spells.level_04.auras import woodland_trigger
            from .spells.level_04.vine import refresh_grapple
            from .cloud_zones import trigger as cloud_trigger

            from .spells.level_05.zones import moved as fifth_moved

            from .spells.level_06.control import moved as eyebite_moved

            from .spells.level_06.freezing import release_outside_ice

            eyebite_moved(ctx, frame, unit)
            release_outside_ice(ctx, frame, unit)
            position_changed(ctx, frame, unit, previous, traversed=traversed)
            fifth_moved(ctx, frame, unit, previous)
            hazard_moved(ctx, frame, unit, previous)
            cloud_trigger(ctx, frame, unit, previous)
            conjuration_moved(ctx, frame, unit, previous, traversed=traversed)
            trigger_tentacles(ctx, frame, unit, previous)
            trigger_fire_wall(ctx, frame, unit, previous, traversed=traversed)
            woodland_trigger(ctx, frame, unit, previous)
            refresh_grapple(ctx, frame, unit)
            refresh_bonds(ctx, frame)
            maintain_targets(ctx, frame)
            from .spells.cantrips.effects import refresh_lights
            from .sorcerer_surge import ignite_in_reach

            from .spells.level_01.attacks import refresh_links

            refresh_lights(ctx, frame, unit)
            refresh_links(ctx, frame)
            ignite_in_reach(ctx, frame, unit)
    for zone in list(ctx.state.zones) if only is None else [only]:
        if not unit.hp or zone not in ctx.state.zones or unit.id in zone.protected:
            continue
        if not zone_contains(ctx.state, zone, unit.location, unit.altitude):
            continue
        if previous is not None and zone_contains(ctx.state, zone, *previous):
            continue
        effect = zone.effect
        origin = (
            frame
            if effect.instance_id == frame.id
            else continuing_effect(frame, effect)
        )
        if effect.definition_id == GREASE and not save(
            ctx, origin, unit, "dex", effect.dc, spell=True
        ):
            unit.prone = True
            ctx.emit("prone", frame, target=unit.id)
        elif effect.definition_id == CLOUD:
            key = f"zone-hit:{effect.instance_id}:{unit.id}"
            if key in ctx.state.used_this_turn:
                continue
            ctx.state.used_this_turn.append(key)
            maximized = (
                zone.maximized
                and zone.created_round == ctx.state.round
                and ctx.state.current.id == effect.source_id
            )
            amount = damage_roll(
                ctx, origin, [4] * zone.damage_dice, "zone_damage", maximized=maximized
            )
            ctx.damage(origin, unit, amount, damage_type="slashing", spell=True)


def resolve_death_save(ctx, frame, unit):
    if (
        unit.hp
        or unit.side != "party"
        or unit.stable
        or unit.dead
        or unit.familiar
        or unit.summon_cast
        or unit.banished
    ):
        return
    from .d20 import test
    from .warlock_patrons import searing_vengeance

    if searing_vengeance(ctx, frame, unit):
        return
    from .fighter import indomitable, subclass as fighter_subclass
    from .spells.level_03.support import HOPEFUL

    survivor = fighter_subclass(unit, "champion", 18)
    advantage = survivor or has(unit, HOPEFUL) or "feat:durable" in unit.feature
    natural, bonus = test(ctx, frame, unit, "save:death", advantage=advantage)
    from .paladin import save_bonus

    from .spells.level_01.effects import bane_penalty

    total = (
        natural
        + bonus
        - bane_penalty(ctx, frame, unit)
        + blessing_bonus(ctx, frame, unit, "save")
        + save_bonus(ctx, frame, unit)
    )
    from .rogue import stroke

    if (natural == 1 or total < 10) and (
        fighter_bonus := indomitable(ctx, frame, unit, "death")
    ):
        reroll, modifiers = test(ctx, frame, unit, "save:death", advantage=advantage)
        total = reroll + total - natural - bonus + modifiers + fighter_bonus
        natural = reroll
    if (natural == 1 or total < 10) and stroke(ctx, frame, unit, "save:death"):
        total += 20 - natural
        natural = 20
    from .feats import fate

    total = fate(ctx, frame, unit, "save:death", total)
    if natural >= (18 if survivor else 20):
        ctx.heal(frame, unit, 1)
    elif natural == 1 or total < 10:
        unit.death_failures = min(3, unit.death_failures + (2 if natural == 1 else 1))
        unit.dead = unit.death_failures >= 3
        if unit.dead:
            from .ranger_companion import dismiss

            unit.died_round = ctx.state.round
            dismiss(ctx, frame, unit)
    else:
        unit.death_successes += 1
        unit.stable = unit.death_successes >= 3
    ctx.emit(
        "death_save",
        frame,
        target=unit.id,
        total=total,
        successes=unit.death_successes,
        failures=unit.death_failures,
        dead=unit.dead,
    )
