"""Composable spell variants. Cast data stores selections, the registry owns callbacks."""

from dataclasses import dataclass
from collections.abc import Callable
from .d20 import ask
from .effects import has
from .state import CastFrame

POINTS = "sorcerer.points"
INNATE = "sorcerer.innate_sorcery.effect"
ELEMENTS = frozenset({"acid", "cold", "fire", "lightning", "poison", "thunder"})

CAREFUL = "careful"
DISTANT = "distant"
EMPOWERED = "empowered"
EXTENDED = "extended"
HEIGHTENED = "heightened"
QUICKENED = "quickened"
SEEKING = "seeking"
SUBTLE = "subtle"
TRANSMUTED = "transmuted"
TWINNED = "twinned"


@dataclass(frozen=True)
class SpellTraits:
    range_kind: str = "point"
    save: bool = False
    damage: frozenset = frozenset()
    duration: int = 0
    attack: bool = False
    upcast_targets: bool = False
    visible_material: bool = False


# Shared metadata for existing handlers. New spells can declare traits on Spell directly.
ATTACKS = "thorn-whip guiding-bolt fire-bolt eldritch-blast chill-touch poison-spray spiritual-weapon true-strike scorching-ray"
SAVES = "command vicious-mockery hideous-laughter grease burning-hands color-spray shatter fireball lightning-bolt acid-splash sacred-flame toll-the-dead mind-sliver blight finger-of-death thunderclap inflict-wounds word-of-radiance faerie-fire spirit-guardians"
DAMAGE = {
    "fire": "fire-bolt burning-hands fireball scorching-ray",
    "cold": "",
    "lightning": "lightning-bolt",
    "poison": "poison-spray",
    "acid": "acid-splash",
    "thunder": "shatter thunderclap",
    "piercing": "thorn-whip",
    "force": "magic-missile eldritch-blast spiritual-weapon",
    "necrotic": "chill-touch inflict-wounds toll-the-dead blight finger-of-death spirit-guardians",
    "radiant": "sacred-flame guiding-bolt word-of-radiance spirit-guardians true-strike",
    "psychic": "mind-sliver power-word-kill vicious-mockery",
    "slashing": "cloud-of-daggers",
}
DURATION = {
    60: "mirror-image grease faerie-fire spiritual-weapon hideous-laughter bless cloud-of-daggers haste",
    600: "silence shield-of-faith fly darkness spirit-guardians",
    3600: "light daylight invisibility see-invisibility hex summon-beast summon-fey summon-aberration summon-dragon",
    28800: "mage-armor aid death-ward",
    3600 * 24: "find-familiar",
}
SELF = "mirror-image thunderclap word-of-radiance spirit-guardians false-life color-spray burning-hands lightning-bolt true-strike misty-step see-invisibility"
TOUCH = "chill-touch cure-wounds mage-armor inflict-wounds lesser-restoration invisibility greater-invisibility revivify death-ward true-seeing light"
UPCAST = "command hold-person hold-monster hideous-laughter bless fly invisibility"
COSTLY = "revivify summon-beast summon-fey summon-aberration summon-dragon true-seeing chromatic-orb"


def traits(spell):
    if spell.traits:
        return spell.traits
    key = spell.id.removeprefix("spell.")
    duration = next(
        (seconds for seconds, spells in DURATION.items() if key in spells.split()), 0
    )
    types = frozenset(kind for kind, spells in DAMAGE.items() if key in spells.split())
    return SpellTraits(
        range_kind=(
            "self"
            if key in SELF.split()
            else "touch" if key in TOUCH.split() else "point"
        ),
        save=key in SAVES.split(),
        damage=types,
        duration=duration,
        attack=key in ATTACKS.split(),
        upcast_targets=key in UPCAST.split(),
        visible_material=key in COSTLY.split(),
    )


@dataclass(frozen=True)
class Variant:
    cost: int
    check: Callable | None = None
    range: Callable | None = None
    duration: Callable | None = None
    budget: Callable | None = None
    damage_type: Callable | None = None
    save: Callable | None = None
    effective_rank: Callable | None = None
    damage_dice: Callable | None = None
    missed_attack: Callable | None = None
    silent: bool = False

    @property
    def delayed(self):
        return self.damage_dice is not None or self.missed_attack is not None


def eligible(condition, message):
    if not condition:
        raise ValueError(message)


def careful_check(ctx, unit, choice, spell, frame):
    eligible(
        traits(spell).save and 1 <= len(choice.targets) <= max(1, charisma(unit)),
        "谨慎法术需要有豁免的法术和符合数量的保护目标",
    )
    eligible(set(choice.targets) <= ctx.state.creatures.keys(), "谨慎法术目标不存在")


def validate_save_targets(frame, target_ids):
    eligible_ids = set(target_ids)
    for choice in frame.metamagic:
        if choice.id in {CAREFUL, HEIGHTENED}:
            eligible(set(choice.targets) <= eligible_ids, "超魔法目标须受该法术影响")


def distant_check(ctx, unit, choice, spell, frame):
    eligible(traits(spell).range_kind in {"touch", "point"}, "远程法术不改变自身范围")


def extended_check(ctx, unit, choice, spell, frame):
    eligible(
        traits(spell).duration >= 60 and not spell.long_cast,
        "延效法术需要至少一分钟持续时间",
    )


def heightened_check(ctx, unit, choice, spell, frame):
    eligible(
        traits(spell).save
        and len(choice.targets) == 1
        and choice.targets[0] in ctx.state.creatures,
        "升阶法术需要一道有豁免的法术和一个目标",
    )


def quickened_check(ctx, unit, choice, spell, frame):
    eligible(
        not (spell.bonus or spell.long_cast or frame.quickened)
        and f"leveled-cast:{unit.id}" not in ctx.state.used_this_turn,
        "瞬发法术要求动作施法且本回合尚未施放有环法术",
    )


def transmuted_check(ctx, unit, choice, spell, frame):
    eligible(
        choice.from_type in traits(spell).damage & ELEMENTS
        and choice.to_type in ELEMENTS
        and choice.from_type != choice.to_type,
        "请选择该法术实际具有的可转化伤害类型",
    )


def twinned_check(ctx, unit, choice, spell, frame):
    eligible(
        traits(spell).upcast_targets and 0 < frame.slot < 9,
        "该法术的升环不会增加一个目标",
    )


def distant_range(choice, distance, kind):
    return (
        30
        if kind == "touch"
        else distance * 2 if distance >= 5 and kind != "self" else distance
    )


def transmute(choice, kind):
    return choice.to_type if kind == choice.from_type else kind


def careful_save(choice, unit):
    return "protected" if unit.id in choice.targets else None


def heightened_save(choice, unit):
    return "disadvantage" if unit.id in choice.targets else None


VARIANTS = {
    CAREFUL: Variant(1, careful_check, save=careful_save),
    DISTANT: Variant(1, distant_check, range=distant_range),
    EMPOWERED: Variant(
        1,
        lambda c, u, o, s, f: eligible(bool(traits(s).damage), "强效法术要求有伤害骰"),
        damage_dice=lambda *args: empowered_damage(*args),
    ),
    EXTENDED: Variant(
        1, extended_check, duration=lambda o, n: min(n * 2, 86400) if 60 <= n else n
    ),
    HEIGHTENED: Variant(2, heightened_check, save=heightened_save),
    QUICKENED: Variant(2, quickened_check, budget=lambda _: "bonus_actions"),
    SEEKING: Variant(
        1,
        lambda c, u, o, s, f: eligible(traits(s).attack, "追踪法术要求法术攻击"),
        missed_attack=lambda *args: reroll_miss(*args),
    ),
    SUBTLE: Variant(1, silent=True),
    TRANSMUTED: Variant(1, transmuted_check, damage_type=transmute),
    TWINNED: Variant(1, twinned_check, effective_rank=lambda o, n: n + 1),
}


def level(unit):
    return unit.classes.get("sorcerer", 0)


def charisma(unit):
    return (unit.ability_scores.get("cha", 10) - 10) // 2


def sorcerer_spell(unit, spell):
    return bool(level(unit) and spell in (unit.sorcerer_spells or unit.feature))


def active_cast(ctx, frame):
    if isinstance(frame, CastFrame) and frame.spell_id:
        return frame
    spell_id = getattr(frame, "spell_id", None)
    source = ctx.state.pending
    while source:
        cast = source.frame
        if (
            isinstance(cast, CastFrame)
            and cast.actor_id == frame.actor_id
            and spell_id == cast.spell_id
        ):
            return cast
        source = source.parent
    return None


def selected(frame, key):
    return next((o for o in frame.metamagic if o.id == key), None) if frame else None


def callbacks(frame, phase):
    return (
        [
            (option, callback)
            for option in frame.metamagic
            if option.id in VARIANTS
            and (callback := getattr(VARIANTS[option.id], phase))
        ]
        if frame
        else []
    )


def validate(ctx, unit, frame, spell):
    rules = traits(spell)
    frame.spell_range_kind = rules.range_kind
    frame.spell_sniper = "feat:spell-sniper" in unit.feature and rules.attack and rules.range_kind == "point"
    if not frame.metamagic:
        eligible(not frame.free_metamagic, "请选择要免付术法点的超魔法")
        return
    keys = {option.id for option in frame.metamagic}
    eligible(
        level(unit) >= 2
        and len(keys) == len(frame.metamagic)
        and keys <= set(unit.metamagic)
        and keys <= VARIANTS.keys(),
        "超魔法重复、未学习或等级不足",
    )
    immediate = sum(not VARIANTS[key].delayed for key in keys)
    eligible(
        immediate <= (2 if level(unit) >= 7 and has(unit, INNATE) else 1),
        "这次施法可使用的超魔法数量不足",
    )
    if frame.free_metamagic:
        eligible(
            level(unit) >= 20
            and has(unit, INNATE)
            and ctx.state.current is unit
            and f"apotheosis:{unit.id}" not in ctx.state.used_this_turn
            and frame.free_metamagic in keys,
            "奥术登神免费超魔法不可用",
        )
    for option in frame.metamagic:
        eligible(len(option.targets) == len(set(option.targets)), "超魔法目标重复")
        if option.id not in {CAREFUL, HEIGHTENED}:
            eligible(not option.targets, "此超魔法不接受目标")
        if option.id != TRANSMUTED:
            eligible(
                not option.from_type and not option.to_type, "此超魔法不接受伤害类型"
            )
        rule = VARIANTS[option.id]
        if rule.check:
            rule.check(ctx, unit, option, spell, frame)
    total = immediate_cost(frame)
    if frame.payment == "sorcerer.aberrant.psionic_sorcery":
        total += frame.slot
    eligible(total <= unit.resources.get(POINTS, 0), "术法点不足")
    from .sorcerer import DRAGON, subclass

    material_required = rules.visible_material and not (
        spell.id == DRAGON and subclass(unit, "draconic", 18)
    )
    frame.silent_metamagic = not material_required and any(
        VARIANTS[key].silent for key in keys
    )
    for choice, callback in callbacks(frame, "effective_rank"):
        frame.paid_slot = frame.slot
        frame.slot = callback(choice, frame.slot)


def immediate_cost(frame):
    return sum(
        VARIANTS[o.id].cost
        for o in frame.metamagic
        if o.id != frame.free_metamagic and not VARIANTS[o.id].delayed
    )


def pay(ctx, frame, unit, key):
    if frame.free_metamagic == key:
        mark = f"apotheosis:{unit.id}"
        eligible(mark not in ctx.state.used_this_turn, "本回合奥术登神免费次数已用")
        ctx.state.used_this_turn.append(mark)
    else:
        ctx.spend(frame, unit, resource=POINTS, resource_amount=VARIANTS[key].cost)
    ctx.emit("metamagic", frame, owner=unit.id, option=key)


def begin(ctx, frame, unit):
    for option in frame.metamagic:
        if not VARIANTS[option.id].delayed:
            pay(ctx, frame, unit, option.id)


def range_for(frame, distance):
    increased = getattr(frame, "spell_sniper", False) and distance >= 10
    for option, callback in callbacks(frame, "range"):
        distance = callback(option, distance, frame.spell_range_kind)
    return distance + 60 if increased else distance


def duration_for(frame, seconds):
    for option, callback in callbacks(frame, "duration"):
        seconds = callback(option, seconds)
    return seconds


def budget_for(frame):
    return next(
        (callback(option) for option, callback in callbacks(frame, "budget")), None
    )


def save_mode(ctx, frame, target):
    cast = active_cast(ctx, frame)
    result = {callback(option, target) for option, callback in callbacks(cast, "save")}
    if cast and cast.surge_save_disadvantage:
        result.add("disadvantage")
    return result


def damage_type(ctx, frame, kind):
    cast = active_cast(ctx, frame)
    for option, callback in callbacks(cast, "damage_type"):
        kind = callback(option, kind)
    return kind


def may_pay_delayed(ctx, unit, cast, key):
    if key in cast.metamagic_used or not selected(cast, key) or not ctx.journal:
        return False
    if cast.free_metamagic == key:
        return f"apotheosis:{unit.id}" not in ctx.state.used_this_turn
    return unit.resources.get(POINTS, 0) >= VARIANTS[key].cost


def damage_roll(ctx, frame, dice, purpose, *, maximized=False, damage_kind=None):
    return sum(rolled_damage(ctx, frame, dice, purpose, maximized=maximized, damage_kind=damage_kind))


def rolled_damage(ctx, frame, dice, purpose, *, maximized=False, damage_kind=None):
    caster = ctx.state.creatures.get(frame.actor_id)
    cast = active_cast(ctx, frame)
    maximized |= bool(cast and cast.surge_max_damage)
    amounts = [ctx.roll(frame, sides, purpose, maximized=maximized) for sides in dice]
    if amounts and caster and not maximized:
        for option, callback in callbacks(cast, "damage_dice"):
            if may_pay_delayed(ctx, caster, cast, option.id):
                callback(ctx, frame, caster, cast, option.id, dice, amounts)
    if caster and caster.elemental_adept and getattr(frame, "spell_id", None):
        from .casting import Spell

        entry = ctx.registry.actions.get(frame.spell_id)
        spell = getattr(entry.handler, "__self__", None) if entry else None
        kinds = traits(spell).damage if isinstance(spell, Spell) else frozenset()
        kind = damage_kind or (next(iter(kinds)) if len(kinds) == 1 else None)
        if kind and damage_type(ctx, frame, kind) in caster.elemental_adept:
            amounts = [max(2, value) for value in amounts]
    if damage_kind == "piercing" and caster and not maximized:
        from .feats import piercer_dice
        from .state import AttackFrame

        if isinstance(frame, AttackFrame) and frame.hit and frame.spell_id:
            target = ctx.state.creatures[frame.target_id]
            amounts = piercer_dice(ctx, frame, caster, target, dice, amounts)
    return amounts


def empowered_damage(ctx, frame, caster, cast, key, dice, amounts):
    remaining = list(range(len(dice)))
    paid = False
    for _ in range(min(max(1, charisma(caster)), len(dice))):
        index = ask(
            ctx,
            frame,
            caster,
            "metamagic." + key,
            caster,
            "damage-die",
            target_ids=[str(i) for i in remaining],
            option=",".join(map(str, amounts)),
        )
        if not index:
            break
        if not paid:
            pay(ctx, cast, caster, key)
            cast.metamagic_used.append(key)
            paid = True
        i = int(index)
        amounts[i] = ctx.roll(frame, dice[i], "empowered_damage")
        remaining.remove(i)


def modify_miss(ctx, frame, actor, target):
    cast = active_cast(ctx, frame)
    for option, callback in callbacks(cast, "missed_attack"):
        if may_pay_delayed(ctx, actor, cast, option.id):
            callback(ctx, frame, actor, cast, option.id, target)


def reroll_miss(ctx, frame, actor, cast, key, target):
    if ask(
        ctx,
        frame,
        actor,
        "metamagic." + key,
        target,
        "reroll-miss",
        option=str(frame.total),
    ):
        pay(ctx, cast, actor, key)
        cast.metamagic_used.append(key)
        reroll = ctx.roll(frame, 20, "seeking")
        frame.total += reroll - frame.natural
        frame.natural = reroll
        ctx.adjudicate(frame)


def finish(ctx, frame):
    if not (frame.metamagic or frame.surge_save_disadvantage):
        return
    rows = (
        [effect for unit in ctx.state.creatures.values() for effect in unit.buff]
        + [zone.effect for zone in ctx.state.zones]
        + [effect for obj in ctx.state.objects.values() for effect in obj.light]
    )
    for effect in rows:
        if effect.spell_id != frame.spell_id or not (
            effect.concentration_id == frame.id
            or effect.instance_id.startswith(frame.id)
        ):
            continue
        effect.surge_save_disadvantage = frame.surge_save_disadvantage
        effect.metamagic = [
            option for option in frame.metamagic if not VARIANTS[option.id].delayed
        ]
        if effect.expires_round is not None and not effect.expires_on_source_turn_end:
            seconds = (effect.expires_round - ctx.state.round) * 6
            if seconds >= 60:
                adjusted = duration_for(frame, seconds)
                effect.expires_round = (
                    None if adjusted >= 600 else ctx.state.round + (adjusted + 5) // 6
                )
    if selected(frame, EXTENDED):
        for unit in ctx.state.creatures.values():
            if unit.summon_cast == frame.id and unit.summon_expires_round:
                seconds = (unit.summon_expires_round - ctx.state.round) * 6
                unit.summon_expires_round = (
                    ctx.state.round + duration_for(frame, seconds) // 6
                )


def continuing_effect(frame, effect):
    if not effect.spell_id:
        return frame
    return CastFrame(
        id=frame.id,
        actor_id=effect.source_id,
        spell_id=effect.spell_id,
        slot=effect.spell_rank or 0,
        metamagic=effect.metamagic,
        surge_save_disadvantage=effect.surge_save_disadvantage,
        spell_source_point=effect.spell_source_point,
        spell_source_altitude=effect.spell_source_altitude,
        option=effect.option,
    )
