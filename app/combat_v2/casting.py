"""Shared spell validation, costs, and effect dispatch."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from contextlib import contextmanager
from typing import TYPE_CHECKING

from . import wizard
from .actions import check_turn, reveal
from .druid_traits import (
    NATURAL_RECOVERY,
    STAR_MAP,
    can_cast,
    circle,
    circle_spells,
    constellation,
    wisdom,
)
from .effects import drop_concentration, has, has_concentration_effect
from .geometry import separated, at_distance, cell_at, open_cell, sees_creature, visible
from .registry import Action
from .state import CastFrame

if TYPE_CHECKING:
    from .metamagic import SpellTraits


def is_visible(ctx, caster, target, feet):
    return at_distance(
        ctx.state, caster.location, target.location, caster.altitude, target.altitude
    ) <= feet and sees_creature(ctx.state, caster, target)


def targets(
    ctx,
    frame,
    feet,
    *,
    minimum=1,
    maximum=1,
    willing=False,
    repeated=False,
    requires_sight=True,
):
    from .warlock import spell_origin, spell_range

    unit = ctx.state.creatures[frame.actor_id]
    caster = spell_origin(ctx, frame, unit) if frame.spell_id else unit
    from .metamagic import range_for, validate_save_targets

    validate_save_targets(frame, frame.targets)
    feet = range_for(frame, spell_range(unit, frame.spell_id, feet))
    units = ctx.state.creatures
    if not minimum <= len(frame.targets) <= maximum or (
        not repeated and len(set(frame.targets)) != len(frame.targets)
    ):
        raise ValueError("Invalid target count")
    result = []
    for key in frame.targets:
        target = units.get(key)
        if (
            target is None
            or target.banished
            or ((target.familiar or target.summon_cast) and not target.hp)
            or (willing and not ctx.state.allied(target, caster))
            or at_distance(
                ctx.state,
                caster.location,
                target.location,
                caster.altitude,
                target.altitude,
            )
            > feet
            and frame.ranger_shared_target != target.id
            or (
                requires_sight
                and frame.ranger_shared_target != target.id
                and not sees_creature(
                    ctx.state, unit if frame.through_duplicate else caster, target
                )
            )
        ):
            raise ValueError("Target unavailable or out of range")
        result.append(target)
    return result


def allocated_targets(ctx, frame, *, maximum, total, exact=False):
    chosen = targets(ctx, frame, 60, maximum=maximum)
    amounts = frame.allocations
    allocated = sum(amounts.values())
    if (
        amounts.keys() != set(frame.targets)
        or any(amount <= 0 for amount in amounts.values())
        or allocated > total
        or exact and allocated != total
        or any(unit.dead for unit in chosen)
    ):
        raise ValueError("分配必须逐个对应存活目标，并符合总量限制")
    return chosen


def heal_with_dice(ctx, frame, units, count, sides):
    from .cleric import heal_spell_targets

    heal_spell_targets(
        ctx, frame, ctx.state.creatures[frame.actor_id], units, count, sides
    )


def check_self(ctx, frame):
    if frame.targets not in ([], [frame.actor_id]) or frame.point is not None:
        raise ValueError("This spell can only target its caster")


def summon_point(ctx, frame):
    from .metamagic import range_for

    caster = ctx.state.creatures[frame.actor_id]
    if (
        frame.point is None
        or frame.targets
        or not open_cell(ctx.state, frame.point)
        or at_distance(ctx.state, caster.location, frame.point, caster.altitude)
        > range_for(frame, 10)
    ):
        raise ValueError("Select an unoccupied cell in reach")


def apply_chalice(ctx, frame, caster):
    if (
        constellation(caster) != "chalice"
        or frame.payment
        or not frame.secondary_target_id
    ):
        return
    unit = ctx.state.creatures[frame.secondary_target_id]
    count = 2 if circle(caster, "stars", 10) else 1
    amount = sum(ctx.roll(frame, 8, "chalice") for _ in range(count)) + wisdom(caster)
    ctx.heal(frame, unit, max(0, amount))


def spell_slots_allowed(ctx, unit):
    return f"spellslot:{unit.id}" not in ctx.state.used_this_turn


def spend_spell_slot(ctx, frame, unit, rank, spell_id, *, budget=None):
    from .feats import has_feat

    retained = (
        str(rank) in {"1", "2", "3", "4"}
        and has_feat(unit, "boon-of-spell-recall")
        and ctx.roll(frame, 4, "spell-recall") == int(rank)
    )
    ctx.spend(frame, unit, action=budget, slot=None if retained else str(rank))
    if not retained:
        ctx.state.used_this_turn.append(f"spellslot:{unit.id}")
    if spell_id in wizard.ABJURATION:
        wizard.fill_ward(ctx, frame, unit, rank, allow_create=True)


def spell_damage(ctx, frame, dice, purpose, *, empower=True, damage_kind=None):
    from .metamagic import damage_roll

    amount = damage_roll(ctx, frame, dice, purpose, maximized=frame.overchannel, damage_kind=damage_kind)
    if empower:
        amount += wizard.evocation_bonus(ctx, frame)
    return amount


@contextmanager
def feat_cast_stats(unit, spell_id):
    ability = unit.feat_spell_abilities.get(spell_id)
    if not ability:
        yield
        return
    from .weapon_mastery import proficiency_bonus

    old = unit.spell_ability, unit.spell_modifier, unit.spell_attack, unit.spell_dc
    try:
        bonus = (unit.ability_scores.get(ability, 10) - 10) // 2
        unit.spell_ability = ability
        unit.spell_modifier = bonus
        unit.spell_attack = bonus + proficiency_bonus(unit)
        unit.spell_dc = 8 + unit.spell_attack
        yield
    finally:
        unit.spell_ability, unit.spell_modifier, unit.spell_attack, unit.spell_dc = old


def check_somatic(unit, frame, spell_id):
    from app.character_loadout import spells
    from .equipment import held_weapons

    if unit.hand_weapons is None or frame.silent_metamagic or "feat:war-caster" in unit.feature:
        return
    held = held_weapons(unit)
    hands = sum(unit.weapons[key].hands for key in held) + int(unit.shield_worn)
    if hands < 2 or len(held) == 1 and not unit.shield_worn:
        return
    row = spells().get(spell_id.removeprefix("spell."), {})
    components = {part.strip()[:1] for part in row.get("components", "").split(",")}
    if "S" in components and "M" not in components:
        raise ValueError("需要空手完成法术姿势成分")


@dataclass(frozen=True)
class Spell:
    id: str
    rank: int
    validate: Callable
    effect: Callable
    bonus: bool = False
    concentration: bool = False
    long_cast: bool = False
    sculptable: bool = False
    heals: bool = False
    verbal: bool = True
    traits: "SpellTraits | None" = None
    preview_area: Callable | None = None
    area_points_limit: int = 0
    area_origin_self: bool = False

    def check(self, ctx, actor, frame, *, from_scroll=False, describe=False):
        from .spells.level_08.protection import prevents_magic
        from .equipment import SCROLL_PAYMENT

        if not (frame and frame.war_caster):
            check_turn(ctx, actor)
        prevents_magic(ctx, actor)
        from .warlock import (
            CHAIN_FREE,
            free_casts as invocation_casts,
            validate_free_target,
        )
        from .warlock_patrons import patron
        from .spells.level_01.familiar import check_chain_cast

        from .metamagic import validate as validate_variants
        from .sorcerer import DRAGON, DRAGON_FREE, PSIONIC, psionic_eligible, subclass

        prepared = circle_spells(actor)
        sorcery_casts = set()
        if psionic_eligible(actor, self.id, self.rank):
            sorcery_casts.add(PSIONIC)
        if (
            self.id == DRAGON
            and subclass(actor, "draconic", 18)
            and actor.resources.get(DRAGON_FREE)
        ):
            sorcery_casts.add(DRAGON_FREE)
        from .cleric import cleric_payments
        from .spells.level_01.command import COMMAND
        from .bard_colleges import CANTRIP, MAJESTY, cantrip_budget, eligible_majesty

        bard_casts = (
            {MAJESTY} if self.id == COMMAND and eligible_majesty(actor) else set()
        )
        valor_cantrip = cantrip_budget(actor, self)
        if valor_cantrip:
            bard_casts.add(CANTRIP)
        from .fighter import magic_actions, war_magic_cost
        from .fighter_psi import payments as psi_payments

        war_magic = (
            war_magic_cost(actor, self) if not frame or frame.replace_attack else 0
        )
        psionic_casts = psi_payments(actor, self.id)
        def has_cast_budget(cast):
            budget = self.budget(actor, cast)
            return magic_actions(actor) if budget == "actions" else getattr(actor, budget)

        regular_budget = has_cast_budget(frame)
        if frame and frame.replace_attack:
            usable_budget = war_magic
        elif frame and frame.payment == CANTRIP:
            usable_budget = valor_cantrip
        else:
            usable_budget = (
                regular_budget
                or frame is None
                and (
                    valor_cantrip
                    or war_magic
                    or MAJESTY in bard_casts
                    and actor.bonus_actions
                )
            )
        from .ranger import payments as ranger_payments

        ranger_casts = ranger_payments(actor, self.id)
        warlock_casts = invocation_casts(ctx, actor, self.id, self.rank)
        divine_casts = cleric_payments(
            actor, self.id, self.rank, long_cast=self.long_cast
        )
        if (
            self.id not in actor.feature
            and self.id not in actor.rogue_stolen_spells
            and self.id not in actor.druid_spells
            and self.id not in prepared
            and not wizard.always_prepared(actor, self.id)
            and not warlock_casts
            and not divine_casts
            and not sorcery_casts
            and not ranger_casts
            and not psionic_casts
            and MAJESTY not in bard_casts
            and not from_scroll
            or not can_cast(actor, self.id)
            or not usable_budget
        ):
            raise ValueError("Spell unavailable")
        ranks = [
            k
            for k in range(max(self.rank, 1), 10)
            if actor.spell_slots.get(str(k), 0)
            and f"spellslot:{actor.id}" not in ctx.state.used_this_turn
        ]
        free_casts = wizard.free_casts(
            actor, self.id, self.rank, bonus=self.bonus, long_cast=self.long_cast
        )
        free_casts.update(
            payment for payment in actor.feat_spell_payments.get(self.id, ())
            if actor.resources.get(payment, 0)
        )
        if self.rank and actor.resources.get("feat.ritual-caster.quick", 0):
            from app.character_loadout import ritual_spell, spells

            row = spells().get(self.id.removeprefix("spell."))
            if row and ritual_spell(row):
                free_casts.add("feat.ritual-caster.quick")
        free_casts.update(
            warlock_casts
            | divine_casts
            | sorcery_casts
            | bard_casts
            | ranger_casts
            | psionic_casts
        )
        if from_scroll:
            free_casts.add(SCROLL_PAYMENT)
        if self.id == "spell.see-invisibility" and has(actor, wizard.EYE_INVISIBLE):
            free_casts.add(wizard.THIRD_EYE)
        from .wizard import phantasmal_payment

        if pool := phantasmal_payment(actor, self.id):
            free_casts.add(pool)
        if self.rank and not self.long_cast and self.id in prepared:
            if circle(actor, "land", 6) and actor.resources.get(NATURAL_RECOVERY, 1):
                free_casts.add(NATURAL_RECOVERY)
            if (
                self.id == "spell.guiding-bolt"
                and circle(actor, "stars")
                and actor.resources.get(STAR_MAP)
            ):
                free_casts.add(STAR_MAP)
        if self.rank and not ranks and not free_casts:
            raise ValueError("No eligible spell slot this turn")
        normal_slots = ranks if self.rank else [0]
        needs_divine_payment = (
            divine_casts and self.id not in actor.feature and not warlock_casts
        )
        quickened_limit = self.rank and f"quickened-spell:{actor.id}" in ctx.state.used_this_turn
        continuing_ritual = self.long_cast and actor.ritual and not actor.ritual.purpose
        if describe:
            if quickened_limit:
                return []
            if continuing_ritual:
                normal_slots = [rank for rank in normal_slots if rank == actor.ritual.slot]
                if actor.ritual.slot != self.rank:
                    free_casts.clear()
            cast = CastFrame(id="description", actor_id=actor.id)
            options = []
            if not needs_divine_payment:
                if has_cast_budget(cast):
                    options.extend(dict(slot=rank) for rank in normal_slots)
                if war_magic:
                    options.extend(dict(slot=rank, replace_attack=True) for rank in normal_slots)
            for payment in sorted(free_casts):
                cast.payment = payment
                if payment == CANTRIP or has_cast_budget(cast):
                    options.append(dict(slot=self.rank, payment=payment))
            return options
        if frame:
            from .ranger import subclass as ranger_path

            if frame.independent_summon and (
                self.id != "spell.summon-fey"
                or not ranger_path(actor, "fey-wanderer", 11)
            ):
                raise ValueError("只有妖精漫游者能让妖精召唤术免于专注")
            frame.spell_id = self.id
            if quickened_limit:
                raise ValueError("瞬发法术后本回合无法施放另一道有环法术")
            if frame.psychic_damage and not patron(actor, "great-old-one", 3):
                raise ValueError("Psychic Spells is unavailable")
            if not frame.payment and needs_divine_payment:
                raise ValueError("请选择合法的牧师免费施法方式")
            if frame.replace_attack and (
                frame.payment or frame.quickened or frame.metamagic
            ):
                raise ValueError("战争魔法按原本施法时间和法术位替换攻击")
            if frame.payment == CANTRIP and (frame.quickened or frame.metamagic):
                raise ValueError("替换额外攻击的戏法必须按原施法时间施展")
            if frame.payment:
                if frame.payment not in free_casts or frame.slot != self.rank:
                    raise ValueError(
                        "Free casting requires the spell's base rank and an available use"
                    )
            elif frame.slot not in normal_slots:
                raise ValueError("Invalid spell slot")
            if continuing_ritual and frame.slot != actor.ritual.slot:
                raise ValueError("Maintain the same spell slot for the casting")
            if frame.secondary_target_id and not (
                self.id == "spell.elemental-weapon"
                or self.id == "spell.misty-step" and ranger_path(actor, "fey-wanderer", 15)
            ):
                if not self.heals or constellation(actor) != "chalice" or frame.payment:
                    raise ValueError(
                        "Chalice requires a healing spell cast with a slot"
                    )
                targets(
                    ctx,
                    frame.model_copy(update={"targets": [frame.secondary_target_id]}),
                    30,
                    requires_sight=False,
                )
            wizard.validate_recovery(actor, frame, self.id)
            wizard.validate_overchannel(actor, frame, self.id)
            validate_free_target(ctx, frame)
            validate_variants(ctx, actor, frame, self)
            if not from_scroll:
                check_somatic(actor, frame, self.id)
            if frame.payment == CHAIN_FREE:
                check_chain_cast(ctx, frame)
            else:
                with feat_cast_stats(actor, self.id):
                    self.validate(ctx, frame)

    def budget(self, actor, frame):
        if frame and frame.war_caster:
            return "reactions"
        from .sorcerer_surge import QUICK as SURGE_QUICK
        from .bard_colleges import MAJESTY

        if frame and frame.payment == MAJESTY:
            return "bonus_actions"
        if not self.bonus and not self.long_cast and has(actor, SURGE_QUICK):
            return "bonus_actions"
        from .cleric import INTERVENTION, WISH

        from .paladin import ELDER, buff_id
        from .metamagic import budget_for

        if modified := budget_for(frame):
            return modified

        if frame and frame.quickened:
            if self.bonus or self.long_cast or not has(actor, buff_id(ELDER)):
                raise ValueError("上古斗士的迅捷施法不可用")
            return "bonus_actions"
        if frame and frame.payment in {INTERVENTION, WISH}:
            return "actions"
        if (
            not frame
            and self.bonus
            and not actor.bonus_actions
            and actor.resources.get(INTERVENTION)
        ):
            return "actions"
        return "bonus_actions" if self.bonus else "actions"

    def cast(self, ctx, frame):
        with feat_cast_stats(ctx.state.creatures[frame.actor_id], self.id):
            return self._cast(ctx, frame)

    def _cast(self, ctx, frame):
        from .spells.level_03.effects import offer_counter

        from .warlock import AT_WILL, CHAIN_FREE, CUNNING, spell_origin
        from .cleric import INTERVENTION, WAR_GOD, pay_divine
        from .metamagic import (
            begin as begin_variants,
            finish as finish_variants,
            selected,
            EXTENDED,
            QUICKENED,
            POINTS,
        )
        from .sorcerer import DRAGON, PSIONIC, subclass
        from .sorcerer_surge import after_spell, tag_spell
        from .warlock_patrons import DISAPPEAR, bewitching, patron
        from .spells.level_04.effects import ABERRATION, independent_summon
        from .spells.level_01.familiar import chain_cast

        from .bard_colleges import (
            CANTRIP,
            MAJESTY,
            after_cast,
            begin_majesty,
            spend_cantrip,
        )
        from .spells.level_02.areas import blocks_verbal
        from .rogue_paths import mark_ambush, theft

        caster = ctx.state.creatures[frame.actor_id]
        subtle_school = self.id in wizard.ILLUSION or self.id in {
            "spell.hideous-laughter",
            "spell.hex",
            "spell.sleep",
            "spell.dissonant-whispers",
            "spell.hold-person",
            "spell.calm-emotions",
            "spell.hold-monster",
            "spell.power-word-stun",
            "spell.power-word-kill",
            "spell.mind-sliver",
        }
        from .fighter import use_attack, war_magic_cost
        from .spells.level_05.telekinesis import TELEKINESIS
        from .fighter_psi import ENERGY as PSI_ENERGY, MASTER_POOL

        silent = (
            self.id == TELEKINESIS
            and frame.payment in {PSI_ENERGY, MASTER_POOL}
            or frame.silent_metamagic
            or frame.payment == PSIONIC
            and not self.id == "spell.summon-aberration"
            or patron(caster, "great-old-one", 3)
            and subtle_school
        )
        concentration = (
            self.concentration
            and not (self.id == "spell.bestow-curse" and frame.slot >= 5)
            and not frame.independent_summon
            and frame.payment != WAR_GOD
            and not (self.id == ABERRATION and independent_summon(frame))
            and not (
                self.id == DRAGON
                and frame.option
                and frame.option.startswith("companion:")
                and subclass(caster, "draconic", 18)
            )
        )
        long_cast = self.long_cast and frame.payment not in {CHAIN_FREE, INTERVENTION}
        if frame.stage == "build":
            if frame.through_gaze or frame.through_duplicate:
                spell_origin(ctx, frame, caster)
            if self.verbal and not silent and blocks_verbal(ctx.state, caster):
                raise ValueError("此处无法使用声音成分施法")
            from .spells.level_01.effects import end_sanctuary

            frame.spell_id = self.id
            origin = spell_origin(ctx, frame, caster)
            frame.spell_source_point, frame.spell_source_altitude = origin.location, origin.altitude
            end_sanctuary(ctx, frame, caster)
            mark_ambush(ctx, frame, caster)
            if frame.replace_attack:
                use_attack(ctx, frame, caster, war_magic_cost(caster, self))
                caster.fighter_war_magic = True
            elif frame.payment == CANTRIP:
                spend_cantrip(ctx, frame, caster)
            else:
                ctx.spend(frame, caster, action=self.budget(caster, frame), magic=True)
            from .equipment import SCROLL_PAYMENT, consume, owned_item

            if frame.payment == SCROLL_PAYMENT:
                consume(ctx, frame, caster, owned_item(caster, frame.item_id, "scroll"))
            if frame.payment == MAJESTY:
                begin_majesty(ctx, frame, caster)
            begin_variants(ctx, frame, caster)
            tag_spell(ctx, frame, caster, self)
            if self.rank:
                ctx.state.used_this_turn.append(f"leveled-cast:{caster.id}")
            if selected(frame, QUICKENED):
                ctx.state.used_this_turn.append(f"quickened-spell:{caster.id}")
            if frame.payment == PSIONIC:
                ctx.spend(
                    frame,
                    caster,
                    resource=POINTS,
                    resource_amount=frame.paid_slot or frame.slot,
                )
            if (
                frame.payment
                and not pay_divine(ctx, frame, caster)
                and frame.payment
                not in {
                    wizard.MASTERY,
                    wizard.THIRD_EYE,
                    PSIONIC,
                    CANTRIP,
                    MAJESTY,
                    SCROLL_PAYMENT,
                    *AT_WILL.values(),
                }
            ):
                if frame.payment == NATURAL_RECOVERY or frame.payment.startswith(
                    ("wizard.signature_spells:", "wizard.illusionist.phantasmal:")
                ):
                    caster.resources.setdefault(frame.payment, 1)
                ctx.spend(frame, caster, resource=frame.payment)
            from .effects import clear_matching

            clear_matching(
                ctx,
                frame,
                caster,
                lambda effect: effect.definition_id in {wizard.INVISIBLE, DISAPPEAR},
            )
            from .wizard import illusion_cast

            if (
                self.verbal
                and not silent
                and not (wizard.school(caster, "illusionist") and illusion_cast(frame))
            ):
                reveal(ctx, frame, caster, "verbal_spell")
            continuing = (
                long_cast
                and caster.ritual is not None
                and caster.ritual.purpose != CUNNING
            )
            if not continuing and (long_cast or concentration):
                drop_concentration(ctx, frame, caster)
            frame.stage = "resolve" if continuing else "counter"
        if frame.stage == "counter":
            if not silent and offer_counter(ctx, frame):
                return
            frame.stage = "resolve"
            if concentration:
                caster.concentration = frame.id
                if selected(frame, EXTENDED):
                    caster.extended_concentration = frame.id
            if self.rank and not long_cast and not frame.payment:
                spend_spell_slot(
                    ctx,
                    frame,
                    caster,
                    frame.paid_slot or frame.slot,
                    self.id,
                )
                wizard.recover_divination(ctx, frame, caster)
        if frame.stage == "complete" and self.id == "spell.steel-wind-strike":
            from .spells.level_05.strikes import next_strike

            if next_strike(ctx, frame):
                return
        if frame.stage == "resolve":
            from .spells.level_01.effects import redirect_spell
            from .spells.level_03.conditions import slow_spell_fails

            if slow_spell_fails(ctx, frame, caster, self.id):
                if concentration:
                    drop_concentration(ctx, frame, caster)
                ctx.emit("spell_failed", frame, spell=self.id, reason="spell.slow")
                ctx.finish()
                return

            if not redirect_spell(ctx, frame, self):
                if concentration:
                    drop_concentration(ctx, frame, caster)
                ctx.finish()
                return
            theft(ctx, frame, (ctx.state.creatures.get(key) for key in frame.targets))
            all_blocked = frame.targets and set(frame.targets) <= set(
                frame.rogue_spell_protected
            )
            if frame.payment == CHAIN_FREE:
                chain_cast(ctx, frame)
            elif not all_blocked and self.effect(ctx, frame) is False:
                return
            if not all_blocked:
                from .ranger_companion import share_spell

                share_spell(ctx, frame, caster, self.id, self.effect)
            finish_variants(ctx, frame)
            if self.heals:
                apply_chalice(ctx, frame, caster)
            if concentration and not has_concentration_effect(ctx.state, frame.id):
                drop_concentration(ctx, frame, caster)
            if not self.bonus and not long_cast:
                bewitching(ctx, frame, caster, subtle_school)
        if frame.stage in {"resolve", "complete"}:
            after_cast(ctx, frame, caster, self)
            if self.rank and not frame.payment and not long_cast:
                after_spell(ctx, frame, caster)
            wizard.finish_overchannel(ctx, frame, caster)
        ctx.finish()

    def action(self):
        return Action(
            self.id,
            self.id.replace(".", ":", 1),
            self.check,
            self.cast,
            CastFrame,
            allows_protection=self.sculptable,
        )


def point_target(ctx, frame, feet, *, free=False, requires_sight=True):
    from .warlock import spell_origin, spell_range

    caster = ctx.state.creatures[frame.actor_id]
    owner = spell_origin(ctx, frame, caster)
    from .metamagic import range_for

    feet = range_for(frame, spell_range(caster, frame.spell_id, feet))
    if (
        not frame.point
        or not cell_at(ctx.state, frame.point)
        or at_distance(ctx.state, owner.location, frame.point, owner.altitude) > feet
        or (
            not visible(ctx.state, owner, frame.point)
            if requires_sight
            else separated(ctx.state, owner.location, frame.point)
        )
        or (free and not open_cell(ctx.state, frame.point))
    ):
        raise ValueError("Select a visible point in range")
