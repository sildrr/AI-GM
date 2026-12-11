"""Combat functions registered by stable ID and their rule source."""

from .actions import (
    ATTACK_HELP,
    CORE_ACTIONS,
    EVASION,
    OPPORTUNITY_DECISION,
    SKILL_HELP,
)
from .area_spells import SCULPT_RULE
from .effects import (
    SLOW,
    POISONED,
)
from .forms import FORM_ACTIONS
from .druid import (
    DRUID_ACTIONS,
    DRUID_ATTACK_DAMAGE,
    DRUID_BUFFS,
    DRUID_DECISIONS,
    DRUID_TEST_REACTIONS,
)
from .healing_features import HEALING_FEATURES
from .registry import Buff, Registry, Rule
from .weapon_mastery import CLEAVE_DECISION, MASTERY_RULES, SAP, VEX

CRITICAL = "fighter.champion.improved_critical"
PRECISION = "fighter.battle_master.precision_attack"
SUPERIORITY = "fighter.superiority"
from .rogue import SNEAK, ROGUE_ACTIONS, ROGUE_BUFFS, can_sneak, sneak_attack
from .rogue_paths import (
    PATH_ACTIONS as ROGUE_PATH_ACTIONS,
    PATH_BUFFS as ROGUE_PATH_BUFFS,
)


def weapon_attack(ctx, frame, owner):
    return owner.id == frame.actor_id and frame.spell_weapon is None


def improve_critical(ctx, frame, owner):
    frame.critical_min = min(frame.critical_min, 19)


def can_precision(ctx, frame, owner):
    return (
        owner.id == frame.actor_id
        and not frame.hit
        and not owner.fighter_subclass
        and owner.resources.get(SUPERIORITY, 0) > 0
    )


def precision_attack(ctx, frame, owner):
    ctx.spend(frame, owner, resource=SUPERIORITY)
    level = owner.classes.get("fighter", 3)
    sides = 12 if level >= 18 else 10 if level >= 10 else 8
    frame.total += ctx.roll(frame, sides, PRECISION)
    ctx.adjudicate(frame)
    ctx.emit(
        "attack_rejudged", frame, rule_id=PRECISION, hit=frame.hit, total=frame.total
    )


from .wizard import (
    WIZARD_ACTIONS,
    WIZARD_BUFFS,
    WIZARD_DAMAGE,
    WIZARD_RULES,
    WIZARD_TESTS,
)


from .warlock import WARLOCK_ACTIONS, WARLOCK_RULES
from .warlock_patrons import WARLOCK_PATRON_ACTIONS, WARLOCK_PATRON_RULES, DISAPPEAR

from .cleric import CLERIC_ACTIONS, CLERIC_BUFFS, CLERIC_RULES

from .paladin import PALADIN_ACTIONS, PALADIN_BUFFS, PALADIN_RULES
from .barbarian import BARBARIAN_ACTIONS, BARBARIAN_BUFFS
from .barbarian_paths import (
    PATH_ACTIONS as BARBARIAN_PATH_ACTIONS,
    PATH_BUFFS as BARBARIAN_PATH_BUFFS,
)
from .monk import MONK_ACTIONS, MONK_BUFFS
from .bard import BARD_ACTIONS, BARD_BUFFS
from .bard_colleges import COLLEGE_ACTIONS, COLLEGE_BUFFS
from .monk_subclasses import (
    SUBCLASS_ACTIONS as MONK_SUBCLASS_ACTIONS,
    SUBCLASS_BUFFS as MONK_SUBCLASS_BUFFS,
)

from .sorcerer import SORCERER_ACTIONS, SORCERER_BUFFS, SORCERER_DAMAGE

from .sorcerer_surge import SURGE_ACTION, SURGE_BUFFS

from .fighter import FIGHTER_ACTIONS, FIGHTER_BUFFS
from .fighter_maneuvers import MANEUVER_ACTIONS, MANEUVER_BUFFS
from .fighter_expansion_maneuvers import EXPANSION_ACTIONS, EXPANSION_BUFFS
from .fighter_psi import PSI_ACTIONS, PSI_BUFFS
from .ranger import RANGER_ACTIONS, RANGER_BUFFS
from .ranger_companion import BEAST_ACTIONS


from .spells.catalog import SPELL_ACTIONS, SPELL_BUFFS, SPELL_DECISIONS, SPELL_RULES
from .equipment import ACTIONS as EQUIPMENT_ACTIONS
from .feats import FEAT_ACTIONS, FEAT_BUFFS

REGISTRY = Registry(
    masteries=MASTERY_RULES,
    area_rules=(SCULPT_RULE,),
    test_reactions=DRUID_TEST_REACTIONS,
    attack_damage=DRUID_ATTACK_DAMAGE,
    test_replacements=WIZARD_TESTS,
    damage_filters=(*WIZARD_DAMAGE, *SORCERER_DAMAGE),
    buffs=(
        *FEAT_BUFFS,
        *SPELL_BUFFS,
        *DRUID_BUFFS,
        *RANGER_BUFFS,
        *FIGHTER_BUFFS,
        *MANEUVER_BUFFS,
        *EXPANSION_BUFFS,
        *PSI_BUFFS,
        *CLERIC_BUFFS,
        *PALADIN_BUFFS,
        *BARBARIAN_BUFFS,
        *BARBARIAN_PATH_BUFFS,
        *MONK_BUFFS,
        *BARD_BUFFS,
        *ROGUE_BUFFS,
        *ROGUE_PATH_BUFFS,
        *COLLEGE_BUFFS,
        *MONK_SUBCLASS_BUFFS,
        *SORCERER_BUFFS,
        *SURGE_BUFFS,
        *WIZARD_BUFFS,
        Buff(DISAPPEAR, "feature:archfey-patron-6-misty-escape"),
        Buff(SLOW, "SRD 5.2.1: Slow"),
        Buff(SAP, "SRD 5.2.1: Sap"),
        Buff(VEX, "SRD 5.2.1: Vex"),
        Buff(EVASION, "action:dodge"),
        Buff(ATTACK_HELP, "action:help"),
        Buff(SKILL_HELP, "action:help"),
        Buff(POISONED, "SRD 5.2.1: Poisoned"),
    ),
    decisions=(
        *SPELL_DECISIONS,
        OPPORTUNITY_DECISION,
        CLEAVE_DECISION,
        *DRUID_DECISIONS,
    ),
    actions=(
        *CORE_ACTIONS,
        *SPELL_ACTIONS,
        *FORM_ACTIONS,
        *CLERIC_ACTIONS,
        *PALADIN_ACTIONS,
        *BARBARIAN_ACTIONS,
        *BARBARIAN_PATH_ACTIONS,
        *MONK_ACTIONS,
        *BARD_ACTIONS,
        *ROGUE_ACTIONS,
        *RANGER_ACTIONS,
        *FIGHTER_ACTIONS,
        *MANEUVER_ACTIONS,
        *EXPANSION_ACTIONS,
        *PSI_ACTIONS,
        *BEAST_ACTIONS,
        *ROGUE_PATH_ACTIONS,
        *COLLEGE_ACTIONS,
        *MONK_SUBCLASS_ACTIONS,
        *SORCERER_ACTIONS,
        SURGE_ACTION,
        *DRUID_ACTIONS,
        *WIZARD_ACTIONS,
        *WARLOCK_ACTIONS,
        *WARLOCK_PATRON_ACTIONS,
        *HEALING_FEATURES,
        *EQUIPMENT_ACTIONS,
        *FEAT_ACTIONS,
    ),
    rules=(
        *SPELL_RULES,
        *WIZARD_RULES,
        *CLERIC_RULES,
        *PALADIN_RULES,
        *WARLOCK_RULES,
        *WARLOCK_PATRON_RULES,
        Rule(
            CRITICAL,
            "feature:champion-3-improved-critical",
            "modifier",
            "attack.build",
            improve_critical,
            weapon_attack,
        ),
        Rule(
            PRECISION,
            "feature:wiki-option-precision-attack",
            "optional",
            "attack.initial_miss",
            precision_attack,
            can_precision,
        ),
        Rule(
            SNEAK,
            "feature:rogue-1-sneak-attack",
            "optional",
            "attack.final_hit",
            sneak_attack,
            can_sneak,
            innate=True,
        ),
    ),
)
