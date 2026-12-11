"""Warlock pact resources and individual Eldritch Invocation handlers."""

from dataclasses import dataclass

from .actions import ATTACK, check_turn, legal_attack_target
from .effects import buff, disabled
from .geometry import at_distance, brightness
from .registry import Action, Rule
from .state import AttackFrame, CastFrame, DamageDie, PendingAction, Weapon
from .weapon_mastery import proficiency_bonus

PREFIX = "warlock.invocation."
BLADE = PREFIX + "pact-of-the-blade"
CHAIN = PREFIX + "pact-of-the-chain"
TOME = PREFIX + "pact-of-the-tome"
THIRSTING = PREFIX + "thirsting-blade"
DEVOURING = PREFIX + "devouring-blade"
SMITE = PREFIX + "eldritch-smite"
LIFE = PREFIX + "lifedrinker"
FUNNEL = PREFIX + "health-funnel"
MIND = PREFIX + "eldritch-mind"
DEVIL = PREFIX + "devils-sight"
WITCH = PREFIX + "witch-sight"
AGONIZING = PREFIX + "agonizing-blast"
SPEAR = PREFIX + "eldritch-spear"
REPEL = PREFIX + "repelling-blast"
ARMOR = PREFIX + "armor-of-shadows"
VIGOR = PREFIX + "fiendish-vigor"
SHADOWS = PREFIX + "one-with-shadows"
LEAP = PREFIX + "otherworldly-leap"
ASCENDANT = PREFIX + "ascendant-step"
MYRIAD = PREFIX + "master-of-myriad-forms"
DEPTHS = PREFIX + "gift-of-the-depths"
INVESTMENT = PREFIX + "investment-of-the-chain-master"
PROTECTORS = PREFIX + "gift-of-the-protectors"
GAZE = PREFIX + "gaze-of-two-minds"
CUNNING = "warlock.magical_cunning"
ARCANUM = "warlock.mystic_arcanum:"
SMITE_PRONE = SMITE + ".prone"
LIFE_HEAL = LIFE + ".heal"
CHAIN_ATTACK = CHAIN + ".attack"
CHAIN_COMMAND = INVESTMENT + ".command"
PROTECTOR_NAMES = PROTECTORS + ".names"
CHAIN_FREE = CHAIN + ".find-familiar"

AT_WILL = {
    "spell.mage-armor": ARMOR,
    "spell.false-life": VIGOR,
    "spell.invisibility": SHADOWS,
    "spell.find-familiar": CHAIN_FREE,
}


@dataclass(frozen=True)
class Invocation:
    id: str
    name: str
    minimum: int = 1
    requires: str | None = None
    source: str = "2024 Player’s Handbook"
    combat: bool = True


INVOCATIONS = {
    r.id: r
    for r in (
        Invocation(BLADE, "刃之魔契"),
        Invocation(CHAIN, "链之魔契"),
        Invocation(TOME, "书之魔契"),
        Invocation(MIND, "魔能意志"),
        Invocation(ARMOR, "幽影护甲"),
        Invocation(AGONIZING, "苦痛魔爆", 2),
        Invocation(SPEAR, "魔能长枪", 2),
        Invocation(REPEL, "斥力魔爆", 2),
        Invocation(DEVIL, "魔鬼视界", 2),
        Invocation(VIGOR, "邪魔活力", 2),
        Invocation(LEAP, "超凡跳跃", 2, combat=False),
        Invocation(FUNNEL, "生命通道", 2, source="World of Warcraft 补充规则"),
        Invocation(THIRSTING, "饥渴魔刃", 5, BLADE),
        Invocation(SMITE, "魔能斩", 5, BLADE),
        Invocation(ASCENDANT, "星移步法", 5, combat=False),
        Invocation(GAZE, "共视感官", 5),
        Invocation(DEPTHS, "深海赠礼", 5),
        Invocation(INVESTMENT, "链主赋能", 5, CHAIN),
        Invocation(MYRIAD, "万形之主", 5, combat=False),
        Invocation(SHADOWS, "融身入影", 5),
        Invocation(LIFE, "饮命者", 9, BLADE),
        Invocation(PROTECTORS, "守护馈赠", 9, TOME),
        Invocation(DEVOURING, "灭世魔刃", 12, THIRSTING),
        Invocation(WITCH, "巫术视界", 15),
        Invocation(PREFIX + "mask-of-many-faces", "千面之脸", 2, combat=False),
        Invocation(PREFIX + "misty-visions", "迷雾幻影", 2, combat=False),
        Invocation(
            PREFIX + "lessons-of-the-first-ones", "原初之一的教习", 2, combat=False
        ),
        Invocation(PREFIX + "whispers-of-the-grave", "坟墓低语", 7, combat=False),
        Invocation(PREFIX + "visions-of-distant-realms", "穹宇尽视", 9, combat=False),
    )
}


def level(unit):
    return unit.classes.get("warlock", 0)


def charisma(unit):
    return (unit.ability_scores.get("cha", 10) - 10) // 2


def invoked(unit, key, spell=None):
    entry = INVOCATIONS.get(key)
    selected = unit.invocations.get(key)
    return bool(
        entry
        and level(unit) >= entry.minimum
        and selected is not None
        and (entry.requires is None or invoked(unit, entry.requires))
        and (spell is None or spell in selected)
    )


def pact_slot(unit):
    if not level(unit):
        return None
    return str(min(5, (level(unit) + 1) // 2))


def pact_attack_count(unit):
    return 3 if invoked(unit, DEVOURING) else 2 if invoked(unit, THIRSTING) else 1


def pact_weapon(actor, weapon, frame):
    if weapon.id != actor.pact_weapon or not invoked(actor, BLADE):
        return weapon
    element = frame.damage_choice
    if element not in (None, "necrotic", "psychic", "radiant"):
        raise ValueError("Invalid pact weapon damage type")
    model = {"damage_type": element or weapon.damage_type}
    if frame.pact_charisma:
        attack_bonus = charisma(actor) + proficiency_bonus(actor)
        model.update(
            attack_ability="cha",
            attack_bonus=attack_bonus,
            damage_bonus=charisma(actor),
        )
    return weapon.model_copy(update=model)


def check_feature(ctx, actor, frame, key, budget="bonus_actions"):
    check_turn(ctx, actor)
    if not invoked(actor, key) or not getattr(actor, budget):
        raise ValueError("Invocation is unavailable")


def bondable(unit, weapon):
    from .equipment import held_weapons

    return (
        weapon
        and weapon.magical
        and weapon.id not in unit.fighter_unavailable_weapons
        and (unit.hand_weapons is None or weapon.id in held_weapons(unit))
        and weapon.attuned_to in {None, unit.id}
        and weapon.pact_owner in {None, unit.id}
    )


def check_blade(ctx, actor, frame):
    check_feature(ctx, actor, frame, BLADE)
    if frame:
        from app.dnd_catalog import WEAPONS

        spec = WEAPONS.get(frame.option, {})
        existing = actor.weapons.get(frame.option)
        if actor.hand_weapons is not None and not bondable(actor, existing):
            from .equipment import held_weapons

            held = held_weapons(actor)
            if actor.pact_weapon and actor.pact_weapon.startswith("pact:"):
                held.discard(actor.pact_weapon)
            if len(held) + int(actor.shield_worn) >= 2:
                raise ValueError("召唤契约武器需要一只空手")
        if (
            not (
                bondable(actor, existing)
                or spec
                and "ranged" not in spec["properties"]
            )
            or frame.targets
            or frame.point
        ):
            raise ValueError(
                "Choose a melee weapon to conjure or an equipped magic weapon to bond"
            )


def blade(ctx, frame):
    from app.dnd_catalog import WEAPONS
    from .equipment import release_weapon, take_weapon

    owner = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, owner, action="bonus_actions")
    previous = owner.weapons.get(owner.pact_weapon)
    if previous and owner.pact_weapon.startswith("pact:"):
        release_weapon(owner, owner.pact_weapon)
        owner.weapons.pop(owner.pact_weapon)
    elif previous:
        previous.pact_owner = None
    existing = owner.weapons.get(frame.option)
    if bondable(owner, existing):
        existing.pact_owner = owner.id
        owner.pact_weapon = existing.id
        owner.pact_attacks = 0
        ctx.emit("pact_weapon", frame, target=owner.id, weapon=existing.id)
        ctx.finish()
        return
    spec = WEAPONS[frame.option]
    dice, sides = map(int, spec["damage"].split("d"))
    key = f"pact:{frame.option}"
    finesse = "finesse" in spec["properties"]
    ability = (
        max(("str", "dex"), key=lambda score: owner.ability_scores.get(score, 10))
        if finesse
        else "str"
    )
    bonus = (owner.ability_scores.get(ability, 10) - 10) // 2
    owner.weapons[key] = Weapon(
        id=key,
        base_id=frame.option,
        damage_type=spec["damage_type"],
        magical=True,
        pact_owner=owner.id,
        reach=10 if "reach" in spec["properties"] else 5,
        finesse=finesse,
        attack_ability=ability,
        attack_bonus=bonus + proficiency_bonus(owner),
        damage_bonus=bonus,
        damage_dice=dice,
        damage_sides=sides,
    )
    take_weapon(owner, owner.weapons[key])
    owner.pact_weapon = key
    owner.pact_attacks = 0
    ctx.emit("pact_weapon", frame, target=owner.id, weapon=key)
    ctx.finish()


def pact_hit(ctx, frame, unit, invocation):
    return (
        unit.id == frame.actor_id
        and invoked(unit, invocation)
        and frame.spell_weapon is None
        and frame.weapon_id == unit.pact_weapon
        and f"{invocation}:{unit.id}" not in ctx.state.used_this_turn
    )


def smite(ctx, frame, unit):
    slot = pact_slot(unit)
    ctx.spend(frame, unit, slot=slot)
    ctx.state.used_this_turn.append(f"{SMITE}:{unit.id}")
    frame.typed_damage.extend(
        [DamageDie(damage_type="force", sides=8)] * (int(slot) + 1)
    )


def smite_prone(ctx, frame, unit):
    victim = ctx.state.creatures[frame.target_id]
    victim.prone = True
    ctx.emit("prone", frame, target=victim.id)


def drink_heal(ctx, frame, unit):
    spend_hit_dice(ctx, frame, unit, 1)
    con = (unit.ability_scores.get("con", 10) - 10) // 2
    ctx.heal(frame, unit, max(1, ctx.roll(frame, unit.hit_die, "hit-die") + con))


def spend_hit_dice(ctx, frame, unit, count):
    if count > unit.hit_dice:
        raise ValueError("Insufficient Hit Dice")
    unit.hit_dice -= count
    ctx.emit("spent", frame, owner=unit.id, resource="hit-dice", amount=count)


def controlled_fiend(ctx, unit, target):
    return (
        target.hp
        and target.summoner == unit.id
        and (target.familiar or target.creature_type == "fiend")
    )


def check_funnel(ctx, unit, frame):
    check_feature(ctx, unit, frame, FUNNEL)
    available = [
        t.id for t in ctx.state.creatures.values() if controlled_fiend(ctx, unit, t)
    ]
    if (
        not available
        or not unit.hit_dice
        or (
            frame
            and (
                len(frame.targets) != 1
                or frame.targets[0] not in available
                or (frame.dice_count or 1) > unit.hit_dice
            )
        )
    ):
        raise ValueError("Choose a controlled familiar or Fiend and available Hit Dice")


def funnel(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    target = ctx.state.creatures[frame.targets[0]]
    count = frame.dice_count or 1
    ctx.spend(frame, unit, action="bonus_actions")
    spend_hit_dice(ctx, frame, unit, count)
    amount = sum(
        ctx.roll(frame, unit.hit_die, "hit-die") + charisma(unit) for _ in range(count)
    )
    ctx.grant_temp_hp(frame, target, max(0, amount))
    ctx.finish()


def free_casts(ctx, actor, spell_id, rank):
    choices = set()
    key = AT_WILL.get(spell_id)
    if key and invoked(actor, CHAIN if key == CHAIN_FREE else key):
        if (
            key != SHADOWS
            or brightness(ctx.state, actor.location, actor.altitude) != "bright"
        ):
            choices.add(key)
    if spell_id in actor.arcanum and 6 <= rank <= 9 and level(actor) >= 2 * rank - 1:
        if actor.resources.get(ARCANUM + spell_id, 0):
            choices.add(ARCANUM + spell_id)
    from .warlock_patrons import FEY_STEP, patron
    from .spells.level_02.step import MISTY

    if (
        spell_id == MISTY
        and patron(actor, "archfey", 3)
        and actor.resources.get(FEY_STEP)
    ):
        choices.add(FEY_STEP)
    return choices


def validate_free_target(ctx, frame):
    if frame.payment in {
        ARMOR,
        SHADOWS,
        LEAP,
        ASCENDANT,
        MYRIAD,
    } and frame.targets not in ([], [frame.actor_id]):
        raise ValueError("This invocation only targets the caster")


def spell_range(actor, spell_id, base):
    return (
        base + 30 * level(actor)
        if base >= 10 and invoked(actor, SPEAR, spell_id)
        else base
    )


def check_companion_attack(ctx, actor, frame, *, quick):
    from .actions import check_flexible_action_budget

    check_turn(ctx, actor)
    if not invoked(actor, INVESTMENT if quick else CHAIN):
        raise ValueError("Requires the corresponding chain invocation")
    if quick and not actor.bonus_actions:
        raise ValueError("No bonus action")
    if not quick and not actor.pact_attacks:
        check_flexible_action_budget(actor, frame)
    for companion in ctx.state.creatures.values():
        if (
            not companion.familiar
            or companion.summoner != actor.id
            or disabled(companion)
        ):
            continue
        if not quick and not companion.reactions:
            continue
        if quick and f"chain-command:{companion.id}" in ctx.state.used_this_turn:
            continue
        if frame and (len(frame.targets) != 2 or frame.targets[0] != companion.id):
            continue
        for target in ctx.state.creatures.values():
            if (not frame or target.id == frame.targets[1]) and any(
                legal_attack_target(ctx.state, companion, target, weapon)
                for weapon in companion.weapons.values()
            ):
                return
    raise ValueError("No eligible familiar attack")


def companion_attack(ctx, frame, *, quick):
    owner = ctx.state.creatures[frame.actor_id]
    if frame.stage == "build":
        familiar, target = (ctx.state.creatures[key] for key in frame.targets)
        if quick:
            ctx.spend(frame, owner, action="bonus_actions")
            ctx.state.used_this_turn.append(f"chain-command:{familiar.id}")
        elif owner.pact_attacks:
            owner.pact_attacks -= 1
        else:
            ctx.spend(frame, owner, action="actions")
        weapon = next(
            w
            for w in familiar.weapons.values()
            if legal_attack_target(ctx.state, familiar, target, w)
        )
        if invoked(owner, INVESTMENT) and frame.option in {"radiant", "necrotic"}:
            weapon = weapon.model_copy(update={"damage_type": frame.option})
        frame.stage = "complete"
        ctx.state.pending = PendingAction(
            action_id=ATTACK,
            parent=ctx.state.pending,
            frame=AttackFrame(
                id=f"{frame.id}:familiar",
                actor_id=familiar.id,
                target_id=target.id,
                weapon_id=weapon.id,
                spell_weapon=weapon,
                reaction=not quick,
            ),
        )
    else:
        ctx.finish()


def check_gaze(ctx, unit, frame):
    from .casting import targets

    check_feature(ctx, unit, frame, GAZE)
    if frame:
        current = next((e.option for e in unit.buff if e.definition_id == GAZE), None)
        if not frame.targets:
            target = ctx.state.creatures.get(current)
            if not target or not target.hp or target.banished:
                raise ValueError("No connection to maintain")
        else:
            targets(ctx, frame, 5, willing=True)
            if frame.targets == [unit.id]:
                raise ValueError("Choose another creature")


def gaze(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    target_id = (
        frame.targets[0]
        if frame.targets
        else next(e.option for e in unit.buff if e.definition_id == GAZE)
    )
    ctx.spend(frame, unit, action="bonus_actions")
    buff(ctx, frame, unit, GAZE, option=target_id, until_next_source_end=True)
    ctx.finish()


def spell_origin(ctx, frame, caster):
    if frame.through_duplicate:
        from .cleric import duplicate_origin

        return duplicate_origin(ctx, frame, caster)
    if not frame.through_gaze:
        return caster
    link = next(
        (
            ctx.state.creatures.get(e.option)
            for e in caster.buff
            if e.definition_id == GAZE
        ),
        None,
    )
    if (
        not link
        or not link.hp
        or link.banished
        or at_distance(
            ctx.state, caster.location, link.location, caster.altitude, link.altitude
        )
        > 60
    ):
        raise ValueError("Linked spell origin unavailable")
    return link


PROTECTOR_PAGE = PROTECTORS + ".page"


def book_owner(ctx, actor, frame):
    if frame.option == "erase":
        if not invoked(actor, PROTECTORS):
            raise ValueError("Only the book's owner can erase a name")
        return actor
    from .casting import targets

    (owner,) = targets(ctx, frame, 5, willing=True)
    if frame.option != "write" or not invoked(owner, PROTECTORS):
        raise ValueError("Choose a willing keeper of an eligible book")
    return owner


def check_protector_page(ctx, unit, frame):
    check_turn(ctx, unit)
    if not unit.actions or not any(
        invoked(owner, PROTECTORS) and owner.hp and ctx.state.allied(owner, unit)
        for owner in ctx.state.creatures.values()
    ):
        raise ValueError("No Action or book available")
    if frame:
        owner = book_owner(ctx, unit, frame)
        names = owner.invocations.get(PROTECTOR_NAMES, [])
        if frame.option == "write":
            if unit.id in names or len(names) >= max(1, charisma(owner)):
                raise ValueError("The name is already present or the page is full")
        else:
            from .casting import targets

            (target,) = targets(ctx, frame, 5)
            if target.id not in names:
                raise ValueError("That name is not present")


def protector_page(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    owner = book_owner(ctx, unit, frame)
    names = owner.invocations.setdefault(PROTECTOR_NAMES, [])
    ctx.spend(frame, unit, action="actions")
    if frame.option == "write":
        name = unit.id
        names.append(name)
    else:
        name = frame.targets[0]
        names.remove(name)
    ctx.emit(
        "protector_page", frame, target=name, operation=frame.option, book=owner.id
    )
    ctx.finish()


def protector(ctx, frame, target):
    for key in ctx.state.order:
        owner = ctx.state.creatures[key]
        if (
            invoked(owner, PROTECTORS)
            and owner.resources.get(PROTECTORS)
            and target.id in owner.invocations.get(PROTECTOR_NAMES, [])
        ):
            ctx.spend(frame, owner, resource=PROTECTORS)
            target.hp = 1
            ctx.emit("death_prevented", frame, target=target.id, source=owner.id)
            break


def check_cunning(ctx, unit, frame):
    from .warlock_patrons import check_resilience_targets

    check_turn(ctx, unit)
    slot = pact_slot(unit)
    if level(unit) < 2 or not unit.actions or not unit.resources.get(CUNNING):
        raise ValueError("Magical Cunning is unavailable")
    if unit.spell_slots.get(slot, 0) >= unit.spell_slot_maxima.get(slot, 0):
        raise ValueError("No expended pact slot")
    if frame and frame.targets:
        check_resilience_targets(ctx, frame, unit)


def cunning(ctx, frame):
    from .effects import drop_concentration
    from .state import Ritual
    from .warlock_patrons import resilience

    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="actions")
    ritual = unit.ritual
    if not ritual or ritual.purpose != CUNNING:
        drop_concentration(ctx, frame, unit)
        unit.ritual = Ritual(
            id=frame.id,
            purpose=CUNNING,
            started_round=ctx.state.round,
            maintained_round=ctx.state.round,
        )
        unit.concentration = frame.id
    elif ritual.maintained_round != ctx.state.round:
        ritual.rounds += 1
        ritual.maintained_round = ctx.state.round
    else:
        raise ValueError("Can only maintain a ritual once each round")
    if unit.ritual.rounds >= 10:
        drop_concentration(ctx, frame, unit)
        ctx.spend(frame, unit, resource=CUNNING)
        slot = pact_slot(unit)
        total = unit.spell_slot_maxima[slot]
        restored = total if level(unit) >= 20 else (total + 1) // 2
        unit.spell_slots[slot] = min(total, unit.spell_slots.get(slot, 0) + restored)
        ctx.emit(
            "pact_slots_restored",
            frame,
            target=unit.id,
            remaining=unit.spell_slots[slot],
        )
        resilience(ctx, frame, unit)
    ctx.finish()


WARLOCK_ACTIONS = (
    Action(BLADE, "invocation:pact-of-the-blade", check_blade, blade, CastFrame),
    Action(FUNNEL, "invocation:health-funnel", check_funnel, funnel, CastFrame),
    Action(
        CUNNING, "feature:warlock-2-magical-cunning", check_cunning, cunning, CastFrame
    ),
    Action(
        CHAIN_ATTACK,
        "invocation:pact-of-the-chain",
        lambda c, u, f: check_companion_attack(c, u, f, quick=False),
        lambda c, f: companion_attack(c, f, quick=False),
        CastFrame,
    ),
    Action(
        CHAIN_COMMAND,
        "invocation:investment-of-the-chain-master",
        lambda c, u, f: check_companion_attack(c, u, f, quick=True),
        lambda c, f: companion_attack(c, f, quick=True),
        CastFrame,
    ),
    Action(GAZE, "invocation:gaze-of-two-minds", check_gaze, gaze, CastFrame),
    Action(
        PROTECTOR_PAGE,
        "invocation:gift-of-the-protectors",
        check_protector_page,
        protector_page,
        CastFrame,
    ),
)
WARLOCK_RULES = (
    Rule(
        SMITE,
        "invocation:eldritch-smite",
        "optional",
        "attack.final_hit",
        smite,
        lambda c, f, u: pact_hit(c, f, u, SMITE) and u.spell_slots.get(pact_slot(u), 0),
        innate=True,
    ),
    Rule(
        SMITE_PRONE,
        "invocation:eldritch-smite",
        "optional",
        "attack.final_hit",
        smite_prone,
        lambda c, f, u: u.id == f.actor_id
        and any(die.damage_type == "force" for die in f.typed_damage)
        and c.state.creatures[f.target_id].size <= 4,
        priority=101,
        innate=True,
    ),
)


def offer_lifedrinker(ctx, frame, unit):
    if ctx.journal and pact_hit(ctx, frame, unit, LIFE):
        from .d20 import ask

        choice = ask(
            ctx,
            frame,
            unit,
            LIFE,
            ctx.state.creatures[frame.target_id],
            "hit",
            target_ids=("necrotic", "psychic", "radiant"),
        )
        if choice:
            ctx.state.used_this_turn.append(f"{LIFE}:{unit.id}")
            frame.typed_damage.append(DamageDie(damage_type=choice, sides=6))
            if unit.hit_dice and ask(ctx, frame, unit, LIFE_HEAL, unit, "heal"):
                drink_heal(ctx, frame, unit)
