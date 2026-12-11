"""Authoring contract for a future data-driven 2024 rules interpreter.

This module validates documents. It NEVER executes effects, spends resources,
loads code, or treats a valid document as a migrated executable rule.
"""

from __future__ import annotations

import math
from typing import Annotated, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, model_validator

VERSION = "0.1.0"
Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.:-]{0,159}$")]
Positive = Annotated[int, Field(ge=1, le=1000000)]
Nonnegative = Annotated[int, Field(ge=0, le=1000000)]
Symbol = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Constant(Contract):
    type: Literal["constant"]
    value: bool | int | float | str | None

    @model_validator(mode="after")
    def finite_value(self):
        if isinstance(self.value, float) and not math.isfinite(self.value):
            raise ValueError("Constants must be finite JSON values")
        if isinstance(self.value, str) and len(self.value) > 2000:
            raise ValueError("Constant strings exceed 2000 characters")
        return self


class Reference(Contract):
    type: Literal["reference"]
    path: Annotated[
        str,
        Field(
            pattern=r"^(actor|target|event|choice|resource|instance|world|roll)\.[a-zA-Z0-9_.:-]+$",
            max_length=240,
        ),
    ]

    @model_validator(mode="after")
    def safe_path(self):
        if any(
            not part or part.startswith("_") or "__" in part
            for part in self.path.split(".")
        ):
            raise ValueError(
                "References are data paths, never attributes or executable expressions"
            )
        return self


class Operation(Contract):
    type: Literal["operation"]
    op: Literal[
        "add",
        "subtract",
        "multiply",
        "divide",
        "floor",
        "ceil",
        "min",
        "max",
        "eq",
        "ne",
        "lt",
        "le",
        "gt",
        "ge",
        "all",
        "any",
        "not",
        "contains",
        "count",
        "lookup",
    ]
    args: Annotated[list[Expression], Field(min_length=1, max_length=32)]

    @model_validator(mode="after")
    def arity(self):
        unary = {"floor", "ceil", "not", "count"}
        binary = {
            "subtract",
            "divide",
            "eq",
            "ne",
            "lt",
            "le",
            "gt",
            "ge",
            "contains",
            "lookup",
        }
        if (
            self.op in unary
            and len(self.args) != 1
            or self.op in binary
            and len(self.args) != 2
        ):
            raise ValueError("Invalid expression arity")
        if (
            self.op == "divide"
            and isinstance(self.args[1], Constant)
            and self.args[1].value == 0
        ):
            raise ValueError("Division by zero")
        return self


class Scale(Contract):
    type: Literal["scale"]
    input: Reference
    thresholds: Annotated[list[Threshold], Field(min_length=1, max_length=30)]
    default: Constant

    @model_validator(mode="after")
    def ordered(self):
        values = [row.at_least for row in self.thresholds]
        if values != sorted(set(values)):
            raise ValueError("Scale thresholds must be unique and ascending")
        return self


class Threshold(Contract):
    at_least: Nonnegative
    value: Constant


Expression = Annotated[
    Union[Constant, Reference, Operation, Scale], Field(discriminator="type")
]


class Source(Contract):
    document: Annotated[str, Field(min_length=1, max_length=240)]
    locator: Annotated[str, Field(min_length=1, max_length=400)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    url: Annotated[str, Field(pattern=r"^https://", max_length=1500)] | None = None


class Provenance(Contract):
    edition: Literal["2024"]
    srd_version: Literal["5.2.1"]
    content_ids: Annotated[list[Identifier], Field(min_length=1, max_length=40)]
    sources: Annotated[list[Source], Field(min_length=1, max_length=20)]
    review: Literal["draft", "verified"] = "draft"
    revision: Positive = 1


class Parameter(Contract):
    id: Symbol
    kind: Literal[
        "actor",
        "point",
        "direction",
        "ability",
        "option",
        "integer",
        "allocation",
        "slot_selection",
        "entry",
    ]
    label: Annotated[str, Field(min_length=1, max_length=160)]
    required: bool = True
    options: list[Identifier] = Field(default_factory=list)
    minimum: Nonnegative | None = None
    maximum: Nonnegative | None = None
    depends_on: list[Identifier] = Field(default_factory=list)
    authority: Literal["controller", "target_controller", "gm"] = "controller"

    @model_validator(mode="after")
    def bounds(self):
        if (
            self.minimum is not None
            and self.maximum is not None
            and self.minimum > self.maximum
        ):
            raise ValueError("Choice minimum exceeds maximum")
        if self.kind == "option" and not self.options:
            raise ValueError("An option choice needs enumerated options")
        return self


class Area(Contract):
    shape: Literal["sphere", "cube", "cone", "cylinder", "emanation", "line"]
    origin: Literal["actor", "point", "target"]
    radius_ft: Positive | None = None
    radius_multiplier: Expression | None = None
    length_ft: Positive | None = None
    width_ft: Positive | None = None
    height_ft: Positive | None = None
    include_origin: bool = False
    propagation: Literal[
        "blocked_by_total_cover", "through_openings", "explicit_override"
    ] = "blocked_by_total_cover"
    direction_parameter: Identifier | None = None
    point_parameter: Identifier | None = None
    cube_origin: Literal["center", "face"] = "center"
    face_horizontal_parameter: Symbol | None = None
    face_vertical_parameter: Symbol | None = None
    face_rotation_parameter: Symbol | None = None

    @model_validator(mode="after")
    def dimensions(self):
        if self.radius_multiplier is not None and self.radius_ft is None:
            raise ValueError("Radius scaling requires a radius")
        required = {
            "sphere": ("radius_ft",),
            "emanation": ("radius_ft",),
            "cone": ("length_ft",),
            "cube": ("length_ft",),
            "cylinder": ("radius_ft", "height_ft"),
            "line": ("length_ft", "width_ft"),
        }
        if any(getattr(self, field) is None for field in required[self.shape]):
            raise ValueError("Missing area dimensions")
        if self.origin == "point" and not self.point_parameter:
            raise ValueError("Point-origin areas require a declared point choice")
        if self.shape in {"cone", "line"} and not self.direction_parameter:
            raise ValueError("Directional areas require a declared direction choice")
        if self.cube_origin == "face" and (self.shape != "cube" or not self.direction_parameter):
            raise ValueError("Face-origin cubes require a direction choice")
        if any((self.face_horizontal_parameter, self.face_vertical_parameter, self.face_rotation_parameter)) and self.cube_origin != "face":
            raise ValueError("Face choices require a face-origin cube")
        return self


class Target(Contract):
    entity: Literal["self", "creature", "object", "point", "area"]
    relation: Literal["any", "self", "ally", "enemy", "other"] = "any"
    selection: Literal["choose", "all_eligible"] = "choose"
    parameter: Identifier | None = None
    minimum: Nonnegative = 1
    maximum: Expression = Field(
        default_factory=lambda: Constant(type="constant", value=1)
    )
    range_ft: Expression | None = None
    requires_sight: bool = False
    requires_line_of_effect: bool = True
    willing: bool = False
    predicates: list[Expression] = Field(default_factory=list)
    area: Area | None = None

    @model_validator(mode="after")
    def selector(self):
        if self.entity == "area" and not self.area:
            raise ValueError("Area target requires geometry")
        if self.entity != "area" and self.area:
            raise ValueError("Only area targets accept area geometry")
        if (
            self.entity not in {"self", "area"}
            and self.selection == "choose"
            and not self.parameter
        ):
            raise ValueError("Selected targets require a choice parameter")
        if isinstance(self.maximum, Constant):
            value = self.maximum.value
            if type(value) is not int or value < self.minimum:
                raise ValueError(
                    "Target maximum must be an integer at least the minimum"
                )
        return self


Event = Literal[
    "activate",
    "passive_sync",
    "turn_start",
    "turn_end",
    "round_start",
    "round_end",
    "initiative",
    "attack_declared",
    "attack_roll",
    "attack_hit",
    "attack_miss",
    "critical_hit",
    "weapon_damage_dealt",
    "psionic_strike_dealt",
    "damage_incoming",
    "damage_applied",
    "healing_applied",
    "healing_incoming",
    "roll_declared",
    "roll_resolved",
    "grant_added",
    "grant_removed",
    "encounter_start",
    "encounter_end",
    "save_declared",
    "save_failed",
    "save_succeeded",
    "check_declared",
    "check_resolved",
    "spell_declared",
    "spell_cast",
    "feature_used",
    "spell_interrupted",
    "move_step",
    "area_enter",
    "area_leave",
    "condition_added",
    "condition_removed",
    "hp_zero",
    "death_save",
    "rest_started",
    "rest_finished",
    "elapsed_time",
    "equip_changed",
    "level_changed",
    "effect_ended",
]


class Trigger(Contract):
    id: Symbol
    event: Event
    phase: Literal["before", "after", "replace"] = "after"
    subject: Literal["owner", "source", "target", "any"] = "owner"
    conditions: list[Expression] = Field(default_factory=list)
    optional: bool = False
    allow_incapacitated: bool = False
    information: Literal[
        "before_roll", "after_roll_before_result", "after_result", "public_event"
    ] = "public_event"
    priority: Annotated[int, Field(ge=-100, le=100)] = 0
    window: Literal["none", "controller_choice", "reaction", "interrupt"] = "none"
    limit: Limit | None = None


class Limit(Contract):
    count: Positive
    scope: Literal[
        "event",
        "attack",
        "turn",
        "owner_turn",
        "round",
        "cast",
        "target",
        "encounter",
        "short_rest",
        "long_rest",
    ]
    key_by: list[Reference] = Field(default_factory=list)


class Cost(Contract):
    kind: Literal[
        "action",
        "bonus",
        "reaction",
        "movement",
        "resource",
        "spell_slot",
        "inventory",
        "hit_die",
    ]
    resource_id: Identifier | None = None
    amount: Expression
    rank: Expression | None = None
    alternative_group: Identifier | None = None
    reserve_at: Literal["declaration"] = "declaration"
    commit_at: Literal["attempt", "resolution", "hit", "failed_save"] = "attempt"
    on_cancel: Literal["release", "commit"] = "release"

    @model_validator(mode="after")
    def pool(self):
        if (
            self.kind in {"resource", "spell_slot", "inventory", "hit_die"}
            and not self.resource_id
        ):
            raise ValueError("Resource-backed costs require a stable pool ID")
        if self.kind == "spell_slot" and self.rank is None:
            raise ValueError("Spell slot costs require a rank")
        if isinstance(self.amount, Constant) and (
            type(self.amount.value) not in (int, float) or self.amount.value < 0
        ):
            raise ValueError("Costs must be nonnegative numbers")
        return self


class Recovery(Contract):
    event: Literal["short_rest", "long_rest", "initiative", "dawn", "elapsed_time"]
    mode: Literal["fill", "add", "roll"]
    amount: Expression | None = None
    dice_count: Positive | None = None
    dice_sides: Literal[4, 6, 8, 10, 12, 20, 100] | None = None
    cap_at_maximum: Literal[True] = True

    @model_validator(mode="after")
    def recovery_shape(self):
        if self.mode == "add" and self.amount is None:
            raise ValueError("Additive recovery requires an amount")
        if self.mode == "roll" and (self.dice_count is None or self.dice_sides is None):
            raise ValueError("Random recovery requires dice")
        return self


class Resource(Contract):
    id: Identifier
    name: str
    kind: Literal["counter", "dice_pool", "spell_slots", "hit_dice", "item_charges"]
    maximum: Expression | None = None
    slot_table: Reference | None = None
    die_sides: Expression | None = None
    recoveries: list[Recovery] = Field(default_factory=list)
    migration: Literal["preserve_spent"] = "preserve_spent"

    @model_validator(mode="after")
    def dice(self):
        if self.kind == "spell_slots" and (
            self.slot_table is None or self.maximum is not None
        ):
            raise ValueError(
                "Spell slots require a rank-indexed table, not a scalar maximum"
            )
        if self.kind != "spell_slots" and (
            self.maximum is None or self.slot_table is not None
        ):
            raise ValueError("Non-slot resources require a scalar maximum")
        if self.kind == "dice_pool" and self.die_sides is None:
            raise ValueError("Dice pools require their die size")
        return self


class Duration(Contract):
    kind: Literal[
        "instant", "rounds", "seconds", "until_event", "until_dispelled", "permanent"
    ] = "instant"
    amount: Expression | None = None
    tick: Literal[
        "world_clock",
        "owner_turn_start",
        "owner_turn_end",
        "target_turn_start",
        "target_turn_end",
        "round_end",
    ] = "world_clock"
    concentration: bool = False
    end_events: list[Event] = Field(default_factory=list)
    end_conditions: list[Expression] = Field(default_factory=list)
    repeat_save: RepeatSave | None = None
    include_current_turn: bool = False

    @model_validator(mode="after")
    def duration_shape(self):
        if self.include_current_turn and (self.kind != "rounds" or self.tick not in {"owner_turn_end", "target_turn_end"}):
            raise ValueError("Current-turn ticking requires a round duration ending on a turn end")
        if self.kind in {"rounds", "seconds"} and self.amount is None:
            raise ValueError("Timed effects require an amount")
        if self.kind == "until_event" and not self.end_events:
            raise ValueError("Event durations require end events")
        if self.kind == "instant" and (
            self.amount is not None or self.concentration or self.repeat_save
        ):
            raise ValueError(
                "Instant effects cannot carry time, concentration or repeated saves"
            )
        return self


class RepeatSave(Contract):
    at: Literal[
        "owner_turn_start", "owner_turn_end", "target_turn_start", "target_turn_end"
    ]
    ability: Literal["str", "dex", "con", "int", "wis", "cha"]
    dc: Expression
    end_on_success: bool = True


class Stacking(Contract):
    group: Identifier
    policy: Literal[
        "replace_same_source",
        "highest_only",
        "refresh_duration",
        "independent",
        "no_stack",
    ]
    identity: list[Literal["definition_id", "source_id", "target_id", "cast_id"]] = (
        Field(min_length=1)
    )
    on_conflict: Literal["suppress", "replace", "reject"] = "suppress"
    winner: Literal["newest", "highest_value", "controller_choice", "stable_order"] = (
        "newest"
    )


class RollStep(Contract):
    id: Symbol
    type: Literal["roll"]
    count: Expression
    sides: Literal[4, 6, 8, 10, 12, 20, 100]
    add: Expression = Field(default_factory=lambda: Constant(type="constant", value=0))
    mode: Literal["normal", "advantage", "disadvantage"] = "normal"
    sharing: Literal["per_target", "per_attack", "per_cast"] = "per_target"


class TestStep(Contract):
    id: Symbol
    type: Literal["test"]
    kind: Literal["check", "save", "attack", "death_save", "passive_check"]
    subject: Literal["actor", "target"]
    ability: Literal["str", "dex", "con", "int", "wis", "cha"] | None = None
    skill: Identifier | None = None
    dc: Expression
    tags: list[Identifier] = Field(default_factory=list)
    disadvantage_if_creature_types: list[Identifier] = Field(default_factory=list)


class BranchStep(Contract):
    id: Symbol
    type: Literal["branch"]
    condition: Expression
    then: Annotated[list[Step], Field(min_length=1, max_length=100)]
    otherwise: Annotated[list[Step], Field(max_length=100)] = Field(
        default_factory=list
    )


class EachStep(Contract):
    id: Symbol
    type: Literal["for_each_target"]
    steps: Annotated[list[Step], Field(min_length=1, max_length=100)]


class HealStep(Contract):
    id: Symbol
    type: Literal["heal", "temporary_hp", "damage"]
    subject: Literal["actor", "target"]
    amount: Expression
    damage_type: (
        Literal[
            "acid",
            "bludgeoning",
            "cold",
            "fire",
            "force",
            "lightning",
            "necrotic",
            "piercing",
            "poison",
            "psychic",
            "radiant",
            "slashing",
            "thunder",
            "untyped",
        ]
        | None
    ) = None
    tags: list[Identifier] = Field(default_factory=list)
    cap: Expression | None = None

    @model_validator(mode="after")
    def typed_damage(self):
        if self.type == "damage" and not self.damage_type:
            raise ValueError("Damage must declare its type")
        if self.type != "damage" and self.damage_type:
            raise ValueError("Healing cannot carry a damage type")
        return self


class ConditionStep(Contract):
    id: Symbol
    type: Literal["condition"]
    subject: Literal["actor", "target"]
    condition: Literal[
        "blinded",
        "charmed",
        "deafened",
        "exhaustion",
        "frightened",
        "grappled",
        "incapacitated",
        "invisible",
        "paralyzed",
        "petrified",
        "poisoned",
        "prone",
        "restrained",
        "stunned",
        "unconscious",
    ]
    operation: Literal["add", "remove"]


class MoveStep(Contract):
    id: Symbol
    type: Literal["move"]
    subject: Literal["actor", "target"]
    mode: Literal["walk", "forced", "teleport"]
    distance_ft: Expression
    destination_parameter: Identifier
    provokes_opportunity: bool
    uses_movement_budget: bool
    require_unoccupied_destination: Literal[True] = True


class ResourceStep(Contract):
    id: Symbol
    type: Literal["restore_resource"]
    resource_id: Identifier
    amount: Expression
    cap_at_maximum: Literal[True] = True


class RestoreSpellSlotsStep(Contract):
    id: Symbol
    type: Literal["restore_spell_slots"]
    parameter: Symbol
    maximum_total: Expression
    maximum_rank: Literal[5] = 5


class ExtraActionStep(Contract):
    id: Symbol
    type: Literal["grant_budget"]
    subject: Literal["actor", "target"]
    budget: Literal["action", "bonus", "reaction", "attack", "movement"]
    amount: Expression
    allowed_actions: Annotated[list[Identifier], Field(min_length=1)]
    forbidden_tags: list[Identifier] = Field(default_factory=list)
    expires: Literal["turn_end"] = "turn_end"


class DiceBonus(Contract):
    count: Expression
    sides: Literal[4, 6, 8, 10, 12, 20, 100]
    roll_when: Literal["each_qualifying_event"] = "each_qualifying_event"


class ModifierStep(Contract):
    id: Symbol
    type: Literal["modifier"]
    subject: Literal["actor", "target", "event"]
    statistic: Literal[
        "ac",
        "hp_max",
        "speed",
        "ability",
        "skill",
        "save",
        "attack",
        "damage",
        "healing",
        "range",
        "critical_threshold",
        "proficiency",
    ]
    operation: Literal[
        "add",
        "multiply",
        "set_base",
        "minimum",
        "maximum",
        "advantage",
        "disadvantage",
        "grant_proficiency",
        "grant_expertise",
        "resistance",
        "immunity",
        "vulnerability",
    ]
    value: Expression | None = None
    evaluation: Literal["snapshot_on_grant", "live"] = "live"
    selector: Identifier | Reference | None = None
    dice: DiceBonus | None = None
    applies_when: list[Expression] = Field(default_factory=list)
    stage: Literal[
        "base",
        "pre_roll",
        "post_roll",
        "pre_resistance",
        "post_resistance",
        "pre_temporary_hp",
        "final",
    ] = "final"

    @model_validator(mode="after")
    def value_required(self):
        if (
            self.operation in {"add", "multiply", "set_base", "minimum", "maximum"}
            and self.value is None
            and self.dice is None
        ):
            raise ValueError("Numeric modifiers require a value or per-event dice")
        return self


class RerollStep(Contract):
    id: Symbol
    type: Literal["reroll", "replace_roll"]
    roll_reference: Reference
    use: Literal["new", "higher", "lower"] = "new"
    replacement: Expression | None = None
    add: Expression | None = None

    @model_validator(mode="after")
    def replacement_required(self):
        if self.type == "replace_roll" and self.replacement is None:
            raise ValueError("Replacement rolls require a stored result")
        if not (
            self.roll_reference.path.startswith("roll.")
            or self.roll_reference.path.startswith("event.roll.")
        ):
            raise ValueError("Roll operations need a roll binding")
        return self


class ChooseStep(Contract):
    id: Symbol
    type: Literal["choose"]
    parameter: Identifier
    controller: Literal["owner", "target", "gm"] = "owner"
    on_decline: Literal["cancel_release_reserved", "continue", "stop_commit_reserved"]


class AdjudicateStep(Contract):
    id: Symbol
    type: Literal["adjudicate"]
    reason: Annotated[str, Field(min_length=1, max_length=1000)]
    required_mechanisms: Annotated[list[Identifier], Field(min_length=1)]
    resume: Literal["after_gm_decision"] = "after_gm_decision"


Step = Annotated[
    Union[
        RollStep,
        TestStep,
        BranchStep,
        EachStep,
        HealStep,
        ConditionStep,
        MoveStep,
        ResourceStep,
        RestoreSpellSlotsStep,
        ExtraActionStep,
        ModifierStep,
        RerollStep,
        ChooseStep,
        AdjudicateStep,
    ],
    Field(discriminator="type"),
]


class Program(Contract):
    trigger: Identifier
    costs: list[Cost] = Field(default_factory=list)
    target: Target
    duration: Duration = Field(default_factory=Duration)
    stacking: Stacking | None = None
    steps: Annotated[list[Step], Field(min_length=1, max_length=100)]


class Grant(Contract):
    definition_id: Identifier
    at_class_level: Nonnegative = 0
    choose_count: Nonnegative | None = None
    options: list[Identifier] = Field(default_factory=list)
    always_prepared: bool = False

    @model_validator(mode="after")
    def choice_count(self):
        if self.choose_count is not None and (
            not self.options or self.choose_count > len(set(self.options))
        ):
            raise ValueError("Grant selection exceeds its unique options")
        return self


class CommonDefinition(Contract):
    id: Identifier
    name: Annotated[str, Field(min_length=1, max_length=160)]
    provenance: Provenance
    tags: list[Identifier] = Field(default_factory=list)
    conditions: list[Expression] = Field(default_factory=list)
    parameters: list[Parameter] = Field(default_factory=list)
    triggers: list[Trigger] = Field(default_factory=list)
    programs: list[Program] = Field(default_factory=list)
    grants: list[Grant] = Field(default_factory=list)
    external_mechanisms: list[Identifier] = Field(default_factory=list)


class ActionDefinition(CommonDefinition):
    kind: Literal["action"]
    tags: Annotated[list[Identifier], Field(min_length=1)]


class FeatureDefinition(CommonDefinition):
    kind: Literal["feature"]
    class_id: Identifier | None = None
    subclass_id: Identifier | None = None
    minimum_class_level: Nonnegative = 0
    replaces: list[Identifier] = Field(default_factory=list)


class SubclassDefinition(CommonDefinition):
    kind: Literal["subclass"]
    class_id: Identifier
    minimum_class_level: Positive


class FeatDefinition(CommonDefinition):
    kind: Literal["feat"]
    category: Literal["origin", "general", "fighting", "epic"]
    minimum_character_level: Nonnegative = 0
    repeatable: bool = False
    repeat_key: list[Identifier] = Field(default_factory=list)


class Components(Contract):
    verbal: bool
    somatic: bool
    material: bool
    focus_substitution: bool = False
    material_cost_cp: Nonnegative = 0
    consumed: bool = False
    object_requirement: str | None = None

    @model_validator(mode="after")
    def material_shape(self):
        if (
            self.material_cost_cp or self.consumed or self.object_requirement
        ) and not self.material:
            raise ValueError("Material rules require a material component")
        if self.focus_substitution and (self.material_cost_cp or self.consumed):
            raise ValueError("A focus cannot replace costly or consumed components")
        return self


class SpellDefinition(CommonDefinition):
    kind: Literal["spell"]
    level: Annotated[int, Field(ge=0, le=9)]
    school: Literal[
        "abjuration",
        "conjuration",
        "divination",
        "enchantment",
        "evocation",
        "illusion",
        "necromancy",
        "transmutation",
    ]
    classes: Annotated[list[Identifier], Field(min_length=1)]
    casting_seconds: Nonnegative = 0
    ritual: bool = False
    components: Components
    scaling: list[Expression] = Field(default_factory=list)


Definition = Annotated[
    Union[
        ActionDefinition,
        FeatureDefinition,
        SubclassDefinition,
        FeatDefinition,
        SpellDefinition,
    ],
    Field(discriminator="kind"),
]


class Import(Contract):
    id: Identifier
    kind: Literal["action", "feature", "feat", "subclass", "spell"]
    content_id: Identifier


class ExecutionPolicy(Contract):
    atomic_unit: Literal["single_intent"] = "single_intent"
    idempotency: Literal["request_id"] = "request_id"
    revalidate: Literal["revision_and_control_version"] = "revision_and_control_version"
    randomness: Literal["server_recorded"] = "server_recorded"
    decisions: Literal["persisted_suspend_resume"] = "persisted_suspend_resume"
    simultaneous: Literal["priority_then_controller_choice"] = (
        "priority_then_controller_choice"
    )
    source_revision: Literal["pin_at_activation"] = "pin_at_activation"
    unsupported: Literal["reject_or_explicit_adjudication"] = (
        "reject_or_explicit_adjudication"
    )
    max_events_per_intent: Annotated[int, Field(ge=1, le=1024)] = 128


class RulePack(Contract):
    schema_version: Literal["0.1.0"]
    id: Identifier
    execution: ExecutionPolicy = Field(default_factory=ExecutionPolicy)
    resources: list[Resource] = Field(default_factory=list)
    imports: list[Import] = Field(default_factory=list)
    definitions: Annotated[list[Definition], Field(min_length=1, max_length=3000)]

    @model_validator(mode="after")
    def semantic_validation(self):
        validate_pack(self)
        return self


def references(value):
    if isinstance(value, Reference):
        yield value.path
    elif isinstance(value, BaseModel):
        for name in type(value).model_fields:
            yield from references(getattr(value, name))
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from references(child)


def unique(values, label):
    if len(values) != len(set(values)):
        raise ValueError("Duplicate " + label)


def walk_steps(steps):
    for step in steps:
        yield step
        if isinstance(step, BranchStep):
            yield from walk_steps(step.then)
            yield from walk_steps(step.otherwise)
        if isinstance(step, EachStep):
            yield from walk_steps(step.steps)


def check_step_bindings(steps, available):
    available = set(available)
    for step in steps:
        # Nested branches have lexical result scopes; they cannot leak results.
        fields = step.model_dump(exclude={"then", "otherwise", "steps"})

        def refs(node):
            if isinstance(node, dict):
                if node.get("type") == "reference":
                    yield node["path"]
                else:
                    for child in node.values():
                        yield from refs(child)
            elif isinstance(node, list):
                for child in node:
                    yield from refs(child)

        for path in refs(fields):
            if path.startswith("roll.") and path.split(".")[1] not in available:
                raise ValueError(
                    "Unknown, forward or out-of-scope roll binding: " + path
                )
        if isinstance(step, BranchStep):
            check_step_bindings(step.then, available)
            check_step_bindings(step.otherwise, available)
        elif isinstance(step, EachStep):
            check_step_bindings(step.steps, available)
        elif isinstance(step, (RollStep, TestStep, HealStep)):
            available.add(step.id)


def numeric_expression(expr, label, minimum=None, integer=False):
    """Reject statically impossible values; reference typing needs the future registry."""
    if isinstance(expr, Constant):
        value = expr.value
        if type(value) not in (int, float) or integer and type(value) is not int:
            raise ValueError(label + " requires a numeric value")
        if minimum is not None and value < minimum:
            raise ValueError(label + " is below its minimum")
    elif isinstance(expr, Scale):
        for value in [expr.default] + [row.value for row in expr.thresholds]:
            numeric_expression(value, label, minimum, integer)
    elif isinstance(expr, Operation) and expr.op in {
        "eq",
        "ne",
        "lt",
        "le",
        "gt",
        "ge",
        "all",
        "any",
        "not",
        "contains",
    }:
        raise ValueError(label + " cannot use a boolean expression")


def predicate_expression(expr):
    if isinstance(expr, Constant) and type(expr.value) is not bool:
        raise ValueError("Conditions require boolean expressions")
    if isinstance(expr, Operation):
        if expr.op not in {
            "eq",
            "ne",
            "lt",
            "le",
            "gt",
            "ge",
            "all",
            "any",
            "not",
            "contains",
            "lookup",
        }:
            raise ValueError("Conditions cannot use numeric expressions")
        if expr.op in {"all", "any", "not"}:
            for arg in expr.args:
                predicate_expression(arg)


def validate_pack(pack):
    import_ids = [x.id for x in pack.imports]
    ids = [x.id for x in pack.definitions]
    unique(ids + import_ids, "definition/import ID")
    resource_ids = [x.id for x in pack.resources]
    unique(resource_ids, "resource ID")
    known = set(ids + import_ids)
    for pool in pack.resources:
        if pool.maximum is not None:
            numeric_expression(pool.maximum, "Resource maximum", 0, True)
        if pool.die_sides is not None:
            numeric_expression(pool.die_sides, "Resource die size", 2, True)
    for definition in pack.definitions:
        params = {p.id for p in definition.parameters}
        unique([p.id for p in definition.parameters], "parameter ID")
        triggers = {t.id for t in definition.triggers}
        unique([t.id for t in definition.triggers], "trigger ID")
        for param in definition.parameters:
            if not set(param.depends_on) <= params - {param.id}:
                raise ValueError("Unknown or self-dependent choice")

        def visit(key, seen):
            if key in seen:
                raise ValueError("Cyclic choice dependencies")
            for other in next(
                p for p in definition.parameters if p.id == key
            ).depends_on:
                visit(other, seen | {key})

        for key in params:
            visit(key, set())
        for grant in definition.grants:
            if grant.definition_id not in known or not set(grant.options) <= known:
                raise ValueError("Unresolved grant definition")
        if not definition.programs and not definition.grants:
            raise ValueError("A definition requires programs or grants")
        if isinstance(definition, SpellDefinition) and not definition.programs:
            raise ValueError(
                "A spell requires an execution program, including explicit adjudication if unsupported"
            )
        if not {p.trigger for p in definition.programs} <= triggers:
            raise ValueError("Program references an undeclared trigger")
        for path in references(definition):
            if path.startswith("choice.") and path.split(".")[1] not in params:
                raise ValueError("Undeclared choice reference: " + path)
        for path in references(definition.conditions + definition.triggers):
            if path.startswith("roll."):
                raise ValueError(
                    "Program roll results are unavailable before program execution"
                )
        for condition in definition.conditions + [
            c for t in definition.triggers for c in t.conditions
        ]:
            predicate_expression(condition)
        for program in definition.programs:
            for condition in (
                program.target.predicates + program.duration.end_conditions
            ):
                predicate_expression(condition)
            for cost in program.costs:
                numeric_expression(cost.amount, "Cost amount", 0)
            if program.target.range_ft is not None:
                numeric_expression(program.target.range_ft, "Range", 0)
            for path in references(program.costs + [program.target, program.duration]):
                if path.startswith("roll."):
                    raise ValueError(
                        "Target, duration and reserved costs cannot depend on future program rolls"
                    )
            all_steps = list(walk_steps(program.steps))
            unique([s.id for s in all_steps], "step ID")
            for step in all_steps:
                if isinstance(step, RollStep):
                    numeric_expression(step.count, "Dice count", 1, True)
                    numeric_expression(step.add, "Dice bonus")
                if isinstance(step, TestStep):
                    numeric_expression(step.dc, "Test DC", 0, True)
                if isinstance(step, (HealStep, ResourceStep, ExtraActionStep)):
                    numeric_expression(step.amount, "Effect amount", 0, True)
                if isinstance(step, MoveStep):
                    numeric_expression(step.distance_ft, "Movement distance", 0)
                if isinstance(step, BranchStep):
                    predicate_expression(step.condition)
                if isinstance(step, ModifierStep):
                    for condition in step.applies_when:
                        predicate_expression(condition)
                    if step.dice:
                        numeric_expression(step.dice.count, "Modifier dice", 1, True)

            check_step_bindings(program.steps, set())
            if program.duration.kind != "instant" and not program.stacking:
                raise ValueError(
                    "Persistent programs require an explicit stacking policy"
                )
            target = program.target
            param_refs = [target.parameter] if target.parameter else []
            if target.area:
                param_refs += [
                    target.area.direction_parameter,
                    target.area.point_parameter,
                ]
            param_refs += [s.parameter for s in all_steps if isinstance(s, ChooseStep)]
            param_refs += [
                s.destination_parameter for s in all_steps if isinstance(s, MoveStep)
            ]
            if any(p and p not in params for p in param_refs):
                raise ValueError("Undeclared UI/target parameter")
            for cost in program.costs:
                if cost.resource_id and cost.resource_id not in resource_ids:
                    raise ValueError("Undeclared cost resource")
            for step in all_steps:
                if (
                    isinstance(step, ResourceStep)
                    and step.resource_id not in resource_ids
                ):
                    raise ValueError("Undeclared restore resource")
    graph = {
        d.id: [g.definition_id for g in d.grants]
        + [x for g in d.grants for x in g.options]
        for d in pack.definitions
    }

    def visit_grant(key, path):
        if key in path:
            raise ValueError("Cyclic definition grants")
        for child in graph.get(key, []):
            visit_grant(child, path | {key})

    for key in graph:
        visit_grant(key, set())

    # A deterministic bound against pathological documents, independent of runtime.
    def depth(value, level=0):
        if level > 32:
            raise ValueError("Rule document nesting exceeds 32 levels")
        if isinstance(value, dict):
            for child in value.values():
                depth(child, level + 1)
        elif isinstance(value, list):
            for child in value:
                depth(child, level + 1)

    depth(pack.model_dump())


def read_pack(path):
    import json
    from pathlib import Path

    path = Path(path)
    if path.stat().st_size > 10 * 1024 * 1024:
        raise ValueError("Rule pack exceeds 10 MB")

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON field: " + key)
            result[key] = value
        return result

    def invalid_number(value):
        raise ValueError("Non-finite JSON number: " + value)

    return json.loads(
        path.read_text(), object_pairs_hook=pairs, parse_constant=invalid_number
    )


def inspect_pack(raw):
    """Authoring diagnostics; execution_ready stays false until a real interpreter exists."""
    pack = RulePack.model_validate(raw)
    return dict(
        schema_version=VERSION,
        pack_id=pack.id,
        schema_valid=True,
        semantic_validation=True,
        context_types_validated=False,
        execution_ready=False,
        runtime_binding="not_connected",
        definitions=[
            dict(
                id=d.id,
                kind=d.kind,
                source_review=d.provenance.review,
                runtime_binding="not_connected",
                required_operations=sorted(
                    {s.type for p in d.programs for s in walk_steps(p.steps)}
                ),
                required_context_paths=sorted(
                    {path for path in references(d) if not path.startswith("roll.")}
                ),
                external_mechanisms=sorted(
                    set(d.external_mechanisms)
                    | {
                        m
                        for p in d.programs
                        for s in walk_steps(p.steps)
                        if isinstance(s, AdjudicateStep)
                        for m in s.required_mechanisms
                    }
                ),
                adjudication_required=any(
                    isinstance(s, AdjudicateStep)
                    for p in d.programs
                    for s in walk_steps(p.steps)
                ),
            )
            for d in pack.definitions
        ],
    )


for model in (Operation, Scale, Trigger, Duration, BranchStep, EachStep, RulePack):
    model.model_rebuild()
