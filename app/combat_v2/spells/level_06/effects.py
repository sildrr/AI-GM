"""Level 6 spell effects."""

from __future__ import annotations

from ..level_05.control import save_damage
from ..level_02.effects import CONDITIONS
from ... import wizard
from ...casting import Spell, spell_damage, targets
from ...cleric import domain
from ...effects import buff, clear_matching, save
from ...metamagic import SpellTraits
from ...registry import Buff
from ..level_04.protection import LIFE_EFFECT, aura_source

HARM = "spell.harm"
MAX_HP_LOSS = HARM + ".max-hp-loss"


def heal(ctx, frame):
    owner = ctx.state.creatures[frame.actor_id]
    target = targets(ctx, frame, 60)[0]
    extra = 2 + frame.slot if domain(owner, "life", 3) and not frame.payment else 0
    before = target.hp
    ctx.heal(frame, target, 70 + 10 * (frame.slot - 6) + extra)
    if (
        before < target.hp
        and target is not owner
        and domain(owner, "life", 6)
        and extra
    ):
        ctx.heal(frame, owner, extra)
    from ...rogue_paths import spell_blocked

    if spell_blocked(ctx,frame,target):
        return
    clear_matching(
        ctx,
        frame,
        target,
        lambda e: e.definition_id=="spell.befuddlement.effect" or any(
            e.definition_id in CONDITIONS[k]
            for k in ("blinded", "deafened", "poisoned")
        ),
    )


def cast_true_sight(ctx, frame):
    buff(
        ctx,
        frame,
        targets(ctx, frame, 5, willing=True)[0],
        wizard.TRUE_SIGHT,
        seconds=3600,
    )


def harm_targets(ctx, frame):
    return targets(ctx, frame, 60)


def harm(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    target = harm_targets(ctx, frame)[0]
    protects_max_hp = aura_source(ctx.state, target, LIFE_EFFECT) is not None
    passed = save(ctx, frame, target, "con", caster.spell_dc, spell=True)
    damage = spell_damage(ctx, frame, [6] * 14, "harm_damage")
    dealt = ctx.damage(frame, target, save_damage(ctx, target, passed, damage), damage_type="necrotic", spell=True)
    reduction = min(target.max_hp - 1, dealt) if not passed else 0
    if reduction <= 0 or target.dead or protects_max_hp:
        return
    previous = next((
        row for row in target.buff if row.definition_id == MAX_HP_LOSS and row.source_id == caster.id
    ), None)
    if previous:
        previous.option = str(int(previous.option) + reduction)
    else:
        buff(ctx, frame, target, MAX_HP_LOSS, option=str(reduction))
    target.max_hp -= reduction
    target.hp = min(target.hp, target.max_hp)
    ctx.emit("max_hp_reduced", frame, target=target.id, amount=reduction)


ACTIONS = (
    Spell("spell.heal", 6, lambda c, f: targets(c, f, 60), heal, heals=True).action(),
    Spell(
        "spell.true-seeing",
        6,
        lambda c, f: targets(c, f, 5, willing=True),
        cast_true_sight,
    ).action(),
    Spell(HARM, 6, harm_targets, harm,
          traits=SpellTraits(save=True, damage=frozenset({"necrotic"}))).action(),
)
BUFFS = (Buff(MAX_HP_LOSS, "spell:harm"),)
