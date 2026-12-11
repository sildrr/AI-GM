"""Construct and Elemental Spirit forms and combat traits."""

from functools import partial

from ...actions import legal_attack_target, movement_routes, nearby
from ...casting import Spell, point_target
from ...d20 import ask
from ...effects import buff, disabled, save
from ...geometry import at_distance, sees_creature
from ...metamagic import SpellTraits
from ...registry import Buff
from ...spell_summons import install_spirit
from ...state import ActionFrame, AttackFrame, Creature, MoveFrame, Weapon

CONSTRUCT = "spell.summon-construct"
ELEMENTAL = "spell.summon-elemental"
LETHARGY = CONSTRUCT + ".lethargy"
LASH = CONSTRUCT + ".lash"
FORMS = {CONSTRUCT: {"clay", "metal", "stone"}, ELEMENTAL: {"air", "earth", "fire", "water"}}
ELEMENTS = {
    "air": ("lightning", ["lightning", "thunder"]),
    "earth": ("bludgeoning", ["piercing", "slashing"]),
    "fire": ("fire", []),
    "water": ("cold", ["acid"]),
}


def placement(ctx, frame, *, spell):
    if frame.targets or frame.option not in FORMS[spell]:
        raise ValueError("请选择合法的灵魄形态及空格")
    point_target(ctx, frame, 90, free=True)


def summon(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    rank, form = frame.slot, frame.option
    construct = frame.spell_id == CONSTRUCT
    hp = 40 + 15 * (rank - 4) if construct else 50 + 10 * (rank - 4)
    kind, resistance = ("bludgeoning", ["poison"]) if construct else ELEMENTS[form]
    slam = Weapon(
        id="slam", attack_bonus=caster.spell_attack, damage_type=kind,
        damage_sides=8 if construct else 10, damage_bonus=4 + rank,
    )
    unit = Creature(
        id=f"{frame.id}:spirit", name="构装灵魄" if construct else "元素灵魄",
        side=caster.side, controller=caster.controller, location=frame.point,
        hp=hp, max_hp=hp, ac=(13 if construct else 11) + rank, darkvision=60,
        speed=30 if construct else 40, movement=30 if construct else 40,
        natural_flight=40 if form == "air" else 0, swim_speed=40 if form == "water" else 0,
        creature_type="construct" if construct else "elemental",
        ability_scores=(
            dict(str=18, dex=10, con=18, int=14, wis=11, cha=5) if construct else
            dict(str=18, dex=15, con=17, int=4, wis=10, cha=16)
        ),
        damage_resistances=resistance,
        damage_immunities=[] if construct else ["poison", *(["fire"] if form == "fire" else [])],
        condition_immunities=["exhaustion", "paralyzed", "poisoned"] + (
            ["charmed", "frightened"] if construct else ["petrified"]
        ),
        summoner=caster.id, summon_cast=frame.id, summon_spell=frame.spell_id,
        summon_rank=rank, summon_option=form, initiative=caster.initiative, spell_dc=caster.spell_dc,
        weapons={slam.id: slam},
    )
    install_spirit(ctx, frame, caster, unit)


def is_form(unit, form):
    return unit.summon_spell == CONSTRUCT and unit.summon_option == form


def heated(ctx, frame, spirit, target):
    strike = ActionFrame(id=f"{frame.id}:heated:{spirit.id}", actor_id=spirit.id)
    ctx.damage(strike, target, ctx.roll(strike, 10, "heated_body"), damage_type="fire")


def heated_hit(ctx, frame, spirit, attacker, weapon):
    if is_form(spirit, "metal") and attacker.hp and weapon.mode == "melee":
        heated(ctx, frame, spirit, attacker)


def start_turn(ctx, frame, unit):
    from ...monk import GRAPPLE

    for spirit in list(ctx.state.creatures.values()):
        if spirit is unit or not spirit.hp or spirit.banished or not unit.hp or unit.banished:
            continue
        if is_form(spirit, "metal") and (
            any(row.definition_id == GRAPPLE and row.source_id == unit.id for row in spirit.buff)
            or any(row.definition_id == GRAPPLE and row.source_id == spirit.id for row in unit.buff)
        ):
            heated(ctx, frame, spirit, unit)
        if (
            is_form(spirit, "stone") and unit.hp and nearby(ctx, spirit, unit, 10)
            and sees_creature(ctx.state, spirit, unit) and ctx.journal
            and ask(ctx, frame, spirit, LETHARGY, unit, "stone-lethargy")
        ):
            source = ActionFrame(id=f"{frame.id}:stone:{spirit.id}", actor_id=spirit.id)
            if not save(ctx, source, unit, "wis", spirit.spell_dc):
                buff(ctx, source, unit, LETHARGY)
                unit.buff[-1].expires_on_owner_turn_start = True


def lash(ctx, frame, spirit, source):
    from ...effects import speed
    from ...paladin import allowed_budget

    if (
        not is_form(spirit, "clay") or disabled(spirit) or not spirit.reactions
        or source is None or source is spirit or not source.hp or source.banished or not ctx.journal
    ):
        return
    try:
        allowed_budget(ctx, spirit, "reactions")
    except ValueError:
        return
    slam = spirit.weapons["slam"]
    if legal_attack_target(ctx.state, spirit, source, slam):
        if ask(ctx, frame, spirit, LASH, source, "slam"):
            ctx.spend(frame, spirit, action="reactions")
            ctx.state.reaction_attacks.append(AttackFrame(
                id=f"{frame.id}:lash:{spirit.id}", actor_id=spirit.id, target_id=source.id,
                weapon_id=slam.id, reaction=True, free_strike=True,
            ))
        return
    budget = speed(spirit) // 2
    state = ctx.state

    def closer(first, second):
        return at_distance(state, second, source.location, spirit.altitude, source.altitude) < at_distance(
            state, first, source.location, spirit.altitude, source.altitude
        )

    routes = {
        f"{x},{y}": path for (x, y), (_, path) in movement_routes(
            state, spirit, budget, can_step=closer
        ).items()
    }
    if routes and (choice := ask(ctx, frame, spirit, LASH, source, "move", target_ids=routes)):
        ctx.spend(frame, spirit, action="reactions")
        state.reaction_moves.append(MoveFrame(
            id=f"{frame.id}:lash:{spirit.id}", actor_id=spirit.id, path=routes[choice],
            free_movement=budget, ignored_opportunity=list(state.order),
        ))


ACTIONS = tuple(
    Spell(
        spell, 4, partial(placement, spell=spell), summon,
        concentration=True, traits=SpellTraits(duration=3600),
    ).action()
    for spell in FORMS
)
BUFFS = (Buff(LETHARGY, "spell:summon-construct"),)
