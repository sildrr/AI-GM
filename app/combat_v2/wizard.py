"""2024 wizard combat traits and their shared spell and roll hooks."""

from .actions import check_turn
from .d20 import ask
from .geometry import at_distance, sees_creature, visible
from .registry import Action, Buff, DamageFilter, Rule, TestReplacement
from .state import CastFrame

MASTERY = "wizard.spell_mastery"
SIGNATURE = "wizard.signature_spells"
ARCANE_WARD = "wizard.abjurer.arcane_ward"
WARD_RESTORE = ARCANE_WARD + ".restore"
PROJECT_WARD = "wizard.abjurer.projected_ward"
SPELL_BREAKER = "wizard.abjurer.spell_breaker"
PORTENT = "wizard.diviner.portent"
THIRD_EYE = "wizard.diviner.third_eye"
EYE_DARKVISION = THIRD_EYE + ".darkvision"
EYE_INVISIBLE = THIRD_EYE + ".see_invisibility"
ILLUSORY_SELF = "wizard.illusionist.illusory_self"
ILLUSORY_REFRESH = ILLUSORY_SELF + ".restore"
OVERCHANNEL = "wizard.evoker.overchannel"
SEE_INVISIBLE = "spell.see-invisibility.effect"
TRUE_SIGHT = "spell.true-seeing.effect"
INVISIBLE = "spell.invisibility.effect"
GREATER_INVISIBLE = "spell.greater-invisibility.effect"
MAGE_ARMOR = "spell.mage-armor.effect"

# Spell identifiers are independent from translations and source aliases.
EVOCATION = {
    "spell." + key
    for key in (
        "acid-splash",
        "fire-bolt",
        "fireball",
        "light",
        "magic-missile",
        "burning-hands",
        "shatter",
        "lightning-bolt",
        "healing-word",
        "mass-healing-word",
        "guiding-bolt",
        "cure-wounds",
        "starry-wisp",
        "shocking-grasp",
        "ray-of-frost",
        "chromatic-orb",
        "witch-bolt",
        "thunderwave",
        "hellish-rebuke",
        "searing-smite",
        "thunderous-smite",
        "continual-flame",
        "flaming-sphere",
        "flame-blade",
        "melf-s-acid-arrow",
        "moonbeam",
        "scorching-ray",
        "bigby-s-hand",
        "jallarzi-s-storm-of-radiance",
        "chain-lightning",
        "wall-of-ice",
        "otiluke-s-freezing-sphere",
        "sunbeam",
        "blade-barrier",
        "delayed-blast-fireball",
        "divine-word",
        "fire-storm",
        "mordenkainen-s-sword",
        "prismatic-spray",
        "sunburst",
        "meteor-swarm",
    )
}
ABJURATION = {
    "spell." + key
    for key in (
        "shield",
        "mage-armor",
        "counterspell",
        "shield-of-faith",
        "armor-of-agathys",
        "sanctuary",
        "arcane-vigor",
        "protection-from-poison",
        "warding-bond",
        "prayer-of-healing",
        "circle-of-power",
        "globe-of-invulnerability",
        "antimagic-field",
        "holy-aura",
        "prismatic-wall",
        "dispel-magic",
    )
}
DIVINATION = {"spell.see-invisibility", "spell.true-seeing", "spell.mind-spike"}
ILLUSION = {
    "spell." + key
    for key in (
        "color-spray",
        "minor-illusion",
        "silent-image",
        "invisibility",
        "greater-invisibility",
        "blur",
        "weird",
    )
}
DAMAGING = {
    "spell." + key
    for key in (
        "acid-splash",
        "fire-bolt",
        "fireball",
        "magic-missile",
        "burning-hands",
        "shatter",
        "lightning-bolt",
        "cloud-of-daggers",
        "ice-knife",
        "chromatic-orb",
        "witch-bolt",
        "thunderwave",
        "ray-of-sickness",
        "flaming-sphere",
        "flame-blade",
        "melf-s-acid-arrow",
        "scorching-ray",
        "mind-spike",
        "moonbeam",
        "dragon-s-breath",
        "spike-growth",
    )
}
ALWAYS_PREPARED = {
    "abjurer": (10, {"spell.counterspell"}),
    "illusionist": (6, {"spell.summon-beast", "spell.summon-fey"}),
}


def level(unit):
    return unit.classes.get("wizard", 0)


def school(unit, name, minimum=3):
    return unit.wizard_school == name and level(unit) >= minimum


def intelligence(unit):
    return (unit.ability_scores.get("int", 10) - 10) // 2


def wizard_spell(unit, spell_id):
    return spell_id in unit.wizard_spells or (
        bool(level(unit))
        and set(unit.classes) == {"wizard"}
        and spell_id in DAMAGING | EVOCATION | ABJURATION | DIVINATION | ILLUSION
        and spell_id
        not in {
            "spell.guiding-bolt",
            "spell.cure-wounds",
            "spell.healing-word",
            "spell.mass-healing-word",
            "spell.shield-of-faith",
        }
    )


def always_prepared(unit, spell_id):
    minimum, ids = ALWAYS_PREPARED.get(unit.wizard_school, (99, ()))
    return (
        (level(unit) >= minimum and spell_id in ids)
        or (
            spell_id == "spell.see-invisibility"
            and any(buff.definition_id == EYE_INVISIBLE for buff in unit.buff)
        )
        or (level(unit) >= 18 and spell_id in unit.mastered_spells)
        or (level(unit) >= 20 and spell_id in unit.signature_spells)
    )


def signature_pool(spell_id):
    return f"{SIGNATURE}:{spell_id}"


def free_casts(unit, spell_id, rank, *, bonus=False, long_cast=False):
    if long_cast:
        return set()
    free = set()
    if (
        rank in (1, 2)
        and not bonus
        and level(unit) >= 18
        and spell_id in unit.mastered_spells
    ):
        free.add(MASTERY)
    if rank == 3 and level(unit) >= 20 and spell_id in unit.signature_spells:
        pool = signature_pool(spell_id)
        if unit.resources.get(pool, 1):
            free.add(pool)
    return free


def restore_slot(ctx, frame, unit, rank):
    key = str(rank)
    unit.spell_slots[key] = unit.spell_slots.get(key, 0) + 1
    ctx.emit("restored", frame, owner=unit.id, resource=f"slot:{rank}", amount=1)


def validate_recovery(unit, frame, spell_id):
    rank = frame.recover_slot
    if rank is not None and (
        not school(unit, "diviner", 6)
        or spell_id not in DIVINATION
        or frame.payment
        or frame.slot < 2
        or rank >= frame.slot
        or unit.spell_slots.get(str(rank), 0)
        >= unit.spell_slot_maxima.get(str(rank), 0)
    ):
        raise ValueError("Expert Divination needs a spent lower-rank slot")


def recover_divination(ctx, frame, unit):
    if frame.recover_slot:
        restore_slot(ctx, frame, unit, frame.recover_slot)


def ward_maximum(unit):
    return max(0, 2 * level(unit) + intelligence(unit))


def fill_ward(ctx, frame, unit, rank, *, allow_create=False):
    if not school(unit, "abjurer"):
        return
    old = unit.arcane_ward_hp
    if old is None and not allow_create:
        return
    maximum = ward_maximum(unit)
    unit.arcane_ward_hp = maximum if old is None else min(maximum, old + 2 * rank)
    ctx.emit(
        "ward",
        frame,
        owner=unit.id,
        before=old,
        remaining=unit.arcane_ward_hp,
        maximum=maximum,
    )


def check_ward_restore(ctx, actor, frame):
    check_turn(ctx, actor)
    if (
        not school(actor, "abjurer")
        or actor.arcane_ward_hp is None
        or actor.arcane_ward_hp >= ward_maximum(actor)
        or not actor.bonus_actions
        or not any(actor.spell_slots.values())
    ):
        raise ValueError("Arcane Ward cannot be restored")
    if frame and (
        not frame.slot
        or not actor.spell_slots.get(str(frame.slot))
        or frame.targets
        or frame.point
    ):
        raise ValueError("Choose a spell slot to restore the ward")


def ward_restore(ctx, frame):
    unit = ctx.state.current
    # This feature spends a slot but does not cast a spell.
    ctx.spend(frame, unit, action="bonus_actions", slot=str(frame.slot))
    fill_ward(ctx, frame, unit, frame.slot)
    ctx.finish()


def absorb_ward(ctx, frame, owner, subject, amount):
    absorbed = min(owner.arcane_ward_hp, amount)
    owner.arcane_ward_hp -= absorbed
    ctx.emit(
        "ward_absorbed",
        frame,
        owner=owner.id,
        target=subject.id,
        amount=absorbed,
        remaining=owner.arcane_ward_hp,
    )
    return amount - absorbed


def ward_damage(ctx, frame, subject, amount):
    from .effects import disabled

    if not amount or not subject.hp or subject.in_antimagic:
        return amount
    if subject.arcane_ward_hp and school(subject, "abjurer"):
        amount = absorb_ward(ctx, frame, subject, subject, amount)
    if not amount or ctx.journal is None:
        return amount
    for key in ctx.state.order:
        owner = ctx.state.creatures[key]
        if (
            owner is subject
            or owner.in_antimagic
            or not school(owner, "abjurer", 6)
            or not owner.arcane_ward_hp
            or not owner.reactions
            or disabled(owner)
            or at_distance(
                ctx.state,
                owner.location,
                subject.location,
                owner.altitude,
                subject.altitude,
            )
            > 30
            or not sees_creature(ctx.state, owner, subject)
        ):
            continue
        if ask(ctx, frame, owner, PROJECT_WARD, subject, "damage"):
            ctx.spend(frame, owner, action="reactions")
            return absorb_ward(ctx, frame, owner, subject, amount)
    return amount


def portent_choices(ctx, owner, subject, purpose):
    from .effects import disabled

    if (
        not school(owner, "diviner")
        or not owner.portent
        or disabled(owner)
        or f"{PORTENT}:{owner.id}" in ctx.state.used_this_turn
        or (owner is not subject and not sees_creature(ctx.state, owner, subject))
    ):
        return ()
    return tuple(f"{index}:{die}" for index, die in enumerate(owner.portent))


def use_portent(ctx, frame, owner, choice):
    index, _ = choice.split(":")
    value = owner.portent.pop(int(index))
    ctx.state.used_this_turn.append(f"{PORTENT}:{owner.id}")
    ctx.emit("test_replaced", frame, owner=owner.id, rule_id=PORTENT, value=value)
    return value


def check_third_eye(ctx, actor, frame):
    check_turn(ctx, actor)
    if (
        not school(actor, "diviner", 10)
        or not actor.bonus_actions
        or not actor.resources.get(THIRD_EYE, 1)
    ):
        raise ValueError("The Third Eye is unavailable")
    if frame and (
        frame.option not in {"darkvision", "see_invisibility", "comprehension"}
        or frame.slot
        or frame.targets
        or frame.point
    ):
        raise ValueError("Choose a Third Eye benefit")


def third_eye(ctx, frame):
    from .effects import buff

    unit = ctx.state.current
    unit.resources.setdefault(THIRD_EYE, 1)
    ctx.spend(frame, unit, action="bonus_actions", resource=THIRD_EYE)
    key = {
        "darkvision": EYE_DARKVISION,
        "see_invisibility": EYE_INVISIBLE,
        "comprehension": THIRD_EYE + ".comprehension",
    }[frame.option]
    buff(ctx, frame, unit, key)
    ctx.finish()


def can_illusory_self(ctx, frame, unit):
    from .effects import disabled

    return (
        unit.id == frame.target_id
        and frame.hit
        and school(unit, "illusionist", 10)
        and not disabled(unit)
        and unit.reactions
        and unit.resources.get(ILLUSORY_SELF, 1)
    )


def illusory_self(ctx, frame, unit):
    unit.resources.setdefault(ILLUSORY_SELF, 1)
    ctx.spend(frame, unit, action="reactions", resource=ILLUSORY_SELF)
    frame.hit = frame.critical = False
    frame.stage = "resolve"
    ctx.emit(
        "attack_rejudged", frame, rule_id=ILLUSORY_SELF, hit=False, total=frame.total
    )


def check_illusory_refresh(ctx, actor, frame):
    check_turn(ctx, actor)
    if not school(actor, "illusionist", 10) or actor.resources.get(ILLUSORY_SELF, 1):
        raise ValueError("Illusory Self is not expended")
    ranks = [rank for rank in range(2, 10) if actor.spell_slots.get(str(rank))]
    if not ranks or (
        frame and (frame.slot not in ranks or frame.targets or frame.point)
    ):
        raise ValueError("Choose an available slot of level 2 or higher")


def illusory_refresh(ctx, frame):
    unit = ctx.state.current
    ctx.spend(frame, unit, slot=str(frame.slot))
    unit.resources[ILLUSORY_SELF] = 1
    ctx.emit("restored", frame, owner=unit.id, resource=ILLUSORY_SELF, amount=1)
    ctx.finish()


def validate_overchannel(unit, frame, spell_id):
    if frame.overchannel and (
        not school(unit, "evoker", 14)
        or not wizard_spell(unit, spell_id)
        or spell_id not in DAMAGING
        or frame.payment
        or not 1 <= frame.slot <= 5
    ):
        raise ValueError(
            "Overchannel needs a damaging Wizard spell with a level 1 to 5 slot"
        )


def evocation_bonus(ctx, frame):
    owner = ctx.state.creatures[frame.actor_id]
    if (
        frame.spell_id in EVOCATION
        and school(owner, "evoker", 10)
        and wizard_spell(owner, frame.spell_id)
    ):
        return max(0, intelligence(owner))
    return 0


def finish_overchannel(ctx, frame, unit):
    if not frame.overchannel:
        return
    uses = unit.resources.get(OVERCHANNEL, 0)
    unit.resources[OVERCHANNEL] = uses + 1
    if uses:
        damage = sum(
            ctx.roll(frame, 12, "overchannel_backlash")
            for _ in range(frame.slot * (uses + 1))
        )
        ctx.damage(frame, unit, damage, damage_type="necrotic", bypass_resistance=True)


def potent_cantrip(unit, spell_id):
    return school(unit, "evoker") and spell_id in {
        "spell.fire-bolt",
        "spell.acid-splash",
        "spell.thorn-whip",
        "spell.starry-wisp",
        "spell.shocking-grasp",
        "spell.ray-of-frost",
        "spell.produce-flame",
    }


WIZARD_ACTIONS = (
    Action(
        WARD_RESTORE,
        "feature:abjurer-3-arcane-ward",
        check_ward_restore,
        ward_restore,
        CastFrame,
    ),
    Action(
        THIRD_EYE,
        "feature:diviner-10-the-third-eye",
        check_third_eye,
        third_eye,
        CastFrame,
    ),
    Action(
        ILLUSORY_REFRESH,
        "feature:illusionist-10-illusory-self",
        check_illusory_refresh,
        illusory_refresh,
        CastFrame,
    ),
)
WIZARD_RULES = (
    Rule(
        ILLUSORY_SELF,
        "feature:illusionist-10-illusory-self",
        "optional",
        "attack.initial_hit",
        illusory_self,
        can_illusory_self,
        priority=200,
        innate=True,
    ),
)
WIZARD_TESTS = (
    TestReplacement(PORTENT, "feature:diviner-3-portent", portent_choices, use_portent),
)
WIZARD_DAMAGE = (
    DamageFilter(PROJECT_WARD, "feature:abjurer-6-projected-ward", ward_damage),
)
WIZARD_BUFFS = (
    Buff(EYE_DARKVISION, "feature:diviner-10-the-third-eye"),
    Buff(EYE_INVISIBLE, "feature:diviner-10-the-third-eye"),
    Buff(THIRD_EYE + ".comprehension", "feature:diviner-10-the-third-eye"),
    Buff(INVISIBLE, "spell:invisibility"),
    Buff(GREATER_INVISIBLE, "spell:greater-invisibility"),
    Buff(SEE_INVISIBLE, "spell:see-invisibility"),
    Buff(TRUE_SIGHT, "spell:true-seeing"),
    Buff(MAGE_ARMOR, "spell:mage-armor"),
)


PHANTASMAL = "wizard.illusionist.phantasmal"


def phantasmal_payment(unit, spell_id):
    from .spell_summons import SUMMONS

    if spell_id in SUMMONS and school(unit, "illusionist", 6):
        key = f"{PHANTASMAL}:{spell_id}"
        if unit.resources.get(key, 1):
            return key
    return None


def illusion_cast(frame):
    from .spell_summons import SUMMONS, is_phantasmal

    return frame.spell_id in ILLUSION or (
        frame.spell_id in SUMMONS and is_phantasmal(frame)
    )
