"""Typed subsystem contracts for rule-pack 0.2. No live game mutations."""

from __future__ import annotations
from typing import Annotated, Literal, Union
from pydantic import Field, model_validator
from .rule_contract import (
    Contract,
    Identifier,
    Symbol,
    Expression,
    Reference,
    Source,
    Positive,
    Nonnegative,
    Duration,
    Area,
    Limit,
    Cost,
)

Ability = Literal["str", "dex", "con", "int", "wis", "cha"]
ValueType = Literal[
    "integer",
    "number",
    "boolean",
    "string",
    "actor_id",
    "actor_list",
    "point",
    "event_id",
    "object_id",
    "effect_id",
    "effect_list",
    "token_id",
    "task_id",
    "template_id",
    "definition_id",
    "map_number",
    "slot_table",
    "string_list",
    "allocation",
]


class ContextField(Contract):
    path: Reference
    value_type: ValueType
    visibility: Literal["public", "owner", "gm", "event_participants"]
    available_at: Literal["always", "before_roll", "after_roll", "after_result"] = (
        "always"
    )
    nullable: bool = False


class Callback(Contract):
    event: Literal[
        "created",
        "ended",
        "suppressed",
        "resumed",
        "enter",
        "leave",
        "turn_start",
        "turn_end",
        "phase_start",
        "phase_end",
        "interrupted",
        "released",
        "result",
        "death",
        "command",
        "rest_finished",
        "threshold",
        "melee_hit_received",
    ]
    program: Symbol
    conditions: list[Expression] = Field(default_factory=list)
    limit: Limit | None = None


class Mechanic(Contract):
    id: Identifier
    applies_to: Annotated[list[Identifier], Field(min_length=1)]
    callbacks: list[Callback] = Field(default_factory=list)


class DerivedNode(Contract):
    id: Symbol
    statistic: Literal[
        "ac",
        "hp_max",
        "speed",
        "ability",
        "skill",
        "save",
        "attack",
        "spell_dc",
        "proficiency",
    ]
    selector: str | Reference | None = None
    operation: Literal[
        "base_formula",
        "add",
        "multiply",
        "minimum",
        "maximum",
        "proficiency",
        "expertise",
    ]
    value: Expression
    conditions: list[Expression] = Field(default_factory=list)
    depends_on: list[Symbol] = Field(default_factory=list)
    evaluation: Literal["live", "snapshot_on_grant"] = "live"


class WeaponSelector(Contract):
    category: Literal[
        "any", "ranged_weapon", "melee_weapon", "unarmed", "light_extra"
    ] = "any"
    ranged_attack: bool | None = None
    properties: list[Identifier] = Field(default_factory=list)
    hands: Literal["any", "one", "two", "empty"] = "any"
    no_other_weapon: bool = False


class KnightCastingRow(Contract):
    level: Annotated[int, Field(ge=1, le=20)]
    cantrips: Annotated[int, Field(ge=0, le=3)]
    prepared: Annotated[int, Field(ge=0, le=13)]
    slots: Annotated[list[Annotated[int, Field(ge=0, le=4)]], Field(min_length=4, max_length=4)]


class KnightSpellcasting(Contract):
    ability: Literal["int"]
    spell_list: Literal["wizard"]
    cantrip_replacements_per_level: Literal[1]
    prepared_replacements_per_level: Literal[1]
    restore_slots: Literal["long_rest"]
    progression: Annotated[list[KnightCastingRow], Field(min_length=20, max_length=20)]

    @model_validator(mode="after")
    def levels(self):
        if [r.level for r in self.progression] != list(range(1, 21)):
            raise ValueError("Spellcasting progression must cover levels 1–20 in order")
        return self


class EldritchKnight(Mechanic):
    """Weapon bond and spell-independent EK feature adapters."""

    kind: Literal["eldritch_knight"]
    operation: Literal[
        "training",
        "spellcasting",
        "bond_weapon",
        "summon_weapon",
        "war_magic",
        "improved_war_magic",
        "eldritch_strike",
        "grant_charge",
        "arcane_charge",
    ]
    spellcasting: KnightSpellcasting | None = None

    @model_validator(mode="after")
    def casting_policy(self):
        if (self.operation == "spellcasting") != (self.spellcasting is not None):
            raise ValueError("Spellcasting operation requires its progression policy")
        return self


class BattleManeuver(Mechanic):
    """Battle Master catalogue and shared superiority-die execution policy."""

    kind: Literal["battle_maneuver"]
    operation: Literal[
        "training", "maneuver", "know_your_enemy", "reset_know_your_enemy"
    ]
    maneuver: Identifier | None = None
    dice_sides: Expression | None = None
    relentless: bool = False
    student_of_war: bool = False
    pool: Identifier = "battle.superiority"


class PsionicPower(Mechanic):
    """Typed psionic operations, backed by server resources and geometry."""

    kind: Literal["psionic_power"]
    operation: Literal[
        "training",
        "protective_field",
        "psionic_strike",
        "telekinetic_thrust",
        "telekinetic_movement",
        "psi_powered_leap",
        "fly_move",
        "guarded_mind",
        "bulwark_of_force",
        "telekinetic_master",
        "telekinetic_control",
        "telekinetic_attack",
        "reset",
    ]
    pool: Identifier = "psi.energy"
    dice_sides: Expression | None = None
    psychic_resistance: bool = False
    always_prepared: list[Identifier] = Field(default_factory=list)
    recharge_id: Identifier | None = None
    range_ft: Positive = 30
    duration_rounds: Positive = 10


class MartialTraining(Mechanic):
    """Permanent attack-action and mastery policies; never additive attack budgets."""

    kind: Literal["martial_training"]
    attack_count: Expression | None = None
    mastery_limit: Expression | None = None
    mastery_replacements: list[Literal["push", "sap", "slow"]] = Field(
        default_factory=list
    )
    miss_advantage: bool = False
    weapon_critical_threshold: Annotated[int, Field(ge=2, le=20)] = 20
    initiative_advantage: bool = False
    strength_athletics_advantage: bool = False
    additional_fighting_styles: Annotated[int, Field(ge=0, le=10)] = 0
    turn_start_inspiration: bool = False
    death_save_advantage: bool = False
    death_save_restore_threshold: Annotated[int, Field(ge=2, le=20)] = 20
    bloodied_turn_start_healing: Expression | None = None


class CombatStyle(Mechanic):
    kind: Literal["combat_style"]
    selector: WeaponSelector
    attack_bonus: Expression | None = None
    damage_bonus: Expression | None = None
    damage_die_floor: Annotated[int, Field(ge=0, le=20)] = 0
    add_light_ability: bool = False
    unarmed_die: Literal[0, 4, 6, 8, 10, 12] = 0
    empty_hands_die: Literal[0, 4, 6, 8, 10, 12] = 0
    reaction: Literal["protection", "interception"] | None = None
    reaction_range_ft: Positive = 5
    reaction_requires: Literal["shield", "shield_or_weapon"] = "shield"
    reduction_sides: Literal[4, 6, 8, 10, 12, 20] = 10
    reduction_bonus: Expression | None = None


class DerivedStatistics(Mechanic):
    kind: Literal["derived_statistics"]
    nodes: Annotated[list[DerivedNode], Field(min_length=1)]
    base_formula_conflict: Literal["controller_choice", "highest_eligible"]
    recompute_on: Annotated[
        list[Literal["level", "ability", "equipment", "grant", "form", "effect"]],
        Field(min_length=1),
    ]
    source_ledger: Literal[True] = True
    recompute_heals: Literal[False] = False


class DecisionWindow(Mechanic):
    kind: Literal["decision_windows"]
    authority: Literal["owner", "target_controller", "gm", "eligible_controllers"]
    information: Literal[
        "before_roll", "after_roll_before_result", "after_result", "public_event"
    ]
    ordering: Literal["priority_then_active_controller", "active_controller_choice"]
    resolution: Literal["last_in_first_out", "ordered_queue"]
    choices: Annotated[list[Symbol], Field(min_length=2)]
    decline: Symbol
    resume_program: Symbol
    on_disconnect: Literal["wait", "authorized_handoff"] = "wait"
    on_stale: Literal["revalidate_and_reoffer", "cancel_release"] = (
        "revalidate_and_reoffer"
    )
    timeout: Literal["wait", "decline"] = "wait"
    reserve_costs: Literal[True] = True
    persist_rolls: Literal[True] = True


DAMAGE_STAGES = (
    "roll",
    "critical_dice",
    "flat_bonus",
    "save_result",
    "immunity",
    "resistance",
    "vulnerability",
    "reduction",
    "ward",
    "temporary_hp",
    "hp",
    "concentration",
    "death",
    "after_damage",
)


class DamagePipeline(Mechanic):
    kind: Literal["damage_pipeline"]
    stages: Annotated[
        list[
            Literal[
                "roll",
                "critical_dice",
                "flat_bonus",
                "save_result",
                "immunity",
                "resistance",
                "vulnerability",
                "reduction",
                "ward",
                "temporary_hp",
                "hp",
                "concentration",
                "death",
                "after_damage",
            ]
        ],
        Field(min_length=14, max_length=14),
    ]
    rounding: Literal["floor_at_each_division"]
    resistance_stacks: Literal[False] = False
    vulnerability_stacks: Literal[False] = False
    concentration_basis: Literal["after_ward_before_temporary_hp"] = (
        "after_ward_before_temporary_hp"
    )
    concentration_at_zero_hp: Literal["end_without_save"] = "end_without_save"
    zero_hp_damage_events: Literal["only_unabsorbed_damage"] = "only_unabsorbed_damage"

    @model_validator(mode="after")
    def order(self):
        if len(set(self.stages)) != 14:
            raise ValueError("Damage stages must appear exactly once")
        # Reduction placement is a rule-specific choice. Wards always follow resistance.
        fixed = [s for s in DAMAGE_STAGES if s != "reduction"]
        if [s for s in self.stages if s != "reduction"] != fixed:
            raise ValueError("Invalid damage stage ordering")
        if self.stages.index("reduction") >= self.stages.index("temporary_hp"):
            raise ValueError("Reduction must precede temporary HP")
        return self


class AttackReplacement(Contract):
    id: Symbol
    consume_attacks: Positive
    effect: Literal["cast_cantrip", "cast_spell", "grapple", "shove", "program"]
    program: Symbol
    spell_max_level: Annotated[int, Field(ge=0, le=9)] | None = None
    conditions: list[Expression] = Field(default_factory=list)


class DiceTrade(Contract):
    id: Symbol
    pool_reference: Reference
    amount: Expression
    sides: Literal[4, 6, 8, 10, 12, 20, 100]
    program: Symbol
    spend_at: Literal["before_damage_roll"] = "before_damage_roll"
    effect_at: Literal["after_damage"] = "after_damage"


class AttackSequence(Mechanic):
    kind: Literal["attack_replacement"]
    attack_count: Expression
    replacements: list[AttackReplacement] = Field(default_factory=list)
    dice_trades: list[DiceTrade] = Field(default_factory=list)
    scope: Literal["attack_action", "bonus_attack", "reaction_attack"]
    shared_action_id: Literal[True] = True
    damage_dice_payment: bool = False


class ActionRestriction(Mechanic):
    kind: Literal["action_restrictions"]
    budget: Literal["action", "bonus", "reaction", "attack", "movement"]
    amount: Expression
    allowed_tags: Annotated[list[Identifier], Field(min_length=1)]
    forbidden_tags: list[Identifier] = Field(default_factory=list)
    expires: Literal["owner_turn_end", "turn_end"]
    limit: Limit
    substitution_preserves_restrictions: Literal[True] = True


class CastOverride(Contract):
    action: Literal["action", "bonus", "reaction", "as_part_of_parent"] | None = None
    spend_slot: bool = True
    ignore_material: bool = False
    ignore_verbal: bool = False
    ignore_somatic: bool = False
    range_multiplier: Expression | None = None
    target_count_bonus: Expression | None = None
    duration_multiplier: Expression | None = None
    damage_type: Identifier | None = None
    origin_actor: Reference | None = None


class CastingSource(Mechanic):
    kind: Literal["spellcasting_scaling"]
    authorization: Literal[
        "prepared", "known", "spellbook", "always_prepared", "feature_list", "item"
    ]
    spell_ids: list[Identifier] = Field(default_factory=list)
    classes: list[Identifier] = Field(default_factory=list)
    minimum_level: Annotated[int, Field(ge=0, le=9)] = 0
    maximum_level: Annotated[int, Field(ge=0, le=9)]
    forbidden_casting_times: list[
        Literal["action", "bonus", "reaction", "minute", "hour"]
    ] = Field(default_factory=list)
    ability: Ability
    cantrip_scaling: Literal["character_level", "class_level", "none"]
    slot_pool: Identifier | None = None
    overrides: CastOverride
    metamagic_group: Identifier | None = None
    max_modifications: Nonnegative = 0
    counts_actual_slot_spend: Literal[True] = True


class MaterialRequirement(Contract):
    id: Symbol
    tags: Annotated[list[Identifier], Field(min_length=1)]
    quantity: Positive
    minimum_value_cp_each: Nonnegative = 0
    consumed: bool = False
    allow_focus: bool = False

    @model_validator(mode="after")
    def focus(self):
        if self.allow_focus and (self.minimum_value_cp_each or self.consumed):
            raise ValueError("Focus cannot replace costly or consumed materials")
        return self


class Materials(Mechanic):
    kind: Literal["material_casting"]
    verbal: bool
    somatic: bool
    free_hand: Literal[
        "required", "focus_hand_allowed", "feature_exception", "not_required"
    ]
    requirements: list[MaterialRequirement] = Field(default_factory=list)
    hand_exception_conditions: list[Expression] = Field(default_factory=list)
    consume_at: Literal["attempt", "cast_complete"]
    inventory_owner: Literal["caster", "authorized_supplier"]
    failure_releases_reservation: bool


class CostReference(Contract):
    program: Symbol
    cost: Symbol


class Phase(Contract):
    id: Symbol
    duration_seconds: Expression | None = None
    maintain_action: Literal["action", "bonus", "none"] = "none"
    concentration: bool = False
    commit_costs: list[CostReference] = Field(default_factory=list)
    enter_program: Symbol | None = None


class Transition(Contract):
    source: Symbol
    event: Literal[
        "duration_elapsed",
        "trigger_observed",
        "controller_release",
        "interrupted",
        "cancelled",
        "concentration_lost",
        "turn_deadline",
    ]
    destination: Symbol
    cost_policy: Literal[
        "keep_committed_release_reserved", "commit_reserved", "release_reserved"
    ]
    program: Symbol | None = None
    conditions: list[Expression] = Field(default_factory=list)


class Workflow(Mechanic):
    kind: Literal["long_workflows"]
    phases: Annotated[list[Phase], Field(min_length=2)]
    start: Symbol
    terminals: Annotated[list[Symbol], Field(min_length=1)]
    transitions: Annotated[list[Transition], Field(min_length=1)]
    held_spell: bool = False
    release_cost: Literal["reaction", "none"] = "none"
    deadline: Literal["owner_next_turn_start", "elapsed_time", "none"] = "none"
    restart_on_interrupt: bool = False
    persist_progress: Literal[True] = True
    trigger_authority: Literal["server_event", "gm_observed"] = "server_event"
    observed_condition: Expression | None = None


class ControlStage(Contract):
    potency: Nonnegative = 0
    granted_conditions: Annotated[list[Identifier], Field(min_length=1, max_length=15)]
    speed_zero: bool = False
    prevent_self_stand: bool = False
    end_turn_save: bool = False
    end_turn_save_requires_no_sight_to_source: bool = False
    next_stage_on_failure: Annotated[int, Field(ge=0, le=9)] | None = None


class ControlProfile(Contract):
    """One recipient's grouped conditions, saves and ways to end an effect."""

    save_ability: Ability
    save_dc: Expression
    auto_success_if: list[Literal["does_not_sleep", "exhaustion_immunity"]] = Field(default_factory=list)
    stages: Annotated[list[ControlStage], Field(min_length=1, max_length=10)]
    required_condition: Identifier | None = None
    damage_response: Literal["none", "end", "save"] = "none"
    damage_save_advantage: bool = False
    initial_save_advantage_if_hostile: bool = False
    damage_source: Literal["any", "caster_or_allies"] = "any"
    rouse_range_ft: Positive | None = None
    behavior: Literal["none", "uncontrolled_laughter"] = "none"

    @model_validator(mode="after")
    def stages_valid(self):
        from .dnd_catalog import CONDITIONS

        for stage in self.stages:
            if stage.end_turn_save_requires_no_sight_to_source and not stage.end_turn_save:
                raise ValueError("Conditional end-turn save requires an end-turn save")
            if len(set(stage.granted_conditions)) != len(stage.granted_conditions) or not set(stage.granted_conditions) <= set(CONDITIONS):
                raise ValueError("Control stages require distinct standard conditions")
            if stage.next_stage_on_failure is not None and (
                not stage.end_turn_save or stage.next_stage_on_failure >= len(self.stages)
            ):
                raise ValueError("Control transition needs a save and an existing stage")
            if self.required_condition and self.required_condition not in stage.granted_conditions:
                raise ValueError("Required control condition must belong to every stage")
        if self.damage_save_advantage and self.damage_response != "save":
            raise ValueError("Damage save advantage requires a damage save")
        return self


class DecoyDefense(Contract):
    initial_count: Annotated[int, Field(ge=1, le=20)]
    die_sides: Literal[4, 6, 8, 10, 12, 20]
    intercept_at_least: Annotated[int, Field(ge=1, le=20)]
    bypass_senses: list[Literal["blindsight", "truesight"]] = Field(default_factory=list)

    @model_validator(mode="after")
    def threshold(self):
        if self.intercept_at_least > self.die_sides:
            raise ValueError("Decoy threshold exceeds its die size")
        return self


class LightEmission(Contract):
    bright_ft: Nonnegative
    dim_ft: Nonnegative

    @model_validator(mode="after")
    def radius(self):
        if self.bright_ft + self.dim_ft <= 0:
            raise ValueError("Light emission requires a positive radius")
        return self


class OngoingResistance(Contract):
    damage_types: Annotated[list[Literal["acid", "bludgeoning", "cold", "fire", "force", "lightning", "necrotic", "piercing", "poison", "psychic", "radiant", "slashing", "thunder"]], Field(min_length=1)]
    conditions: list[Expression] = Field(default_factory=list)


class OngoingTestModifier(Contract):
    kinds: Annotated[list[Literal["attack", "save", "check"]], Field(min_length=1)]
    abilities: list[Ability] = Field(default_factory=list)
    mode: Literal["advantage", "disadvantage"]
    uses: Positive | None = None
    against_source: bool = False

    @model_validator(mode="after")
    def unique_selectors(self):
        if len(set(self.kinds)) != len(self.kinds) or len(set(self.abilities)) != len(self.abilities):
            raise ValueError("Test modifier selectors must be unique")
        return self


class DamageRollPenalty(Contract):
    count: Annotated[int, Field(ge=1, le=10)] = 1
    sides: Literal[4, 6, 8, 10, 12]


class OngoingEffect(Mechanic):
    """A cast-owned recipient and callbacks, independent of map geometry."""

    kind: Literal["ongoing_effects"]
    source_definition_id: Identifier
    duration: Duration
    turn_subject: Literal["owner", "target"] = "target"
    continuation_action: Identifier | None = None
    continuation_program: Symbol | None = None
    continuation_parameters: list[Symbol] = Field(default_factory=list)
    required_zone_id: Identifier | None = None
    subsequent_turns_only: bool = True
    maximum_distance_ft: Positive | None = None
    requires_line_of_effect: bool = False
    outside_combat_timeout: Literal["expire", "resolve_ended_callback"] = "expire"
    control: ControlProfile | None = None
    decoys: DecoyDefense | None = None
    light: LightEmission | None = None
    resistances: list[OngoingResistance] = Field(default_factory=list)
    test_modifiers: list[OngoingTestModifier] = Field(default_factory=list)
    test_stacking_group: Identifier | None = None
    damage_roll_penalty: DamageRollPenalty | None = None
    melee_hit_range_ft: Positive | None = None
    somatic_failure_percent: Annotated[int, Field(ge=0, le=100)] = 0
    end_callback_on_removal: bool = False
    flight_speed_ft: Positive | None = None

    @model_validator(mode="after")
    def continuation(self):
        if self.end_callback_on_removal and not any(cb.event == "ended" for cb in self.callbacks):
            raise ValueError("Removal callbacks require an ended program")
        if (self.melee_hit_range_ft is not None) != any(cb.event == "melee_hit_received" for cb in self.callbacks):
            raise ValueError("Melee hit callbacks require an explicit trigger range")
        if self.decoys and (self.control or self.continuation_action or self.callbacks or self.duration.repeat_save):
            raise ValueError("Decoy defense owns its interception lifecycle")
        if self.control and (self.continuation_action or self.callbacks or self.duration.repeat_save):
            raise ValueError("Grouped control owns its callbacks and repeated saves")
        if (self.continuation_action is None) != (self.continuation_program is None):
            raise ValueError("Ongoing continuation needs an action and program")
        if self.continuation_parameters and not self.continuation_action:
            raise ValueError("Continuation parameters need a continuation action")
        if len(set(self.continuation_parameters)) != len(self.continuation_parameters):
            raise ValueError("Continuation parameters must be unique")
        if self.duration.kind == "instant":
            raise ValueError("Ongoing effects need a duration")
        if self.outside_combat_timeout == "resolve_ended_callback" and (
            self.duration.kind != "rounds" or self.duration.concentration
            or not any(cb.event == "ended" for cb in self.callbacks)
        ):
            raise ValueError("Timed resolution requires a non-concentration round effect and an ended callback")
        return self


class ZoneEscape(Contract):
    action_id: Identifier
    condition: Literal["restrained"]
    ability: Ability
    skill: Literal["athletics", "acrobatics"] | None = None
    dc: Expression


class Zone(Mechanic):
    kind: Literal["persistent_zones"]
    source_definition_id: Identifier | None = None
    geometry: Area
    anchor: Literal["fixed", "owner", "target"]
    duration: Duration
    affects: Annotated[
        list[Literal["creature", "object", "terrain"]], Field(min_length=1)
    ]
    predicates: list[Expression] = Field(default_factory=list)
    movement: Literal["normal", "difficult", "blocked"]
    sight: Literal["normal", "obscured", "heavily_obscured", "magical_darkness", "blocked"]
    light: LightEmission | None = None
    boundary_crossings: Literal["continuous_path_intersections"] = (
        "continuous_path_intersections"
    )
    elevation: Literal["three_dimensional"] = "three_dimensional"
    forced_entry_counts: bool = True
    relocation_range_ft: Positive | None = None
    requires_unoccupied_ground: bool = False
    surface_depth_ft: Positive | None = None
    escape: ZoneEscape | None = None
    dispersed_by_strong_wind: bool = False
    release_bound_conditions_on_leave: bool = True

    @model_validator(mode="after")
    def surface(self):
        if self.surface_depth_ft is not None and (self.geometry.shape != "cube" or self.anchor != "fixed"):
            raise ValueError("Surface layers require a fixed cube footprint")
        return self


class EntityControl(Contract):
    controller: Literal["owner", "gm", "party_delegate"]
    initiative: Literal["independent", "owner_turn_after", "shared_roll"]
    command_cost: Literal["action", "bonus", "free", "none"]
    uncommanded: Literal["dodge", "defend_self", "gm_decides", "continue_last_order"]
    command_range_ft: Expression | None = None
    command_requires_sight: bool = False
    forbidden_action_tags: list[Identifier] = Field(default_factory=list)


class EntityScaling(Contract):
    statistic: Literal[
        "ac", "hp_max", "attack", "save_dc", "damage_bonus", "proficiency", "count"
    ]
    value: Expression


class Entity(Mechanic):
    kind: Literal["summoned_entities"]
    catalogue_ids: Annotated[list[Identifier], Field(min_length=1)]
    maximum_count: Expression
    placement_range_ft: Expression | None = None
    initial_conditions: list[Identifier] = Field(default_factory=list)
    creature_type_override: Literal["celestial", "fey", "fiend"] | Reference | None = None
    scaling: list[EntityScaling] = Field(default_factory=list)
    control: EntityControl
    duration: Duration
    on_replaced: Literal["dismiss_previous", "reject_new", "allow_within_limit"]
    on_owner_incapacitated: Literal["remain", "dismiss", "gm_controls"]
    at_zero_hp: Literal["corpse", "disappear"] = "corpse"
    cleanup_inventory: Literal["dismiss_conjured_keep_external"] = (
        "dismiss_conjured_keep_external"
    )


class Form(Mechanic):
    kind: Literal["transformation"]
    catalogue_ids: Annotated[list[Identifier], Field(min_length=1)]
    retain: Annotated[
        list[
            Literal[
                "identity",
                "mental_abilities",
                "hp",
                "saves",
                "skills",
                "features",
                "concentration",
                "hit_dice",
                "creature_type",
                "languages",
                "feats",
                "proficiency",
            ]
        ],
        Field(min_length=1),
    ]
    replace: Annotated[
        list[
            Literal[
                "size",
                "movement",
                "physical_abilities",
                "ac",
                "senses",
                "attacks",
                "creature_type",
            ]
        ],
        Field(min_length=1),
    ]
    hp_model: Literal["preserve", "temporary_buffer", "replacement_pool"]
    temporary_hp: Expression | None = None
    overflow: Literal["apply_to_original", "discard", "not_applicable"]
    end_on_buffer_depleted: bool
    equipment: Literal["merge_drop_or_wear_choice", "merge", "drop", "retain"]
    proficiency_merge: Literal["own", "form", "higher_own_or_form"]
    eligibility: list[Expression] = Field(default_factory=list)
    speech: Literal["form_capability", "retain"]
    casting_exception_conditions: list[Expression] = Field(default_factory=list)
    casting_ignores: list[Literal["verbal", "somatic", "material"]] = Field(
        default_factory=list
    )
    casting: Literal["prohibited", "retain", "feature_exception"]
    end_when: Annotated[
        list[
            Literal[
                "duration",
                "incapacitated",
                "dead",
                "concentration_lost",
                "dismissed",
                "buffer_depleted",
            ]
        ],
        Field(min_length=1),
    ]
    duration: Duration

    @model_validator(mode="after")
    def hp(self):
        if set(self.retain) & set(self.replace):
            raise ValueError("Form cannot retain and replace the same statistic")
        if self.hp_model == "temporary_buffer" and self.temporary_hp is None:
            raise ValueError("Temporary-buffer forms require an HP formula")
        if self.hp_model != "temporary_buffer" and self.temporary_hp is not None:
            raise ValueError("Temporary HP belongs to a temporary-buffer form")
        if self.hp_model == "preserve" and self.overflow != "not_applicable":
            raise ValueError("Preserved HP has no overflow pool")
        if self.end_on_buffer_depleted != ("buffer_depleted" in self.end_when):
            raise ValueError("Form buffer end conditions disagree")
        return self


class Sense(Contract):
    kind: Literal[
        "normal",
        "darkvision",
                "see_invisible",
        "magic",
        "blindsight",
        "truesight",
        "tremorsense",
        "hearing",
        "telepathy",
    ]
    range_ft: Expression
    blocked_by: list[
        Literal["total_cover", "silence", "deafness", "blindness", "opaque_surface"]
    ] = Field(default_factory=list)


class Perception(Mechanic):
    kind: Literal["perception_knowledge"]
    senses: Annotated[list[Sense], Field(min_length=1)]
    tracks: Annotated[
        list[
            Literal[
                "visible", "audible", "located", "known_identity", "illusion_belief"
            ]
        ],
        Field(min_length=1),
    ]
    audience: Literal["observer_controller", "owner", "gm", "public"]
    invisibility: Literal["separate_from_location"] = "separate_from_location"
    illusion_check_program: Symbol | None = None
    shared_knowledge: Literal["explicit_transfer_only"] = "explicit_transfer_only"


class WorldObject(Mechanic):
    kind: Literal["objects_inventory"]
    catalogue_id: Identifier | None = None
    object_kind: Literal[
        "item", "obstacle", "structure", "lock", "container", "flammable"
    ]
    operations: Annotated[
        list[
            Literal[
                "create",
                "destroy",
                "unlock",
                "lock",
                "ignite",
                "transfer",
                "equip",
                "drop",
            ]
        ],
        Field(min_length=1),
    ]
    quantity: Expression
    maximum_volume_cubic_ft: Expression | None = None
    ownership: Literal["owner", "target", "unowned", "preserve"]
    trade: Literal["forbidden", "catalogue_price", "gm_review"]
    duration: Duration
    expiration: Literal["remove_conjured_only", "remain", "restore_original"]
    value_authority: Literal["verified_catalogue"] = "verified_catalogue"


class Space(Mechanic):
    kind: Literal["topology_planes"]
    travel: Literal["teleport", "banish", "plane_shift", "create_space"]
    destination: Literal[
        "visible_point", "known_location", "native_plane", "new_space", "anchor"
    ]
    same_plane_only: bool
    range_ft: Expression | None = None
    occupied: Literal["reject", "nearest_valid", "source_rule_table"]
    unknown_destination: Literal["reject", "gm_location_choice", "mishap_table"]
    mishap_table: Identifier | None = None
    return_anchor: Literal["none", "original_position", "nearest_valid_original"]
    return_on: list[Literal["duration", "effect_end", "concentration_end"]] = Field(
        default_factory=list
    )
    traverses_intermediate_space: Literal[False] = False
    provokes_opportunity: Literal[False] = False


class EffectDependency(Contract):
    relationship: Literal[
        "parent_cast",
        "source_actor",
        "target_actor",
        "concentration",
        "distance",
        "equipment",
        "form",
        "condition",
    ]
    on_invalid: Literal["end", "suppress", "repeat_save"]
    predicate: Expression | None = None


class Dependencies(Mechanic):
    kind: Literal["effect_dependencies"]
    links: Annotated[list[EffectDependency], Field(min_length=1)]
    repeat_save: Literal[
        "none", "target_turn_start", "target_turn_end", "source_turn_end"
    ]
    save_ability: Ability | None = None
    save_dc: Expression | None = None
    success: Literal["end", "reduce_stage", "no_change"] = "end"
    cleanup: Literal["source_owned_instances_only"] = "source_owned_instances_only"


class Dispel(Mechanic):
    kind: Literal["dispel_suppression"]
    operation: Literal[
        "end_effect", "suppress_effect", "interrupt_cast", "resume_effect"
    ]
    eligibility: list[Expression] = Field(default_factory=list)
    spell_level: Expression | None = None
    check_program: Symbol | None = None
    check_required_if: Expression | None = None
    suppressed_clock: Literal["continues", "pauses"] = "continues"
    slot_on_interrupt: Literal["keep_spent", "refund_to_caster"] = "keep_spent"
    action_on_interrupt: Literal["keep_spent"] = "keep_spent"
    preserves_instance: bool

    @model_validator(mode="after")
    def preserve(self):
        if (
            self.operation in {"suppress_effect", "resume_effect"}
            and not self.preserves_instance
        ):
            raise ValueError("Suppression must preserve effect identity")
        return self


class Token(Mechanic):
    kind: Literal["stored_rolls"]
    value_kind: Literal["rolled_result", "die_to_roll", "marker"]
    dice_count: Expression | None = None
    dice_sides: Expression | None = None
    capacity: Expression
    per_holder_maximum: Positive
    transferable: bool
    visibility: Literal["holder", "grantor_and_holder", "gm", "public"]
    duration: Duration
    consume_at: Literal["offer", "accepted_use", "roll"] = "accepted_use"
    conflict: Literal["reject", "replace", "controller_choice"]
    quota: Limit | None = None
    snapshot_die_at_grant: Literal[True] = True


class TableRow(Contract):
    id: Symbol
    low: Positive
    high: Positive
    program: Symbol
    exclude_on_reroll: bool = False


class RandomTable(Mechanic):
    kind: Literal["random_tables"]
    dice_count: Positive
    dice_sides: Literal[4, 6, 8, 10, 12, 20, 100]
    rows: Annotated[list[TableRow], Field(min_length=1, max_length=1000)]
    unmatched: Literal["reject"] = "reject"
    max_redraws: Annotated[int, Field(ge=0, le=100)] = 10
    maximum_nesting: Annotated[int, Field(ge=1, le=16)] = 4
    randomness: Literal["server_logged"] = "server_logged"


class DeathRestoration(Mechanic):
    kind: Literal["death_restoration"]
    maximum_dead_seconds: Positive | None = None
    body: Literal["present", "part_sufficient", "recreated", "not_required"]
    willing_soul: bool
    excludes_old_age: bool
    requires_free_soul: bool = True
    restore_hp: Expression
    remove_conditions: list[Identifier] = Field(default_factory=list)
    restore_maximum_hp: bool = False
    penalty_program: Symbol | None = None
    ordinary_healing_revives: Literal[False] = False


class ConversionRecipe(Contract):
    id: Symbol
    input_pool: Identifier
    output_pool: Identifier
    input_amount: Expression
    output_amount: Expression
    input_rank: Expression | None = None
    output_rank: Expression | None = None
    conditions: list[Expression] = Field(default_factory=list)
    output_expiry: Literal["normal_pool", "long_rest"] = "normal_pool"


class Conversion(Mechanic):
    kind: Literal["resource_conversion"]
    recipes: Annotated[list[ConversionRecipe], Field(min_length=1)]
    selected_recipe_parameter: Symbol
    clamp_output: Literal[False] = False
    overflow: Literal["reject"] = "reject"
    atomic_exchange: Literal[True] = True


class Advancement(Contract):
    class_id: Identifier
    at_level: Annotated[int, Field(ge=1, le=20)]
    definition_ids: Annotated[list[Identifier], Field(min_length=1)]
    choose_count: Nonnegative | None = None


class Growth(Mechanic):
    kind: Literal["growth_retraining"]
    grants: Annotated[list[Advancement], Field(min_length=1)]
    retrain_at: list[Literal["class_level", "long_rest"]] = Field(default_factory=list)
    retrain_count: Nonnegative = 0
    source_scoped_revocation: Literal[True] = True
    confirm_before_play: Literal[True] = True
    preserves_spent_resources: Literal[True] = True
    recalculation_heals: Literal[False] = False
    multiclass_slots: Literal[
        "separate_pact_and_combined_caster", "single_class_only"
    ] = "single_class_only"
    caster_rounding: Literal["per_class_rules"] = "per_class_rules"


class RulingOutcome(Contract):
    id: Symbol
    label: str
    program: Symbol


class Narrative(Mechanic):
    kind: Literal["narrative_adjudication"]
    authority: Literal["gm", "target_controller"]
    question: str
    inputs: list[Reference] = Field(default_factory=list)
    outcomes: Annotated[list[RulingOutcome], Field(min_length=1)]
    private_to: Literal["owner", "target_controller", "gm", "public"]
    on_uncertain: Literal["ask_for_clarification"] = "ask_for_clarification"
    on_disconnect: Literal["wait"] = "wait"
    arbitrary_state_patch: Literal[False] = False


class EnvironmentRule(Contract):
    id: Symbol
    kind: Literal[
        "breathing", "food", "water", "weather", "falling", "travel", "rest", "light"
    ]
    threshold_seconds: Expression | None = None
    conditions: list[Expression] = Field(default_factory=list)
    program: Symbol


class Exploration(Mechanic):
    kind: Literal["exploration_environment"]
    world_clock: Literal["monotonic_seconds"]
    seconds_per_round: Literal[6] = 6
    rules: Annotated[list[EnvironmentRule], Field(min_length=1)]
    calendar: Literal["campaign_calendar"] = "campaign_calendar"
    allow_time_rewind: Literal[False] = False
    combat_and_world_share_clock: Literal[True] = True


class ExternalReference(Contract):
    id: Identifier
    kind: Literal["statblock", "item", "spell", "definition", "location"]
    sources: Annotated[list[Source], Field(min_length=1)]
    content_id: Identifier
    resolution: Literal["unresolved", "catalogue_verified"] = "unresolved"


class ExternalCatalogue(Mechanic):
    kind: Literal["external_statblocks"]
    entries: Annotated[list[ExternalReference], Field(min_length=1)]
    unresolved_policy: Literal["block_execution"] = "block_execution"
    require_matching_edition: Literal[True] = True


Mechanism = Annotated[
    Union[
        DerivedStatistics,
        CombatStyle,
        MartialTraining,
        PsionicPower,
        BattleManeuver,
        EldritchKnight,
        DecisionWindow,
        DamagePipeline,
        AttackSequence,
        ActionRestriction,
        CastingSource,
        Materials,
        Workflow,
        OngoingEffect,
        Zone,
        Entity,
        Form,
        Perception,
        WorldObject,
        Space,
        Dependencies,
        Dispel,
        Token,
        RandomTable,
        DeathRestoration,
        Conversion,
        Growth,
        Narrative,
        Exploration,
        ExternalCatalogue,
    ],
    Field(discriminator="kind"),
]
MECHANISM_MODELS = {
    model.model_fields["kind"].annotation.__args__[0]: model
    for model in (
        DerivedStatistics,
        CombatStyle,
        MartialTraining,
        PsionicPower,
        BattleManeuver,
        EldritchKnight,
        DecisionWindow,
        DamagePipeline,
        AttackSequence,
        ActionRestriction,
        CastingSource,
        Materials,
        Workflow,
        OngoingEffect,
        Zone,
        Entity,
        Form,
        Perception,
        WorldObject,
        Space,
        Dependencies,
        Dispel,
        Token,
        RandomTable,
        DeathRestoration,
        Conversion,
        Growth,
        Narrative,
        Exploration,
        ExternalCatalogue,
    )
}
