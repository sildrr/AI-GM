"""Map stable IDs to explicit in-process handlers and source metadata."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from .state import ActionFrame, AttackFrame, Creature, Weapon

if TYPE_CHECKING:
    from .resolution import Context


Timing = Literal[
    "attack.build", "attack.initial_miss", "attack.initial_hit", "attack.final_hit"
]
Lifecycle = Literal["modifier", "optional"]
RuleCheck = Callable[["Context", AttackFrame, Creature], bool]
RuleHandler = Callable[["Context", AttackFrame, Creature], None]


@dataclass(frozen=True)
class Rule:
    id: str
    source: str
    kind: Lifecycle
    timing: Timing
    handler: RuleHandler
    applies: RuleCheck
    priority: int = 100
    innate: bool = False


@dataclass(frozen=True)
class WeaponMastery:
    id: str
    source: str
    timing: Literal["miss", "hit", "light"]
    handler: Callable | None = None


@dataclass(frozen=True)
class AreaRule:
    id: str
    source: str
    validate: Callable[..., None]


@dataclass(frozen=True)
class Buff:
    id: str
    source: str
    ac_bonus: Callable[[Creature], int] | None = None


@dataclass(frozen=True)
class Action:
    id: str
    source: str
    check: Callable[["Context", Creature, ActionFrame | None], None]
    handler: Callable[["Context", ActionFrame], None]
    frame: type[ActionFrame] = AttackFrame
    allows_haste: bool = False
    allows_protection: bool = False


@dataclass(frozen=True)
class Decision:
    id: str
    source: str
    accept: Callable[["Context", ActionFrame, Creature], None]


@dataclass(frozen=True)
class TestReaction:
    id: str
    source: str
    option: Callable[["Context", Creature, Creature, str], str | None]
    modifier: Callable[["Context", ActionFrame, Creature], int]


@dataclass(frozen=True)
class AttackDamageRule:
    id: str
    source: str
    modifier: Callable[
        ["Context", AttackFrame, Creature, Weapon, int], tuple[str, int] | None
    ]


@dataclass(frozen=True)
class TestReplacement:
    id: str
    source: str
    choices: Callable
    consume: Callable


@dataclass(frozen=True)
class DamageFilter:
    id: str
    source: str
    apply: Callable


class Registry:
    def __init__(
        self,
        actions: tuple[Action, ...],
        rules: tuple[Rule, ...],
        buffs: tuple[Buff, ...],
        decisions: tuple[Decision, ...] = (),
        area_rules: tuple[AreaRule, ...] = (),
        masteries: tuple[WeaponMastery, ...] = (),
        test_reactions: tuple[TestReaction, ...] = (),
        attack_damage: tuple[AttackDamageRule, ...] = (),
        test_replacements: tuple[TestReplacement, ...] = (),
        damage_filters: tuple[DamageFilter, ...] = (),
    ):
        self.actions = {entry.id: entry for entry in actions}
        self.rules = {entry.id: entry for entry in rules}
        self.decisions = {entry.id: entry for entry in decisions}
        self.masteries = {entry.id: entry for entry in masteries}
        self.area_rules = {entry.id: entry for entry in area_rules}
        self.buffs = {entry.id: entry for entry in buffs}
        self.test_reactions = {entry.id: entry for entry in test_reactions}
        self.attack_damage = {entry.id: entry for entry in attack_damage}
        self.test_replacements = {entry.id: entry for entry in test_replacements}
        self.damage_filters = {entry.id: entry for entry in damage_filters}
        records = (
            actions,
            rules,
            buffs,
            decisions,
            area_rules,
            masteries,
            test_reactions,
            attack_damage,
            test_replacements,
            damage_filters,
        )
        all_ids = [entry.id for group in records for entry in group]
        if len(all_ids) != len(set(all_ids)):
            raise ValueError("Duplicate combat definition ID")
