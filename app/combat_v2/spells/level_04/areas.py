"""Fourth-level evocations with terrain or delayed damage."""

from ...area_spells import Burst
from ...casting import spell_damage
from ...effects import buff, clear_matching
from ...metamagic import continuing_effect
from ...registry import Buff
from ...state import Effect, Zone

ICE_STORM = "spell.ice-storm"
HAIL = ICE_STORM + ".hail"
VITRIOLIC = "spell.vitriolic-sphere"
ACID = VITRIOLIC + ".acid"


def hail(ctx, frame, area):
    cells = [cell.location for cell in ctx.state.cells if area.reaches(ctx.state, cell.location)]
    effect = Effect(
        instance_id=frame.id, definition_id=HAIL, source_id=frame.actor_id,
        spell_id=ICE_STORM, spell_rank=frame.slot,
        expires_round=ctx.state.round + 1, expires_on_source_turn_end=True,
    )
    ctx.state.zones.append(Zone(effect=effect, cells=cells, center=area.origin))


def linger(ctx, frame, unit):
    buff(ctx, frame, unit, ACID)
    for effect in unit.buff:
        if effect.definition_id == ACID and effect.source_id == frame.actor_id:
            effect.started_round = ctx.state.round + int(
                ctx.state.order.index(unit.id) <= ctx.state.turn_index
            )


def end_turn(ctx, frame, unit):
    for effect in list(unit.buff):
        if effect.definition_id != ACID or ctx.state.round < effect.started_round:
            continue
        clear_matching(ctx, frame, unit, lambda row: row.instance_id == effect.instance_id)
        if unit.hp and not unit.banished:
            cast = continuing_effect(frame, effect)
            amount = spell_damage(ctx, cast, [4] * 5, "vitriolic_linger", empower=False)
            ctx.damage(cast, unit, amount, damage_type="acid", spell=True)


ACTIONS = (
    Burst(
        ICE_STORM, 4, "cylinder", 20, "dex", 2, 10, "bludgeoning",
        sculptable=True, cast_range=300, secondary_damage=("cold", 4, 6, 0),
        on_area=hail,
    ).action(),
    Burst(
        VITRIOLIC, 4, "sphere", 20, "dex", 10, 4, "acid",
        sculptable=True, cast_range=150, dice_per_slot=2, on_failed_save=linger,
    ).action(),
)
BUFFS = (Buff(ACID, "spell:vitriolic-sphere"),)
