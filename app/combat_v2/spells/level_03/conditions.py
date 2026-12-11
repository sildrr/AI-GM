"""Third-level curses and turn restrictions."""

from ...actions import actor_for
from ...area_spells import area_creatures, make_area
from ...casting import Spell, targets
from ...effects import has
from ...effects import buff, clear_matching, save
from ...geometry import separated
from ...metamagic import SpellTraits, continuing_effect
from ...registry import Buff
from ...rogue_paths import theft

CURSE = "spell.bestow-curse"
CURSED = CURSE + ".effect"
SLOW = "spell.slow"
SLOWED = SLOW + ".effect"
ABILITIES = frozenset({"str", "dex", "con", "int", "wis", "cha"})


def curse_target(ctx, frame):
    if frame.option not in ABILITIES | {"attacks", "dodge", "damage"}:
        raise ValueError("请选择一种降咒效果")
    target = targets(ctx, frame, 5, requires_sight=False)[0]
    if separated(ctx.state, actor_for(ctx, frame).location, target.location):
        raise ValueError("诅咒目标被地形阻挡")
    return target


def curse(ctx, frame):
    actor = actor_for(ctx, frame)
    unit = curse_target(ctx, frame)
    if not save(ctx, frame, unit, "wis", actor.spell_dc, spell=True):
        seconds = (
            60 if frame.slot == 3 else 600 if frame.slot == 4 else
            28800 if frame.slot <= 6 else 86400 if frame.slot <= 8 else None
        )
        buff(ctx, frame, unit, CURSED, option=frame.option, dc=actor.spell_dc,
             seconds=seconds, concentration=frame.slot < 5)


def cursed_ability(unit, ability):
    return any(e.definition_id == CURSED and e.option == ability for e in unit.buff)


def cursed_attack(unit, target):
    return any(e.definition_id == CURSED and e.option == "attacks" and e.source_id == target.id
               for e in unit.buff)


def cursed_damage(ctx, frame, source, target, parts):
    if (not source or source is target or not sum(parts.values())
        or not any(e.definition_id == CURSED and e.option == "damage"
                   and e.source_id == source.id for e in target.buff)):
        return
    extra = ctx.roll(frame, 8, "bestow_curse")
    if getattr(frame, "critical", False):
        extra += ctx.roll(frame, 8, "bestow_curse")
    parts["necrotic"] = parts.get("necrotic", 0) + extra


def slow_area(ctx, frame):
    return make_area(ctx, frame.model_copy(update={"targets": []}), "cube", 40, 120)


def slow_targets(ctx, frame):
    allowed = {unit.id for unit in area_creatures(ctx.state, slow_area(ctx, frame))}
    chosen = frame.targets
    if not 1 <= len(chosen) <= 6 or len(set(chosen)) != len(chosen) or not set(chosen) <= allowed:
        raise ValueError("请选择立方区域内最多六个不同目标")
    return [ctx.state.creatures[key] for key in chosen]


def slow(ctx, frame):
    actor = actor_for(ctx, frame)
    chosen = slow_targets(ctx, frame)
    theft(ctx, frame, chosen)
    for unit in chosen:
        if unit.id not in frame.rogue_spell_protected and not save(ctx, frame, unit, "wis", actor.spell_dc, spell=True):
            buff(ctx, frame, unit, SLOWED, seconds=60, concentration=True, dc=actor.spell_dc)
            unit.reactions = 0


def slow_budget(ctx, unit, action, *, spend):
    if not has(unit, SLOWED):
        return
    if action == "reactions":
        raise ValueError("缓慢术禁止使用反应")
    if action not in {"actions", "bonus_actions"} or ctx.state.current is not unit:
        return
    key = f"slow-budget:{unit.id}:{action}"
    if any(item.startswith(f"slow-budget:{unit.id}:") and item != key for item in ctx.state.used_this_turn):
        raise ValueError("缓慢术下只能在动作和附赠动作中选择一种")
    if spend and key not in ctx.state.used_this_turn:
        ctx.state.used_this_turn.append(key)


def slow_attack_limited(unit, used):
    return has(unit, SLOWED) and f"slow-attack:{unit.id}" in used


def record_slow_attack(ctx, unit):
    if has(unit, SLOWED):
        ctx.state.used_this_turn.append(f"slow-attack:{unit.id}")


def slow_spell_fails(ctx, frame, unit, spell_id):
    if not has(unit, SLOWED) or frame.silent_metamagic or frame.metamagic == "subtle":
        return False
    from app.character_loadout import spells

    row = spells().get(spell_id.removeprefix("spell."), {})
    components = row.get("components", "")
    if not any(part.strip().startswith("S") for part in components.split(",")):
        return False
    return ctx.roll(frame, 4, "slow_spell_failure") == 1


def start_turn(ctx, frame, unit):
    if has(unit, SLOWED):
        unit.reactions = 0
    from ...actions import EVASION
    from ...effects import disabled
    from ...paladin import allowed_budget

    if disabled(unit) or not unit.actions:
        return
    try:
        allowed_budget(ctx, unit, "actions")
    except ValueError:
        return
    for effect in unit.buff:
        if effect.definition_id == CURSED and effect.option == "dodge" and not save(
            ctx, continuing_effect(frame, effect), unit, "wis", effect.dc, spell=True
        ):
            ctx.spend(frame, unit, action="actions")
            buff(ctx, frame, unit, EVASION)
            unit.buff[-1].expires_on_owner_turn_start = True
            ctx.emit("curse_dodge", frame, actor=unit.id)
            break


def end_turn(ctx, frame, unit):
    if not unit.hp or unit.banished:
        return
    for effect in list(unit.buff):
        if effect.definition_id == SLOWED and save(
            ctx, continuing_effect(frame, effect), unit, "wis", effect.dc, spell=True
        ):
            clear_matching(ctx, frame, unit, lambda e: e.instance_id == effect.instance_id)


ACTIONS = (
    Spell(CURSE, 3, curse_target, curse, concentration=True, traits=SpellTraits(range_kind="touch", save=True, duration=60)).action(),
    Spell(SLOW, 3, slow_targets, slow, concentration=True, traits=SpellTraits(save=True, duration=60), preview_area=slow_area).action(),
)
BUFFS = (Buff(CURSED, "spell:bestow-curse"), Buff(SLOWED, "spell:slow", lambda _: -2))
