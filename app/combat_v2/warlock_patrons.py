"""Combat-only patron traits. Recovery choices are supplied by the party sheet."""

from .actions import check_turn
from .d20 import ask
from .effects import BLINDED, buff, clear_matching, disabled, drop_concentration, save
from .geometry import at_distance, open_cell, sees_creature, visible
from .registry import Action, Rule
from .state import CastFrame
from .warlock import INVESTMENT, charisma, invoked, level, pact_slot

FEY_STEP = "warlock.archfey.steps_of_the_fey"
ESCAPE = "warlock.archfey.misty_escape"
BEGUILING = "warlock.archfey.beguiling_defenses"
BEWITCHING = "warlock.archfey.bewitching_magic"
TAUNT = FEY_STEP + ".taunted"
DISAPPEAR = FEY_STEP + ".invisible"
TETHER = "warlock.great_old_one.clairvoyant_combatant"
THOUGHT = "warlock.great_old_one.thought_shield"
THRALL = "warlock.great_old_one.create_thrall"
RADIANT = "warlock.celestial.radiant_soul"
RESILIENCE = "warlock.celestial.celestial_resilience"
VENGEANCE = "warlock.celestial.searing_vengeance"
LUCK = "warlock.fiend.dark_ones_own_luck"
BLESSING = "warlock.fiend.dark_ones_blessing"
HURL = "warlock.fiend.hurl_through_hell"
EXILED = HURL + ".exiled"
RESET = "warlock.restore_patron_feature"

PATRONS = {
    "archfey": {"the-archfey", "archfey-patron", "archfey"},
    "celestial": {"the-celestial", "celestial-patron", "celestial"},
    "fiend": {"the-fiend", "fiend-patron", "fiend"},
    "great-old-one": {"the-great-old-one", "great-old-one-patron", "great-old-one"},
}
PATRON_SPELLS = {
    "archfey": {
        3: "calm-emotions faerie-fire misty-step phantasmal-force sleep",
        5: "blink plant-growth",
        7: "dominate-beast greater-invisibility",
        9: "dominate-person seeming",
    },
    "celestial": {
        3: "aid cure-wounds guiding-bolt lesser-restoration light sacred-flame",
        5: "daylight revivify",
        7: "guardian-of-faith wall-of-fire",
        9: "greater-restoration summon-celestial",
    },
    "fiend": {
        3: "burning-hands command scorching-ray suggestion",
        5: "fireball stinking-cloud",
        7: "fire-shield wall-of-fire",
        9: "geas insect-plague",
    },
    "great-old-one": {
        3: "detect-thoughts dissonant-whispers phantasmal-force tasha-s-hideous-laughter",
        5: "clairvoyance hunger-of-hadar",
        7: "confusion summon-aberration",
        9: "modify-memory telekinesis",
        10: "hex",
    },
}


def patron_name(name):
    return next((key for key, aliases in PATRONS.items() if name in aliases), None)


def patron(unit, key, minimum):
    return level(unit) >= minimum and patron_name(unit.warlock_patron) == key


def pools(subclass, rank, mod):
    table = {
        "archfey": [
            (3, FEY_STEP, "妖精步伐", max(1, mod), 0),
            (10, BEGUILING, "斗转星移", 1, 0),
        ],
        "celestial": [(14, VENGEANCE, "灼光复仇", 1, 0)],
        "fiend": [(6, LUCK, "黑暗强运", max(1, mod), 0), (14, HURL, "直坠噩梦", 1, 0)],
        "great-old-one": [(6, TETHER, "锐眼斗士", 1, 1)],
    }
    return [
        (key, name, maximum, short)
        for minimum, key, name, maximum, short in table.get(patron_name(subclass), ())
        if rank >= minimum
    ]


def resettable(unit):
    return {
        key
        for key, name, maximum, short in pools(
            unit.warlock_patron, level(unit), charisma(unit)
        )
        if key in {TETHER, BEGUILING, HURL} and not unit.resources.get(key, 0)
    }


def check_reset(ctx, unit, frame):
    check_turn(ctx, unit)
    options = resettable(unit)
    if (
        not options
        or not unit.spell_slots.get(pact_slot(unit), 0)
        or (frame and frame.option not in options)
    ):
        raise ValueError("Choose an exhausted feature and available pact slot")


def reset(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, slot=pact_slot(unit))
    unit.resources[frame.option] = 1
    ctx.emit("recovered_resource", frame, target=unit.id, resource=frame.option)
    ctx.finish()


def offer_teleport(ctx, frame, unit, key):
    from .spells.level_02.step import misty_points

    points = {f"{p.x},{p.y}": p for p in misty_points(ctx, unit)}
    if not points or not ctx.journal:
        return None
    choice = ask(ctx, frame, unit, key, unit, "teleport", target_ids=points)
    return points.get(choice)


def triggered_step(ctx, frame, unit, point, tag):
    from .spells.level_02.step import MISTY, misty

    options = ("refresh", "taunt", "disappear", "dread-from", "dread-to")
    choice = ask(ctx, frame, unit, tag + ".step", unit, "fey-step", target_ids=options)
    step = CastFrame(
        id=f"{frame.id}:{tag}",
        actor_id=unit.id,
        point=point,
        option=choice or None,
        spell_id=MISTY,
    )
    clear_matching(ctx, frame, unit, lambda effect: effect.definition_id == DISAPPEAR)
    misty(ctx, step)


def misty_escape(ctx, frame, unit):
    if not patron(unit, "archfey", 6) or not unit.reactions or disabled(unit):
        return
    slot = pact_slot(unit)
    free = unit.resources.get(FEY_STEP, 0)
    if not free and (
        not unit.spell_slots.get(slot, 0)
        or f"spellslot:{unit.id}" in ctx.state.used_this_turn
    ):
        return
    if point := offer_teleport(ctx, frame, unit, ESCAPE):
        ctx.spend(
            frame,
            unit,
            action="reactions",
            resource=FEY_STEP if free else None,
            slot=None if free else slot,
        )
        if not free:
            ctx.state.used_this_turn.append(f"spellslot:{unit.id}")
        triggered_step(ctx, frame, unit, point, ESCAPE)


def bewitching(ctx, frame, unit, subtle_school):
    if (
        patron(unit, "archfey", 14)
        and frame.slot
        and not frame.payment
        and subtle_school
    ):
        if point := offer_teleport(ctx, frame, unit, BEWITCHING):
            triggered_step(ctx, frame, unit, point, BEWITCHING)


def beguiling_qualifies(ctx, frame, owner):
    source = ctx.state.creatures[frame.actor_id]
    return (
        owner.id == frame.target_id
        and frame.hit
        and patron(owner, "archfey", 10)
        and owner.reactions
        and owner.resources.get(BEGUILING, 0)
        and not disabled(owner)
        and not ctx.state.allied(source, owner)
        and sees_creature(ctx.state, owner, source)
    )


def beguiling(ctx, frame, owner):
    ctx.spend(frame, owner, action="reactions", resource=BEGUILING)
    frame.halve_damage = True


def check_tether(ctx, unit, frame):
    from .casting import targets

    check_turn(ctx, unit)
    if (
        not patron(unit, "great-old-one", 6)
        or not unit.bonus_actions
        or not unit.resources.get(TETHER, 0)
    ):
        raise ValueError("Clairvoyant Combatant is unavailable")
    if frame:
        (target,) = targets(ctx, frame, 30)
        if target is unit or not target.hp:
            raise ValueError("Choose another living creature")


def tether(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    target = ctx.state.creatures[frame.targets[0]]
    ctx.spend(frame, unit, action="bonus_actions", resource=TETHER)
    for other in ctx.state.creatures.values():
        clear_matching(
            ctx,
            frame,
            other,
            lambda e: e.definition_id == TETHER and e.source_id == unit.id,
        )
    if not save(ctx, frame, target, "wis", unit.spell_dc):
        buff(ctx, frame, target, TETHER, seconds=level(unit) * 60)
    ctx.finish()


def link_modifiers(actor, target):
    return (
        any(e.definition_id == TETHER and e.source_id == actor.id for e in target.buff),
        any(
            (e.definition_id == TETHER and e.source_id == target.id)
            or (e.definition_id == TAUNT and e.source_id != target.id)
            for e in actor.buff
        ),
    )


def thrall_hex_dice(ctx, frame, attacker, target):
    from .spells.level_01.hex import HEXED

    key = f"{THRALL}:{attacker.id}"
    if (
        attacker.summon_spell == "spell.summon-aberration"
        and attacker.summoner
        and key not in ctx.state.used_this_turn
    ):
        owner = ctx.state.creatures.get(attacker.summoner)
        if (
            owner
            and patron(owner, "great-old-one", 14)
            and any(
                e.definition_id == HEXED and e.source_id == owner.id
                for e in target.buff
            )
        ):
            ctx.state.used_this_turn.append(key)
            return ("psychic", 6)
    return None


def dark_luck(ctx, frame, unit, purpose, total, dc):
    if (
        ctx.journal
        and patron(unit, "fiend", 6)
        and unit.resources.get(LUCK, 0)
        and (dc is None or total < dc)
        and purpose != "save:death"
        and ask(ctx, frame, unit, LUCK, unit, purpose, option=str(total))
    ):
        ctx.spend(frame, unit, resource=LUCK)
        return ctx.roll(frame, 10, LUCK)
    return 0


def hurl(ctx, frame, unit):
    target = ctx.state.creatures[frame.target_id]
    ctx.spend(frame, unit, resource=HURL)
    ctx.state.used_this_turn.append(f"{HURL}:{unit.id}")
    if not save(ctx, frame, target, "cha", unit.spell_dc):
        # The triggering attack resolves before removal from the battlefield.
        frame.exile_target = True


def exile(ctx, frame, unit, target):
    if not frame.exile_target or not target.hp:
        return
    if target.creature_type != "fiend":
        ctx.damage(
            frame,
            target,
            sum(ctx.roll(frame, 10, HURL) for _ in range(8)),
            damage_type="psychic",
        )
    if target.hp:
        drop_concentration(ctx, frame, target)
        target.banished = True
        buff(ctx, frame, target, EXILED, until_next_source_end=True)
        ctx.emit("banished", frame, target=target.id)


def return_exile(ctx, frame, target):
    target.banished = False
    state = ctx.state
    if not open_cell(state, target.location, target, target.altitude):
        ordered = sorted(
            state.cells,
            key=lambda tile: (
                at_distance(state, target.location, tile.location),
                tile.location.y,
                tile.location.x,
            ),
        )
        landing = next(
            (
                tile.location
                for tile in ordered
                if open_cell(state, tile.location, target)
            ),
            None,
        )
        if landing is not None:
            target.location, target.altitude = landing, 0
    ctx.emit("banishment_ended", frame, target=target.id)


def check_resilience_targets(ctx, frame, unit):
    if not patron(unit, "celestial", 10):
        raise ValueError("Only Celestial Resilience accepts allies")
    if len(frame.targets) > 5 or len(set(frame.targets)) != len(frame.targets):
        raise ValueError("Choose up to five other creatures")
    for key in frame.targets:
        target = ctx.state.creatures.get(key)
        if (
            target is None
            or target is unit
            or not target.hp
            or not sees_creature(ctx.state, unit, target)
        ):
            raise ValueError("Celestial Resilience requires a visible creature")


def resilience(ctx, frame, unit):
    if patron(unit, "celestial", 10):
        ctx.grant_temp_hp(frame, unit, max(0, level(unit) + charisma(unit)))
        for key in frame.targets:
            target = ctx.state.creatures[key]
            ctx.grant_temp_hp(frame, target, max(0, level(unit) // 2 + charisma(unit)))


def before_damage(ctx, frame, target, amount):
    if not ctx.journal or not amount or getattr(frame, "reflected", False):
        return amount
    for owner in ctx.state.creatures.values():
        if (
            target.familiar
            and target.summoner == owner.id
            and invoked(owner, INVESTMENT)
            and owner.reactions
            and not disabled(owner)
            and ask(ctx, frame, owner, INVESTMENT, target, "resist-damage")
        ):
            ctx.spend(frame, owner, action="reactions")
            return amount // 2
    return amount


def after_damage(ctx, frame, target, source, parts, amount, fell):
    from .spells.level_02.step import within

    from .state import ActionFrame

    if fell:
        for unit in ctx.state.creatures.values():
            if (
                patron(unit, "fiend", 3)
                and unit.hp
                and not ctx.state.allied(unit, target)
                and (
                    unit is source
                    or within(ctx.state, unit, target.location, target.altitude, 10)
                )
            ):
                ctx.grant_temp_hp(frame, unit, max(1, level(unit) + charisma(unit)))
    if not amount or getattr(frame, "reflected", False):
        return
    retaliation = ActionFrame(
        id=f"{frame.id}:retaliation:{target.id}", actor_id=target.id, reflected=True
    )
    if source and source is not target and source.hp and not source.banished:
        if patron(target, "great-old-one", 10) and parts.get("psychic"):
            ctx.damage(
                retaliation,
                source,
                min(amount, parts["psychic"]),
                damage_type="psychic",
            )
        if (
            getattr(frame, "halve_damage", False)
            and (
                not ctx.journal
                or ask(
                    ctx, frame, target, BEGUILING + ".retaliate", source, "retaliate"
                )
            )
            and not save(ctx, retaliation, source, "wis", target.spell_dc)
        ):
            ctx.damage(retaliation, source, amount, damage_type="psychic")
    misty_escape(ctx, frame, target)


WARLOCK_PATRON_ACTIONS = (
    Action(
        TETHER,
        "feature:great-old-one-patron-6-clairvoyant-combatant",
        check_tether,
        tether,
        CastFrame,
    ),
    Action(RESET, "feature:warlock-patron", check_reset, reset, CastFrame),
)
WARLOCK_PATRON_RULES = (
    Rule(
        BEGUILING,
        "feature:archfey-patron-10-beguiling-defenses",
        "optional",
        "attack.final_hit",
        beguiling,
        beguiling_qualifies,
        priority=90,
        innate=True,
    ),
    Rule(
        HURL,
        "feature:fiend-patron-14-hurl-through-hell",
        "optional",
        "attack.final_hit",
        hurl,
        lambda c, f, u: u.id == f.actor_id
        and patron(u, "fiend", 14)
        and u.resources.get(HURL)
        and f"{HURL}:{u.id}" not in c.state.used_this_turn,
        priority=105,
        innate=True,
    ),
)


def searing_vengeance(ctx, frame, fallen):
    from .spells.level_02.step import within

    if not ctx.journal:
        return False
    for owner in ctx.state.creatures.values():
        if (
            not patron(owner, "celestial", 14)
            or not owner.resources.get(VENGEANCE, 0)
            or owner.banished
            or (owner is not fallen and (disabled(owner) or not ctx.state.allied(owner, fallen)))
            or not within(ctx.state, owner, fallen.location, fallen.altitude, 60)
            or not ask(ctx, frame, owner, VENGEANCE, fallen, "before-death-save")
        ):
            continue
        from .state import ActionFrame

        flare = ActionFrame(id=f"{frame.id}:searing-vengeance", actor_id=owner.id)
        ctx.spend(flare, owner, resource=VENGEANCE)
        ctx.heal(flare, fallen, max(1, fallen.max_hp // 2))
        if fallen.prone and ask(
            ctx, frame, fallen, VENGEANCE + ".stand", fallen, "stand"
        ):
            fallen.prone = False
        damage = None
        for target in list(ctx.state.creatures.values()):
            if (
                not target.hp
                or target.banished
                or not within(ctx.state, target, fallen.location, fallen.altitude, 30)
                or not ask(
                    ctx, frame, owner, VENGEANCE + ".target", target, "radiant-damage"
                )
            ):
                continue
            if damage is None:
                damage = max(
                    0,
                    charisma(owner)
                    + sum(ctx.roll(flare, 8, VENGEANCE) for _ in range(2)),
                )
            ctx.damage(flare, target, damage, damage_type="radiant")
            if target.hp:
                buff(ctx, flare, target, BLINDED, option="end-current-turn")
        return True
    return False
