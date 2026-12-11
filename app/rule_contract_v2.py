"""Rule-pack 0.2 authoring contract. Typed subsystem models, never a live interpreter."""

from __future__ import annotations
from typing import Annotated, Literal, Union
from pydantic import Field, model_validator, BaseModel
from . import rule_contract as v1
from . import rule_mechanics as m

VERSION = "0.2.0"


class MechanicStep(v1.Contract):
    id: v1.Symbol
    spec_id: v1.Identifier


class UseEldritchKnight(MechanicStep):
    type: Literal["eldritch_knight"]


class UseBattleManeuver(MechanicStep):
    type: Literal["battle_maneuver"]


class UsePsionicPower(MechanicStep):
    type: Literal["psionic_power"]


class ApplyMartialTraining(MechanicStep):
    type: Literal["apply_martial_training"]


class ApplyCombatStyle(MechanicStep):
    type: Literal["apply_combat_style"]


class ApplyDerived(MechanicStep):
    subject: Literal["actor", "target"] = "actor"
    type: Literal["apply_derived"]


class OngoingOperation(MechanicStep):
    type: Literal["ongoing_effect"]
    operation: Literal["install", "continue"]
    subject: Literal["actor", "target"] = "target"


class RouseControl(v1.Contract):
    id: v1.Symbol
    type: Literal["rouse_control"]


class OpenWindow(MechanicStep):
    type: Literal["open_window"]
    event_reference: v1.Reference


class DamagePart(v1.Contract):
    damage_type: Literal[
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
    ]
    amount: v1.Expression
    tags: list[v1.Identifier] = Field(default_factory=list)


class ApplyDamage(MechanicStep):
    type: Literal["apply_damage"]
    parts: Annotated[list[DamagePart], Field(min_length=1)]


class ReplaceAttack(MechanicStep):
    type: Literal["replace_attack"]
    replacement: v1.Symbol
    sequence_reference: v1.Reference


class TradeDamageDice(MechanicStep):
    type: Literal["trade_damage_dice"]
    trade_id: v1.Symbol
    sequence_reference: v1.Reference


class RestrictedBudget(MechanicStep):
    type: Literal["grant_restricted_budget"]
    subject: Literal["actor", "target"] = "actor"


class CastFromSource(MechanicStep):
    type: Literal["cast_from_source"]
    spell: v1.Identifier | v1.Reference
    rank: v1.Expression


class ConsumeComponents(MechanicStep):
    type: Literal["consume_components"]


class PreventFall(v1.Contract):
    id: v1.Symbol
    type: Literal["prevent_fall"]


class Blink(v1.Contract):
    id: v1.Symbol
    type: Literal["blink"]


class StartWorkflow(MechanicStep):
    type: Literal["start_workflow"]


class CreateZone(MechanicStep):
    type: Literal["create_zone"]
    point_parameter: v1.Symbol | None = None


class RelocateZone(MechanicStep):
    type: Literal["relocate_zone"]
    point_parameter: v1.Symbol


class EscapeZone(MechanicStep):
    type: Literal["escape_zone"]


class ConditionStep(v1.ConditionStep):
    bound_zone: v1.Reference | None = None
    ends_on: list[Literal["attack_roll", "damage_dealt", "spell_cast"]] = Field(default_factory=list)

    @model_validator(mode="after")
    def zone_binding(self):
        if self.bound_zone is not None and self.operation != "add":
            raise ValueError("Only added conditions can be bound to zones")
        if self.ends_on and self.operation != "add":
            raise ValueError("Only added conditions can end on recipient activity")
        if len(set(self.ends_on)) != len(self.ends_on):
            raise ValueError("Condition ending activities must be unique")
        return self


class SpawnEntity(MechanicStep):
    type: Literal["spawn_entity"]
    template_id: v1.Identifier | v1.Reference
    point_parameter: v1.Symbol


class Transform(MechanicStep):
    subject: Literal["actor", "target"] = "actor"
    type: Literal["transform"]
    template_id: v1.Identifier | v1.Reference


class ApplyPerception(MechanicStep):
    subject: Literal["actor", "target"] = "actor"
    type: Literal["apply_perception"]


class ObjectOperation(MechanicStep):
    type: Literal["object_operation"]
    operation: Literal[
        "create", "destroy", "unlock", "lock", "ignite", "transfer", "equip", "drop"
    ]
    object_reference: v1.Reference | None = None


class Relocate(MechanicStep):
    subject: Literal["actor", "target"] = "actor"
    type: Literal["relocate"]
    destination_parameter: v1.Symbol


class LinkEffects(MechanicStep):
    type: Literal["link_effects"]
    effect_reference: v1.Reference


class AlterEffect(MechanicStep):
    type: Literal["alter_effect"]
    effect_reference: v1.Reference


class TokenOperation(MechanicStep):
    type: Literal["token_operation"]
    operation: Literal["create", "consume", "transfer"]
    token_reference: v1.Reference | None = None
    result_reference: v1.Reference | None = None
    receiver: v1.Reference | None = None


class DrawTable(MechanicStep):
    type: Literal["draw_table"]


class RestoreLife(MechanicStep):
    type: Literal["restore_life"]


class ConvertResource(MechanicStep):
    type: Literal["convert_resource"]
    recipe: v1.Symbol | v1.Reference


class ApplyGrowth(MechanicStep):
    type: Literal["apply_growth"]


class Adjudicate(MechanicStep):
    type: Literal["adjudicate"]


class AdvanceClock(MechanicStep):
    type: Literal["advance_clock"]
    seconds: v1.Expression


class BindCatalogue(MechanicStep):
    type: Literal["bind_catalogue"]
    catalogue_id: v1.Identifier


STEP_MODELS = {
    "ongoing_effects": OngoingOperation,
    "derived_statistics": ApplyDerived,
    "combat_style": ApplyCombatStyle,
    "martial_training": ApplyMartialTraining,
    "psionic_power": UsePsionicPower,
    "battle_maneuver": UseBattleManeuver,
    "eldritch_knight": UseEldritchKnight,
    "decision_windows": OpenWindow,
    "damage_pipeline": ApplyDamage,
    "attack_replacement": ReplaceAttack,
    "action_restrictions": RestrictedBudget,
    "spellcasting_scaling": CastFromSource,
    "material_casting": ConsumeComponents,
    "long_workflows": StartWorkflow,
    "persistent_zones": CreateZone,
    "summoned_entities": SpawnEntity,
    "transformation": Transform,
    "perception_knowledge": ApplyPerception,
    "objects_inventory": ObjectOperation,
    "topology_planes": Relocate,
    "effect_dependencies": LinkEffects,
    "dispel_suppression": AlterEffect,
    "stored_rolls": TokenOperation,
    "random_tables": DrawTable,
    "death_restoration": RestoreLife,
    "resource_conversion": ConvertResource,
    "growth_retraining": ApplyGrowth,
    "narrative_adjudication": Adjudicate,
    "exploration_environment": AdvanceClock,
    "external_statblocks": BindCatalogue,
}


class WeaponAttack(v1.Contract):
    id: v1.Symbol
    type: Literal["weapon_attack"]
    ability: Literal["str", "dex", "int", "wis", "cha", "spellcasting"] | None = None
    spell_attack: bool = False
    damage_type: Literal["weapon", "radiant"] | None = None
    extra_damage_dice: v1.Expression | None = None
    extra_damage_sides: Literal[4, 6, 8, 10, 12] | None = None

    @model_validator(mode="after")
    def extra_shape(self):
        if (self.extra_damage_dice is None) != (self.extra_damage_sides is None):
            raise ValueError("Extra weapon damage requires dice and sides together")
        if self.ability is not None and not self.spell_attack:
            raise ValueError("Ability override requires a spell attack")
        return self


class CombatConstraint(v1.Contract):
    """Small source-owned restrictions and roll penalties, with normal duration."""

    id: v1.Symbol
    type: Literal["combat_constraint"]
    subject: Literal["actor", "target"] = "target"
    restriction: Literal["healing", "opportunity_attacks", "save_penalty", "incoming_attack_penalty", "incoming_attack_disadvantage", "condition_immunity_by_attacker", "spell_damage_immunity", "blurred_attacks", "damage_resistance", "weapon_magic_bonus", "no_reactions", "no_actions", "no_bonus", "one_action_or_bonus", "single_attack_action", "speed_zero", "forced_dodge"]
    spell_ids: list[v1.Identifier] = Field(default_factory=list)
    damage_types: list[Literal["acid", "bludgeoning", "cold", "fire", "force", "lightning", "necrotic", "piercing", "poison", "psychic", "radiant", "slashing", "thunder"]] = Field(default_factory=list)
    creature_types: list[Literal["aberration", "beast", "celestial", "construct", "dragon", "elemental", "fey", "fiend", "giant", "humanoid", "monstrosity", "ooze", "plant", "undead"]] = Field(default_factory=list)
    condition_types: list[Literal["charmed", "frightened"]] = Field(default_factory=list)
    dice_sides: Literal[4, 6, 8, 10, 12] | None = None
    uses: v1.Positive | None = None
    weapon_id: v1.Expression | None = None
    bonus: v1.Expression | None = None
    required_condition: Literal["poisoned"] | None = None
    repeat_save: v1.RepeatSave | None = None

    @model_validator(mode="after")
    def penalty_shape(self):
        if self.required_condition and self.restriction not in {"no_actions", "no_bonus"}:
            raise ValueError("Condition-dependent action restrictions require an action budget restriction")
        if self.restriction == "weapon_magic_bonus" and (self.weapon_id is None or self.bonus is None):
            raise ValueError("Weapon magic bonus requires a weapon and bonus")
        if self.restriction != "weapon_magic_bonus" and (self.weapon_id is not None or self.bonus is not None):
            raise ValueError("Weapon magic bonus fields are restricted to that constraint")
        if (self.restriction == "damage_resistance") != bool(self.damage_types):
            raise ValueError("Damage resistance requires damage types only")
        if len(set(self.damage_types)) != len(self.damage_types):
            raise ValueError("Damage resistance types must be unique")
        if self.restriction == "incoming_attack_disadvantage" and not self.creature_types:
            raise ValueError("Creature type restriction requires creature types")
        if self.restriction not in {"incoming_attack_disadvantage", "condition_immunity_by_attacker"} and self.creature_types:
            raise ValueError("Creature types are restricted to attacker-filtered constraints")
        if len(set(self.creature_types)) != len(self.creature_types):
            raise ValueError("Creature types must be unique")
        if self.restriction == "condition_immunity_by_attacker" and not self.condition_types:
            raise ValueError("Condition immunity requires condition types")
        if self.restriction != "condition_immunity_by_attacker" and self.condition_types:
            raise ValueError("Condition types are restricted to condition immunity")
        if (self.restriction == "spell_damage_immunity") != bool(self.spell_ids):
            raise ValueError("Spell damage immunity requires spell identifiers only")
        if self.restriction.endswith("penalty") != (self.dice_sides is not None):
            raise ValueError("Only roll penalties require a penalty die")
        if self.uses is not None and not self.restriction.endswith("penalty"):
            raise ValueError("Restrictions without a roll cannot consume roll uses")
        return self


class CommonAction(v1.Contract):
    id: v1.Symbol
    type: Literal["common_action"]
    operation: Literal[
        "dodge",
        "disengage",
        "help",
        "hide",
        "search",
        "study",
        "influence",
        "utilize",
        "ready",
    ]


class Complete(v1.Contract):
    id: v1.Symbol
    type: Literal["complete"]
    outcome: Literal["completed", "declined", "no_effect"]


class Test(v1.TestStep):
    subject_reference: v1.Reference | None = None


class Branch(v1.BranchStep):
    then: Annotated[list[Step], Field(min_length=1, max_length=100)]
    otherwise: Annotated[list[Step], Field(max_length=100)] = Field(
        default_factory=list
    )


class Each(v1.EachStep):
    steps: Annotated[list[Step], Field(min_length=1, max_length=100)]


class EachArea(Each):
    """Resolve a distinct area effect, without inheriting attack-hit context."""

    type: Literal["for_each_area"]
    target: Target

    @model_validator(mode="after")
    def area_only(self):
        if self.target.entity != "area":
            raise ValueError("Area iteration requires an area target")
        if self.target.affected_entities != ["creature"]:
            raise ValueError("Area iteration currently resolves creatures only")
        return self


class EmitSound(v1.Contract):
    id: v1.Symbol
    type: Literal["emit_sound"]
    radius_ft: v1.Expression
    description: Annotated[str, Field(min_length=1, max_length=500)]


class EmitMessage(v1.Contract):
    id: v1.Symbol
    type: Literal["emit_message"]
    text: v1.Reference


class PushAway(v1.Contract):
    id: v1.Symbol
    type: Literal["push_away"]
    distance_ft: v1.Expression
    direction_parameter: v1.Symbol | None = None


class PushAreaObjects(v1.Contract):
    id: v1.Symbol
    type: Literal["push_area_objects"]
    distance_ft: v1.Expression


class Repeat(Each):
    """Bounded repetitions, optionally distributed across selected targets."""

    type: Literal["repeat"]
    count: v1.Expression
    allocation_parameter: v1.Symbol | None = None


Step = Annotated[
    Union[
        v1.RollStep,
        Test,
        Branch,
        Each,
        EachArea,
        EmitSound,
        EmitMessage,
        PushAway,
        PushAreaObjects,
        Repeat,
        v1.HealStep,
        ConditionStep,
        v1.MoveStep,
        v1.ResourceStep,
        v1.RestoreSpellSlotsStep,
        v1.ExtraActionStep,
        v1.ModifierStep,
        v1.RerollStep,
        v1.ChooseStep,
        Complete,
        CommonAction,
        WeaponAttack,
        CombatConstraint,
        ApplyDerived,
        ApplyCombatStyle,
        ApplyMartialTraining,
        UsePsionicPower,
        UseBattleManeuver,
        UseEldritchKnight,
        OngoingOperation,
        RouseControl,
        OpenWindow,
        ApplyDamage,
        ReplaceAttack,
        RestrictedBudget,
        CastFromSource,
        ConsumeComponents,
        PreventFall,
        Blink,
        StartWorkflow,
        CreateZone,
        RelocateZone,
        EscapeZone,
        SpawnEntity,
        Transform,
        TradeDamageDice,
        ApplyPerception,
        ObjectOperation,
        Relocate,
        LinkEffects,
        AlterEffect,
        TokenOperation,
        DrawTable,
        RestoreLife,
        ConvertResource,
        ApplyGrowth,
        Adjudicate,
        AdvanceClock,
        BindCatalogue,
    ],
    Field(discriminator="type"),
]


class Target(v1.Target):
    selection_parameter: v1.Symbol | None = None
    area_requires_vision: bool = False
    life_states: Annotated[
        list[Literal["alive", "zero_hp", "dead"]], Field(min_length=1)
    ] = Field(default_factory=lambda: ["alive", "zero_hp"])
    affected_entities: Annotated[
        list[Literal["creature", "object"]], Field(min_length=1)
    ] = Field(default_factory=lambda: ["creature"])


class Parameter(v1.Parameter):
    kind: Literal[
        "actor",
        "point",
        "direction",
        "ability",
        "option",
        "integer",
        "number",
        "allocation",
        "actor_options",
        "slot_selection",
        "entry",
        "token",
        "form",
        "location",
        "recipe",
        "effect",
        "object",
        "text",
    ]
    for_triggers: list[v1.Symbol] = Field(default_factory=list)
    supply_at: Literal["declaration", "window"] = "declaration"
    minimum: int | Annotated[float, Field(allow_inf_nan=False)] | None = None
    maximum: int | Annotated[float, Field(allow_inf_nan=False)] | None = None
    default: Annotated[float, Field(allow_inf_nan=False)] | None = None
    recipient_parameter: v1.Symbol | None = None
    fallback_option_parameter: v1.Symbol | None = None

    @model_validator(mode="after")
    def numeric_choices(self):
        if (self.kind == "actor_options") != (self.recipient_parameter is not None):
            raise ValueError("Actor options require a recipient parameter")
        if self.kind == "actor_options" and not self.options:
            raise ValueError("Actor options require offered options")
        if self.fallback_option_parameter is not None and self.kind != "actor_options":
            raise ValueError("Only actor options support a scalar fallback")
        if self.kind != "number" and any(value is not None and (type(value) is not int or not 0 <= value <= 1000000)
                                          for value in (self.minimum, self.maximum)):
            raise ValueError("Non-number choices require nonnegative integer bounds")
        if self.default is not None:
            if self.kind != "number" or self.required:
                raise ValueError("Numeric defaults require an optional number choice")
            if self.minimum is not None and self.default < self.minimum or self.maximum is not None and self.default > self.maximum:
                raise ValueError("Default number is outside bounds")
        return self


class Cost(v1.Cost):
    id: v1.Symbol


class Program(v1.Program):
    costs: list[Cost] = Field(default_factory=list)
    id: v1.Symbol
    target: Target
    steps: Annotated[list[Step], Field(min_length=1, max_length=100)]


class DefinitionFields(v1.Contract):
    authoring_scope: Literal["whole_rule", "mechanism_probe"] = "whole_rule"
    mechanic_ids: list[v1.Identifier] = Field(default_factory=list)


class ActionDefinition(v1.ActionDefinition, DefinitionFields):
    programs: list[Program] = Field(default_factory=list)
    parameters: list[Parameter] = Field(default_factory=list)


class FeatureDefinition(v1.FeatureDefinition, DefinitionFields):
    programs: list[Program] = Field(default_factory=list)
    parameters: list[Parameter] = Field(default_factory=list)


class SubclassDefinition(v1.SubclassDefinition, DefinitionFields):
    programs: list[Program] = Field(default_factory=list)
    parameters: list[Parameter] = Field(default_factory=list)


class FeatDefinition(v1.FeatDefinition, DefinitionFields):
    programs: list[Program] = Field(default_factory=list)
    parameters: list[Parameter] = Field(default_factory=list)


class SpellReaction(v1.Contract):
    id: v1.Symbol
    event: Literal["attack_would_hit", "spell_targeted", "spell_declared", "falling"]
    subject: Literal["target", "any"] = "target"
    conditions: list[v1.Expression] = Field(default_factory=list)
    bindings: dict[v1.Symbol, v1.Reference] = Field(default_factory=dict)
    activation_trigger: v1.Symbol = "use"


class SpellDefinition(v1.SpellDefinition, DefinitionFields):
    programs: list[Program] = Field(default_factory=list)
    parameters: list[Parameter] = Field(default_factory=list)
    reactions: Annotated[list[SpellReaction], Field(max_length=8)] = Field(default_factory=list)

    @model_validator(mode="after")
    def reaction_shape(self):
        v1.unique([reaction.id for reaction in self.reactions], "spell reaction")
        if self.reactions and self.level:
            slot = next((p for p in self.parameters if p.id == "slot"), None)
            if (slot is None or slot.kind != "integer" or slot.supply_at != "window"
                    or slot.required or slot.minimum is None or slot.minimum < self.level):
                raise ValueError("Reaction slot must be an optional, bounded window choice")
        for reaction in self.reactions:
            if not any(t.id == reaction.activation_trigger and t.event == "activate" for t in self.triggers):
                raise ValueError("Reaction must invoke a declared activation trigger")
            programs = [p for p in self.programs if p.trigger == reaction.activation_trigger]
            if not programs or any(not any(c.kind == "reaction" for c in p.costs) for p in programs):
                raise ValueError("Reaction spells must pay a reaction")
            parameters = {p.id: p for p in self.parameters}
            if any(p.required and p.id not in reaction.bindings for p in self.parameters):
                raise ValueError("Required reaction inputs must be bound to the server event")
            for name, value in reaction.bindings.items():
                if name not in parameters or not value.path.startswith("event."):
                    raise ValueError("Reaction bindings must select declared parameters from a server event")
        return self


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


class RulePack(v1.Contract):
    schema_version: Literal["0.2.0"]
    id: v1.Identifier
    execution: v1.ExecutionPolicy = Field(default_factory=v1.ExecutionPolicy)
    context: list[m.ContextField] = Field(default_factory=list)
    resources: list[v1.Resource] = Field(default_factory=list)
    imports: list[v1.Import] = Field(default_factory=list)
    mechanics: list[m.Mechanism] = Field(default_factory=list)
    definitions: Annotated[list[Definition], Field(min_length=1, max_length=3000)]

    @model_validator(mode="after")
    def semantic(self):
        v1.validate_pack(self)
        validate_v2(self)
        return self


OUTPUTS = {
    "damage": {"applied": "integer", "hp_before": "integer", "hp_after": "integer",
               "temp_absorbed": "integer", "ward_absorbed": "integer", "projected_absorbed": "integer"},
    "heal": {"healed": "integer", "hp_before": "integer", "hp_after": "integer"},
    "temporary_hp": {"before": "integer", "temp_hp": "integer"},
    "apply_derived": {"effect_id": "effect_id"},
    "apply_perception": {"effect_id": "effect_id"},
    "cast_from_source": {"cast_id": "event_id"},
    "restore_life": {"hp": "integer", "revived": "actor_id"},
    "convert_resource": {"input": "integer", "output": "integer", "recipe": "string"},
    "replace_attack": {"attacks_remaining": "integer"},
    "advance_clock": {"seconds": "number", "world_seconds": "number"},
    "roll": {"total": "integer"},
    "test": {
        "total": "integer",
        "success": "boolean",
        "critical": "boolean",
        "natural": "integer",
    },
    "condition": {"effect_id": "effect_id"},
    "move": {"spent_ft": "number"},
    "modifier": {"effect_id": "effect_id"},
    "combat_constraint": {"effect_id": "effect_id"},
    "open_window": {"choice": "string", "event_id": "event_id"},
    "apply_damage": {"applied": "integer", "effect_id": "effect_id"},
    "start_workflow": {"task_id": "task_id"},
    "create_zone": {"effect_id": "effect_id"},
    "relocate_zone": {"effect_id": "effect_id"},
    "escape_zone": {"effect_id": "effect_id", "success": "boolean"},
    "spawn_entity": {"actor_id": "actor_id"},
    "transform": {"effect_id": "effect_id"},
    "object_operation": {"effect_id": "effect_id", "object_id": "object_id"},
    "link_effects": {"effect_id": "effect_id"},
    "token_operation": {"token_id": "token_id", "value": "integer"},
    "draw_table": {"row_id": "string"},
    "adjudicate": {"outcome": "string"},
    "bind_catalogue": {"template_id": "template_id"},
}
STRING_TYPES = {
    "string",
    "actor_id",
    "event_id",
    "object_id",
    "effect_id",
    "token_id",
    "task_id",
    "template_id",
    "definition_id",
}
NUMBERS = {"integer", "number"}


def graph_check(graph, label):
    complete = set()

    def visit(key, path):
        if key in complete:
            return
        if key in path:
            raise ValueError("Cyclic " + label)
        if len(path) > 64:
            raise ValueError(label + " dependency depth exceeds 64")
        for child in graph.get(key, []):
            if child not in graph:
                raise ValueError("Unknown " + label + " dependency: " + child)
            visit(child, path | {key})
        complete.add(key)

    for key in graph:
        visit(key, set())


def expression_type(expr, fields, results):
    if isinstance(expr, v1.Constant):
        return (
            "boolean"
            if type(expr.value) is bool
            else (
                "integer"
                if type(expr.value) is int
                else (
                    "number"
                    if type(expr.value) is float
                    else "string" if type(expr.value) is str else "null"
                )
            )
        )
    if isinstance(expr, v1.Reference):
        key = expr.path
        if key.startswith("roll."):
            parts = key.split(".")
            binding = parts[1]
            prop = ".".join(parts[2:])
            if binding not in results or prop not in results[binding]:
                raise ValueError("Unknown result property: " + key)
            return results[binding][prop]
        if key.startswith("instance.bindings."):
            parts = key.split(".")
            binding = parts[2]
            prop = ".".join(parts[3:])
            if binding not in results or prop not in results[binding]:
                raise ValueError(
                    "Forward, unknown or out-of-scope instance binding: " + key
                )
            return results[binding][prop]
        if key not in fields:
            raise ValueError("Undeclared context field: " + key)
        return fields[key]
    if isinstance(expr, v1.Scale):
        if expression_type(expr.input, fields, results) not in NUMBERS:
            raise ValueError("Scale input must be numeric")
        types = {
            expression_type(row.value, fields, results) for row in expr.thresholds
        } | {expression_type(expr.default, fields, results)}
        if len(types) > 1 and not types <= NUMBERS:
            raise ValueError("Scale result types disagree")
        return "number" if "number" in types else next(iter(types))
    types = [expression_type(arg, fields, results) for arg in expr.args]
    if expr.op in {
        "add",
        "subtract",
        "multiply",
        "divide",
        "floor",
        "ceil",
        "min",
        "max",
    }:
        if any(t not in NUMBERS for t in types):
            raise ValueError("Arithmetic operands must be numeric")
        return "number" if expr.op == "divide" or "number" in types else "integer"
    if expr.op in {"all", "any", "not"}:
        if any(t != "boolean" for t in types):
            raise ValueError("Logical operands must be boolean")
        return "boolean"
    if expr.op in {"eq", "ne", "lt", "le", "gt", "ge"}:
        if (
            expr.op in {"eq", "ne"}
            and "null" in types
            and any(t.startswith("nullable:") for t in types)
        ):
            return "boolean"
        if (
            len(set(types)) > 1
            and not set(types) <= NUMBERS
            and not set(types) <= STRING_TYPES
        ):
            raise ValueError("Comparison types disagree")
        return "boolean"
    if expr.op == "lookup":
        if types[0] not in {"map_number", "map_string"} or types[1] not in STRING_TYPES:
            raise ValueError("Lookup requires a map and string key")
        return "string" if types[0] == "map_string" else "number"
    if expr.op == "count":
        if types[0] not in {"actor_list", "effect_list", "string_list"}:
            raise ValueError("Count requires a list")
        return "integer"
    if expr.op == "contains":
        if (
            types[0] not in {"actor_list", "effect_list", "string_list"}
            or types[1] not in STRING_TYPES
        ):
            raise ValueError("Contains requires a compatible list and scalar")
        return "boolean"
    raise ValueError("Unsupported expression operation")


def model_items(value):
    if isinstance(value, BaseModel):
        yield value
        for name in type(value).model_fields:
            yield from model_items(getattr(value, name))
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from model_items(child)


def check_program(program, definition, fields, context_specs, mechanics):
    trigger = next(t for t in definition.triggers if t.id == program.trigger)
    max_information = {
        "before_roll": 0,
        "after_roll_before_result": 1,
        "after_result": 2,
        "public_event": 0,
    }[trigger.information]
    available = {"always": 0, "before_roll": 0, "after_roll": 1, "after_result": 2}
    for path in v1.references(program):
        entry = context_specs.get(path)
        if entry and available[entry.available_at] > max_information:
            raise ValueError(
                "Context information is unavailable at this trigger: " + path
            )

    def expect(expr, types, results, label):
        if expression_type(expr, fields, results) not in types:
            raise ValueError("Wrong expression type for " + label)

    for e in (
        definition.conditions
        + trigger.conditions
        + program.target.predicates
        + program.duration.end_conditions
    ):
        expect(e, {"boolean"}, {}, "predicate")
    if program.target.range_ft:
        expect(program.target.range_ft, NUMBERS, {}, "range")
    expect(program.target.maximum, NUMBERS, {}, "target count")
    for cost in program.costs:
        expect(cost.amount, NUMBERS, {}, "cost")
        if cost.rank:
            expect(cost.rank, NUMBERS, {}, "slot rank")

    def walk(steps, results):
        results = dict(results)
        for step in steps:
            # Validate every reference against its lexical scope, including extension steps.
            for path in v1.references(
                step.model_copy(
                    update={
                        k: []
                        for k in ("then", "otherwise", "steps")
                        if hasattr(step, k)
                    }
                )
            ):
                expression_type(
                    v1.Reference(type="reference", path=path), fields, results
                )
            if isinstance(step, Branch):
                expect(step.condition, {"boolean"}, results, "branch")
                walk(step.then, results)
                walk(step.otherwise, results)
            elif isinstance(step, Each):
                if isinstance(step, Repeat):
                    expect(step.count, NUMBERS, results, "repeat count")
                if isinstance(step, EachArea):
                    for predicate in step.target.predicates:
                        expect(predicate, {"boolean"}, {}, "area predicate")
                    expect(step.target.maximum, NUMBERS, {}, "area target count")
                    if step.target.range_ft is not None:
                        expect(step.target.range_ft, NUMBERS, {}, "area range")
                walk(step.steps, results)
            else:
                if isinstance(step, CombatConstraint) and step.restriction == "weapon_magic_bonus":
                    expect(step.weapon_id, STRING_TYPES, results, "weapon identifier")
                    expect(step.bonus, NUMBERS, results, "weapon bonus")
                for attr in (
                    "amount",
                    "count",
                    "add",
                    "dc",
                    "distance_ft",
                    "radius_ft",
                    "seconds",
                    "rank",
                ):
                    expr = getattr(step, attr, None)
                    if expr is not None:
                        expect(expr, NUMBERS, results, attr)
                expected_references = {
                    "event_reference": {"event_id"},
                    "sequence_reference": {"event_id"},
                    "token_reference": {"token_id"},
                    "result_reference": {"integer"},
                    "receiver": {"actor_id"},
                    "object_reference": {"object_id"},
                    "effect_reference": {"effect_id"},
                }
                if (
                    isinstance(step, AlterEffect)
                    and mechanics[step.spec_id].operation == "interrupt_cast"
                ):
                    expected_references["effect_reference"] = {"event_id"}
                for attr, types in expected_references.items():
                    value = getattr(step, attr, None)
                    if value is not None:
                        expect(value, types, results, attr)
                output = dict(OUTPUTS.get(step.type, {}))
                if isinstance(step, ObjectOperation):
                    output["object_id"] = "object_id"
                if (
                    isinstance(step, TokenOperation)
                    and mechanics[step.spec_id].value_kind == "marker"
                ):
                    output.pop("value", None)
                results[step.id] = output

    walk(program.steps, {})


def validate_spec_expressions(spec, fields):
    numeric = {
        "value",
        "attack_count",
        "amount",
        "dice_count",
        "dice_sides",
        "capacity",
        "range_ft",
        "maximum_count",
        "temporary_hp",
        "quantity",
        "maximum_volume_cubic_ft",
        "save_dc",
        "spell_level",
        "restore_hp",
        "input_amount",
        "output_amount",
        "input_rank",
        "output_rank",
        "threshold_seconds",
        "duration_seconds",
        "duration_multiplier",
        "range_multiplier",
        "radius_multiplier",
        "target_count_bonus",
    }
    predicates = {
        "conditions",
        "predicates",
        "eligibility",
        "applies_when",
        "predicate",
        "observed_condition",
    }
    for model in model_items(spec):
        for name in type(model).model_fields:
            value = getattr(model, name)
            if isinstance(value, (v1.Constant, v1.Reference, v1.Operation, v1.Scale)):
                kind = expression_type(value, fields, {})
                if name in numeric and kind not in NUMBERS:
                    raise ValueError("Mechanic " + name + " must be numeric")
                if name in predicates and kind != "boolean":
                    raise ValueError("Mechanic condition must be boolean")
            elif name in predicates and isinstance(value, list):
                if any(expression_type(e, fields, {}) != "boolean" for e in value):
                    raise ValueError("Mechanic conditions must be boolean")


def validate_v2(pack):
    ids = {d.id for d in pack.definitions}
    mechanics = {s.id: s for s in pack.mechanics}
    v1.unique([s.id for s in pack.mechanics], "mechanic ID")
    v1.unique([x.path.path for x in pack.context], "context field")
    base_fields = {
        x.path.path: ("nullable:" + x.value_type if x.nullable else x.value_type)
        for x in pack.context
    }
    context_specs = {x.path.path: x for x in pack.context}
    if any(
        path.startswith(("choice.", "roll.", "instance.bindings."))
        for path in base_fields
    ):
        raise ValueError("Context cannot shadow choices or result bindings")
    for pool in pack.resources:
        for path in v1.references(pool):
            expression_type(v1.Reference(type="reference", path=path), base_fields, {})
        if (
            pool.maximum is not None
            and expression_type(pool.maximum, base_fields, {}) not in NUMBERS
        ):
            raise ValueError("Resource maximum must be numeric")
        if (
            pool.slot_table is not None
            and expression_type(pool.slot_table, base_fields, {}) != "slot_table"
        ):
            raise ValueError("Slot pool requires a slot table")
    catalogue = {
        e.id: e
        for s in pack.mechanics
        if isinstance(s, m.ExternalCatalogue)
        for e in s.entries
    }
    v1.unique(
        [
            e.id
            for s in pack.mechanics
            if isinstance(s, m.ExternalCatalogue)
            for e in s.entries
        ],
        "external catalogue ID",
    )
    pools = {r.id for r in pack.resources}
    known = ids | {i.id for i in pack.imports}
    for spec in pack.mechanics:
        if isinstance(spec, m.Zone) and spec.source_definition_id:
            if spec.source_definition_id not in ids or spec.source_definition_id not in spec.applies_to:
                raise ValueError("Zone requires its declared source definition")
            for owner in pack.definitions:
                if owner.id != spec.source_definition_id and any(
                    step.type == "create_zone" and step.spec_id == spec.id
                    for program in owner.programs for step in v1.walk_steps(program.steps)
                ):
                    raise ValueError("Zone creation must belong to its declared source")
        if isinstance(spec, m.Zone) and spec.escape:
            action = next((d for d in pack.definitions if d.id == spec.escape.action_id), None)
            if not action or action.kind != "action" or action.id not in spec.applies_to:
                raise ValueError("Zone escape requires its declared action definition")
        if not set(spec.applies_to) <= ids:
            raise ValueError("Mechanic applies to unknown definition")
        if isinstance(spec, m.DerivedStatistics):
            v1.unique([n.id for n in spec.nodes], "derived node")
            graph_check({n.id: n.depends_on for n in spec.nodes}, "derived statistic")
        if isinstance(spec, m.CastingSource):
            if spec.minimum_level > spec.maximum_level:
                raise ValueError("Casting rank bounds disagree")
            if not set(spec.spell_ids) <= known:
                raise ValueError("Casting source references unknown spells")
        if isinstance(spec, m.AttackSequence):
            if not spec.replacements and not spec.dice_trades:
                raise ValueError("Attack sequence needs replacements or dice trades")
            if spec.damage_dice_payment and not spec.dice_trades:
                raise ValueError("Damage dice payments require trade definitions")
            v1.unique(
                [r.id for r in spec.replacements] + [r.id for r in spec.dice_trades],
                "attack option",
            )
            for trade in spec.dice_trades:
                v1.numeric_expression(trade.amount, "Traded dice", 1, True)
        if isinstance(spec, m.DecisionWindow):
            v1.unique(spec.choices, "window choice")
            if spec.decline not in spec.choices:
                raise ValueError("Decision window must offer decline")
        if isinstance(spec, m.Workflow):
            phases = {p.id for p in spec.phases}
            v1.unique([p.id for p in spec.phases], "workflow phase")
            if spec.start not in phases or not set(spec.terminals) <= phases:
                raise ValueError("Unknown workflow start or terminal")
            for t in spec.transitions:
                if (
                    t.source not in phases
                    or t.destination not in phases
                    or t.source in spec.terminals
                ):
                    raise ValueError("Invalid workflow transition")
            reachable = {spec.start}
            for _ in phases:
                reachable |= {
                    t.destination for t in spec.transitions if t.source in reachable
                }
            if reachable != phases:
                raise ValueError("Unreachable workflow phase")
            can_end = set(spec.terminals)
            for _ in phases:
                can_end |= {
                    t.source for t in spec.transitions if t.destination in can_end
                }
            if can_end != phases:
                raise ValueError("Workflow contains a phase with no terminal path")
            if spec.held_spell and not any(p.concentration for p in spec.phases):
                raise ValueError("Held spells require a concentrating phase")
        if isinstance(spec, m.RandomTable):
            v1.unique([row.id for row in spec.rows], "random table row")
            expected = spec.dice_count
            for row in sorted(spec.rows, key=lambda x: x.low):
                if row.low != expected or row.high < row.low:
                    raise ValueError("Random table ranges overlap or have gaps")
                expected = row.high + 1
            if expected != spec.dice_count * spec.dice_sides + 1:
                raise ValueError("Random table does not cover all dice outcomes")
            if all(row.exclude_on_reroll for row in spec.rows):
                raise ValueError("Random table cannot exclude every outcome")
        if isinstance(spec, (m.Entity, m.Form)) and not set(spec.catalogue_ids) <= set(
            catalogue
        ):
            raise ValueError("Unknown external entity/form template")
        if (
            isinstance(spec, m.WorldObject)
            and spec.catalogue_id
            and spec.catalogue_id not in catalogue
        ):
            raise ValueError("Unknown object template")
        if isinstance(spec, m.Space):
            if spec.unknown_destination == "mishap_table" and not isinstance(
                mechanics.get(spec.mishap_table), m.RandomTable
            ):
                raise ValueError("Unknown teleport mishap table")
            if spec.return_on and spec.return_anchor == "none":
                raise ValueError("Return conditions require an anchor")
        if (
            isinstance(spec, m.Dependencies)
            and spec.repeat_save != "none"
            and (not spec.save_ability or spec.save_dc is None)
        ):
            raise ValueError("Repeated saves require ability and DC")
        if (
            isinstance(spec, m.Token)
            and spec.value_kind in {"rolled_result", "die_to_roll"}
            and (spec.dice_count is None or spec.dice_sides is None)
        ):
            raise ValueError("Dice tokens require dice parameters")
        if isinstance(spec, m.OngoingEffect):
            source = next((d for d in pack.definitions if d.id == spec.source_definition_id), None)
            if source is None or source.id not in spec.applies_to:
                raise ValueError("Ongoing effect requires its declared source")
            if spec.required_zone_id:
                zone = mechanics.get(spec.required_zone_id)
                if not isinstance(zone, m.Zone) or source.id not in zone.applies_to:
                    raise ValueError("Ongoing effect requires a declared zone of the same source")
            if spec.continuation_action:
                action = next((d for d in pack.definitions if d.id == spec.continuation_action), None)
                program = next((p for p in source.programs if p.id == spec.continuation_program), None)
                if (action is None or action.kind != "action" or action.id not in spec.applies_to
                        or program is None or program.costs):
                    raise ValueError("Ongoing continuation requires a registered action and cost-free source program")
                for key in spec.continuation_parameters:
                    original = next((p for p in source.parameters if p.id == key), None)
                    supplied = next((p for p in action.parameters if p.id == key), None)
                    if (not original or not supplied or original.kind not in {"point", "actor", "direction"}
                            or original.model_dump(exclude={"label"}) != supplied.model_dump(exclude={"label"})):
                        raise ValueError("Continuation parameters must be matching point, actor or direction choices on both definitions")
            for d in pack.definitions:
                for p in d.programs:
                    for step in v1.walk_steps(p.steps):
                        if step.type == "ongoing_effect" and step.spec_id == spec.id:
                            expected = source.id if step.operation == "install" else spec.continuation_action
                            if d.id != expected:
                                raise ValueError("Ongoing operation does not belong to its source or continuation")
        if isinstance(spec, m.Conversion):
            v1.unique([r.id for r in spec.recipes], "conversion recipe")
            if any(
                r.input_pool not in pools or r.output_pool not in pools
                for r in spec.recipes
            ):
                raise ValueError("Conversion pool is undeclared")
            for recipe in spec.recipes:
                v1.numeric_expression(recipe.input_amount, "Conversion input", 1, True)
                v1.numeric_expression(
                    recipe.output_amount, "Conversion output", 1, True
                )
        if (
            isinstance(spec, m.CastingSource)
            and spec.overrides.spend_slot
            and not spec.slot_pool
        ):
            raise ValueError("Slot-spending casting requires a pool")
        if isinstance(spec, m.Conversion):
            pool_types = {p.id: p.kind for p in pack.resources}
            for recipe in spec.recipes:
                if (pool_types[recipe.input_pool] == "spell_slots") != (
                    recipe.input_rank is not None
                ) or (pool_types[recipe.output_pool] == "spell_slots") != (
                    recipe.output_rank is not None
                ):
                    raise ValueError("Conversion rank must match a slot pool")
        if isinstance(spec, m.Growth) and any(
            not set(g.definition_ids) <= known for g in spec.grants
        ):
            raise ValueError("Unresolved growth grant")
        for definition in pack.definitions:
            if definition.id not in spec.applies_to:
                continue
            if spec.id not in definition.mechanic_ids:
                raise ValueError("Mechanic is not declared by its owner")
            programs = {p.id for p in definition.programs}
            refs = [c.program for c in spec.callbacks]
            if isinstance(spec, m.Zone) and spec.source_definition_id:
                source = next(d for d in pack.definitions if d.id == spec.source_definition_id)
                if not set(refs) <= {p.id for p in source.programs}:
                    raise ValueError("Unresolved zone source callback program")
                refs = []
            if isinstance(spec, m.DecisionWindow):
                refs.append(spec.resume_program)
            if isinstance(spec, m.AttackSequence):
                refs += [r.program for r in spec.replacements] + [
                    r.program for r in spec.dice_trades
                ]
            if isinstance(spec, m.Workflow):
                refs += [p.enter_program for p in spec.phases if p.enter_program] + [
                    t.program for t in spec.transitions if t.program
                ]
            if isinstance(spec, m.Perception) and spec.illusion_check_program:
                refs.append(spec.illusion_check_program)
            if isinstance(spec, m.Dispel) and spec.check_program:
                refs.append(spec.check_program)
            if isinstance(spec, m.RandomTable):
                refs += [r.program for r in spec.rows]
            if isinstance(spec, m.DeathRestoration) and spec.penalty_program:
                refs.append(spec.penalty_program)
            if isinstance(spec, m.Narrative):
                refs += [r.program for r in spec.outcomes]
            if isinstance(spec, m.Exploration):
                refs += [r.program for r in spec.rules]
            if not set(refs) <= programs:
                raise ValueError("Unresolved mechanic callback program")
    for definition in pack.definitions:
        if not set(definition.mechanic_ids) <= set(mechanics):
            raise ValueError("Unknown mechanic declaration")
        v1.unique([p.id for p in definition.programs], "program ID")
        for program in definition.programs:
            if program.target.selection_parameter:
                if program.target.entity != "area" or not any(
                    p.id == program.target.selection_parameter and p.kind == "actor" and not p.required
                    for p in definition.parameters
                ):
                    raise ValueError("Selective areas require an optional actor parameter")
            if program.target.area_requires_vision and program.target.entity != "area":
                raise ValueError("Area vision requires an area target")
            v1.unique([c.id for c in program.costs], "cost ID")
        for subsystem in pack.mechanics:
            if (
                isinstance(subsystem, m.Workflow)
                and definition.id in subsystem.applies_to
            ):
                available_costs = {
                    (p.id, c.id) for p in definition.programs for c in p.costs
                }
                if any(
                    (ref.program, ref.cost) not in available_costs
                    for phase in subsystem.phases
                    for ref in phase.commit_costs
                ):
                    raise ValueError("Workflow references an undeclared cost")
        fields = dict(base_fields)
        for param in definition.parameters:
            if param.kind == "actor_options":
                recipient = next((item for item in definition.parameters if item.id == param.recipient_parameter), None)
                fallback = next((item for item in definition.parameters if item.id == param.fallback_option_parameter), None)
                if recipient is None or recipient.kind != "actor":
                    raise ValueError("Actor options require a declared actor parameter")
                if param.fallback_option_parameter is not None and (
                    fallback is None or fallback.kind != "option" or set(fallback.options) != set(param.options)
                ):
                    raise ValueError("Actor option fallback must offer the same options")
            fields["choice." + param.id] = {
                "actor": "actor_list" if (param.maximum or 1) > 1 else "actor_id",
                "point": "point",
                "direction": "point",
                "ability": "string",
                "option": "string",
                "integer": "integer",
                "number": "number",
                "allocation": "allocation",
                "actor_options": "map_string",
                "slot_selection": "slot_table",
                "entry": "definition_id",
                "token": "token_id",
                "form": "template_id",
                "location": "point",
                "recipe": "string",
                "effect": "effect_id",
                "object": "object_id",
                "text": "string",
            }[param.kind]
        if isinstance(definition, SpellDefinition):
            for reaction in definition.reactions:
                for condition in reaction.conditions:
                    if expression_type(condition, base_fields, {}) != "boolean":
                        raise ValueError("Reaction conditions must be server-owned booleans")
                for name, reference in reaction.bindings.items():
                    parameter = next(p for p in definition.parameters if p.id == name)
                    expected = {"actor": "actor_id", "integer": "integer", "option": "string", "text": "string"}.get(parameter.kind)
                    if expected is None or expression_type(reference, base_fields, {}) != expected:
                        raise ValueError("Reaction parameter binding has an unsupported or mismatched type")
        for spec in pack.mechanics:
            if definition.id not in spec.applies_to:
                continue
            validate_spec_expressions(spec, fields)
            for path in v1.references(spec):
                expression_type(v1.Reference(type="reference", path=path), fields, {})
            if isinstance(
                spec, m.Conversion
            ) and spec.selected_recipe_parameter not in {
                p.id for p in definition.parameters
            }:
                raise ValueError("Conversion choice parameter is undeclared")
            if (
                isinstance(spec, m.CastingSource)
                and spec.slot_pool
                and spec.slot_pool not in pools
            ):
                raise ValueError("Casting slot pool is undeclared")
        for parameter in definition.parameters:
            if parameter.for_triggers and not set(parameter.for_triggers) <= {
                t.id for t in definition.triggers
            }:
                raise ValueError("Unknown parameter trigger")
        for area in (item for item in model_items(definition) if isinstance(item, v1.Area)):
            if area.radius_multiplier is not None and expression_type(area.radius_multiplier, fields, {}) not in NUMBERS:
                raise ValueError("Area radius multiplier must be numeric")
            for key in (area.face_horizontal_parameter, area.face_vertical_parameter, area.face_rotation_parameter):
                if key and not any(p.id == key and p.kind == "number" and p.default is not None for p in definition.parameters):
                    raise ValueError("Cube face choices require declared number parameters with defaults")
        for program in definition.programs:
            for path in v1.references(program):
                if path.startswith("choice."):
                    parameter = next(
                        p for p in definition.parameters if p.id == path.split(".")[1]
                    )
                    if (
                        parameter.for_triggers
                        and program.trigger not in parameter.for_triggers
                    ):
                        raise ValueError("Choice is unavailable at this trigger")
            check_program(program, definition, fields, context_specs, mechanics)
            for step in v1.walk_steps(program.steps):
                if isinstance(step, PushAreaObjects) and program.target.entity != "area":
                    raise ValueError("Object push requires a declared area")
                if isinstance(step, PushAway) and step.direction_parameter is not None:
                    declared = {p.id: p for p in definition.parameters}
                    if step.direction_parameter not in declared or declared[step.direction_parameter].kind != "direction":
                        raise ValueError("Push direction requires a declared direction parameter")
                if isinstance(step, EachArea):
                    area = step.target.area
                    declared = {p.id: p for p in definition.parameters}
                    for key, kind in [(area.point_parameter, "point"), (area.direction_parameter, "direction"),
                                      (step.target.parameter, "actor")]:
                        if key and (key not in declared or declared[key].kind != kind):
                            raise ValueError("Area iteration requires matching declared choices")
                    if area.origin == "target" and not step.target.parameter:
                        raise ValueError("Target-origin area requires an actor choice")
                if isinstance(step, Repeat) and step.allocation_parameter is not None and not any(
                    p.id == step.allocation_parameter and p.kind == "allocation" for p in definition.parameters
                ):
                    raise ValueError("Repeat allocation requires a declared allocation parameter")
                if not isinstance(step, MechanicStep):
                    continue
                spec = mechanics.get(step.spec_id)
                if (
                    not spec
                    or spec.id not in definition.mechanic_ids
                    or definition.id not in spec.applies_to
                ):
                    raise ValueError("Step cannot use an undeclared mechanic")
                if not isinstance(
                    step,
                    (
                        (ReplaceAttack, TradeDamageDice)
                        if spec.kind == "attack_replacement"
                        else (CreateZone, RelocateZone, EscapeZone)
                        if spec.kind == "persistent_zones"
                        else STEP_MODELS[spec.kind]
                    ),
                ):
                    raise ValueError("Mechanic and effect operation disagree")
                if isinstance(step, RelocateZone) and (spec.anchor != "fixed" or spec.relocation_range_ft is None):
                    raise ValueError("Zone relocation needs a fixed zone with an explicit range")
                if isinstance(step, RelocateZone) and not any(
                    p.id == step.point_parameter and p.kind == "point" for p in definition.parameters
                ):
                    raise ValueError("Zone relocation requires a declared point choice")
                if isinstance(step, EscapeZone) and (not spec.escape or spec.escape.action_id != definition.id):
                    raise ValueError("Zone escape must belong to the declared escape action")
                for attr in ("point_parameter", "destination_parameter"):
                    value = getattr(step, attr, None)
                    if value and value not in {p.id for p in definition.parameters}:
                        raise ValueError("Mechanic choice parameter is undeclared")
                if isinstance(step, TradeDamageDice) and step.trade_id not in {
                    r.id for r in spec.dice_trades
                }:
                    raise ValueError("Unknown damage dice trade")
                if isinstance(step, ReplaceAttack) and step.replacement not in {
                    r.id for r in spec.replacements
                }:
                    raise ValueError("Unknown attack replacement")
                if (
                    isinstance(step, SpawnEntity)
                    and isinstance(step.template_id, str)
                    and step.template_id not in spec.catalogue_ids
                ):
                    raise ValueError("Spawn uses an ineligible template")
                if (
                    isinstance(step, Transform)
                    and isinstance(step.template_id, str)
                    and step.template_id not in spec.catalogue_ids
                ):
                    raise ValueError("Form uses an ineligible template")
                if (
                    isinstance(step, ObjectOperation)
                    and step.operation not in spec.operations
                ):
                    raise ValueError("Object operation is not permitted")
                if (
                    isinstance(step, ConvertResource)
                    and isinstance(step.recipe, str)
                    and step.recipe not in {r.id for r in spec.recipes}
                ):
                    raise ValueError("Unknown conversion recipe")
                if isinstance(step, CastFromSource):
                    if isinstance(step.spell, str) and (
                        step.spell not in known
                        or spec.spell_ids
                        and step.spell not in spec.spell_ids
                    ):
                        raise ValueError("Casting source does not authorize this spell")
                    if isinstance(step.rank, v1.Constant) and (
                        type(step.rank.value) is not int
                        or not spec.minimum_level
                        <= step.rank.value
                        <= spec.maximum_level
                    ):
                        raise ValueError("Casting rank is outside source limits")
                if isinstance(step, BindCatalogue) and step.catalogue_id not in {
                    e.id for e in spec.entries
                }:
                    raise ValueError("Catalogue binding is undeclared")
                if isinstance(step, TokenOperation):
                    if (
                        step.operation == "create"
                        and spec.value_kind == "rolled_result"
                        and (
                            step.result_reference is None
                            or not step.result_reference.path.startswith("roll.")
                        )
                    ):
                        raise ValueError(
                            "Stored result must originate from a server roll"
                        )
                    if step.operation != "create" and step.token_reference is None:
                        raise ValueError(
                            "Token consumption or transfer requires its identity"
                        )
                    if step.operation == "transfer" and (
                        not spec.transferable or step.receiver is None
                    ):
                        raise ValueError("Token cannot be transferred")
                if (
                    isinstance(step, RestoreLife)
                    and "dead" not in program.target.life_states
                ):
                    raise ValueError("Restoration must explicitly select dead targets")


def validate_selections(definition, trigger_id, selections, *, require="all"):
    parameters = {
        p.id: p
        for p in definition.parameters
        if not p.for_triggers or trigger_id in p.for_triggers
    }
    v1.unique([s.id for s in selections], "selection")
    for selection in selections:
        parameter = parameters.get(selection.id)
        if not parameter or parameter.kind != selection.value.kind:
            raise ValueError("Selection is undeclared or has the wrong kind")
        value = selection.value
        if parameter.kind == "actor":
            v1.unique(value.actor_ids, "actor selection")
            size = len(value.actor_ids)
            if size < (parameter.minimum if parameter.minimum is not None else 1) or size > (parameter.maximum if parameter.maximum is not None else 1):
                raise ValueError("Actor selection count is outside bounds")
        elif parameter.kind in {"integer", "number"}:
            if (
                parameter.minimum is not None
                and value.value < parameter.minimum
                or parameter.maximum is not None
                and value.value > parameter.maximum
            ):
                raise ValueError("Numeric selection is outside bounds")
        elif parameter.kind == "option" and value.value not in parameter.options:
            raise ValueError("Choice is not an offered option")
        elif parameter.kind == "ability" and value.value not in {
            "str",
            "dex",
            "con",
            "int",
            "wis",
            "cha",
        }:
            raise ValueError("Unknown ability choice")
        elif parameter.kind == "allocation":
            v1.unique([x.actor_id for x in value.entries], "allocation recipient")
        elif parameter.kind == "actor_options":
            v1.unique([entry.actor_id for entry in value.entries], "option recipient")
            if any(entry.option not in parameter.options for entry in value.entries):
                raise ValueError("Actor option is not an offered option")
            recipient = next((row.value for row in selections if row.id == parameter.recipient_parameter), None)
            if recipient is None or recipient.kind != "actor" or set(recipient.actor_ids) != {entry.actor_id for entry in value.entries}:
                raise ValueError("Actor options must match selected recipients")
        elif parameter.kind == "slot_selection":
            v1.unique([x.rank for x in value.slots], "slot rank selection")
    expected = {
        p.id
        for p in parameters.values()
        if p.required and require != "provided" and (require == "all" or p.supply_at == "declaration")
    }
    if not expected <= {s.id for s in selections}:
        raise ValueError("Required parameters are missing")
    for parameter in parameters.values():
        if parameter.kind != "actor_options" or parameter.fallback_option_parameter is None:
            continue
        supplied = {selection.id for selection in selections}
        if parameter.id not in supplied and parameter.fallback_option_parameter not in supplied and require != "provided":
            raise ValueError("Per-recipient options or a fallback option are required")
    return True


def validate_intent(pack, intent):
    definition = next(
        (d for d in pack.definitions if d.id == intent.definition_id), None
    )
    if not definition or intent.trigger_id not in {t.id for t in definition.triggers}:
        raise ValueError("Intent definition or trigger is unknown")
    return validate_selections(
        definition, intent.trigger_id, intent.selections, require="declaration"
    )


def validate_bound_resume(pack, before, after, *, live_revision, live_control_version):
    from .rule_protocol import validate_resume

    validate_resume(
        before,
        after,
        live_revision=live_revision,
        live_control_version=live_control_version,
    )
    mechanics = {s.id: s for s in pack.mechanics}
    definitions = {d.id: d for d in pack.definitions}
    for state in (before, after):
        for frame in state.frames:
            definition = definitions.get(frame.definition_id)
            if (
                not definition
                or definition.provenance.revision != frame.definition_revision
            ):
                raise ValueError("Pinned event definition is unavailable")
        frames = {f.id: f for f in state.frames}
        for frame in state.frames:
            definition = definitions[frame.definition_id]
            matches = [t.id for t in definition.triggers if t.event == frame.event]
            trigger_id = frame.trigger_id or (matches[0] if len(matches) == 1 else None)
            if trigger_id not in {t.id for t in definition.triggers}:
                raise ValueError("Event trigger binding is ambiguous or unknown")
            # Pending windows may still be collecting late parameters.
            validate_selections(
                definition, trigger_id, frame.selections, require="declaration"
            )
        for window in state.windows:
            spec = mechanics.get(window.spec_id)
            if not isinstance(spec, m.DecisionWindow):
                raise ValueError("Window specification is unknown")
            frame = frames[window.event_id]
            if (
                frame.definition_id not in spec.applies_to
                or set(window.offered_choices) != set(spec.choices)
                or window.decline_choice != spec.decline
                or window.resume_program != spec.resume_program
                or window.information != spec.information
            ):
                raise ValueError("Window offer disagrees with its bound specification")
            if window.answer and window.answer.choice != window.decline_choice:
                definition = definitions[frame.definition_id]
                matches = [t.id for t in definition.triggers if t.event == frame.event]
                trigger_id = frame.trigger_id or (
                    matches[0] if len(matches) == 1 else None
                )
                combined = frame.selections + window.answer.selections
                validate_selections(definition, trigger_id, combined)
                for selection in combined:
                    if selection.value.kind == "token":
                        token = next(
                            (t for t in state.tokens if t.id == selection.value.value),
                            None,
                        )
                        if not token or token.holder_actor_id != window.actor_id:
                            raise ValueError("Selected token is not held by this actor")
        counts = {}
        for token in state.tokens:
            spec = mechanics.get(token.spec_id)
            if not isinstance(spec, m.Token) or spec.value_kind != token.kind:
                raise ValueError(
                    "Token state has an unknown or incompatible specification"
                )
            if token.state == "available":
                key = (token.spec_id, token.holder_actor_id)
                counts[key] = counts.get(key, 0) + 1
                if counts[key] > spec.per_holder_maximum:
                    raise ValueError("Holder token quota exceeded")
        for task in state.tasks:
            spec = mechanics.get(task.spec_id)
            if not isinstance(spec, m.Workflow) or task.phase not in {
                p.id for p in spec.phases
            }:
                raise ValueError("Task phase has no workflow specification")
            if (task.phase in spec.terminals) != (
                task.status in {"completed", "interrupted"}
            ):
                raise ValueError("Task phase and terminal status disagree")
    for old in before.tokens:
        current = next(t for t in after.tokens if t.id == old.id)
        if (
            current.holder_actor_id != old.holder_actor_id
            and not mechanics[old.spec_id].transferable
        ):
            raise ValueError("Token specification forbids transfer")
    for old in before.tasks:
        current = next(t for t in after.tasks if t.id == old.id)
        if current.phase != old.phase:
            spec = mechanics[old.spec_id]
            if not any(
                t.source == old.phase
                and t.destination == current.phase
                and t.event == current.last_transition
                for t in spec.transitions
            ):
                raise ValueError("Workflow cannot make this phase transition")
    return True


def inspect_pack(raw):
    pack = RulePack.model_validate(raw)
    unresolved = [
        e.id
        for s in pack.mechanics
        if isinstance(s, m.ExternalCatalogue)
        for e in s.entries
        if e.resolution == "unresolved"
    ]
    return dict(
        schema_version=VERSION,
        pack_id=pack.id,
        schema_valid=True,
        semantic_validation=True,
        context_types_validated=True,
        context_runtime_bindings_verified=False,
        external_dependencies_verified=False,
        execution_ready=False,
        runtime_binding="not_connected",
        unresolved_external_dependencies=unresolved,
        mechanisms=sorted({s.kind for s in pack.mechanics}),
        definitions=[
            dict(
                id=d.id,
                source_review=d.provenance.review,
                mechanics=d.mechanic_ids,
                required_operations=sorted(
                    {s.type for p in d.programs for s in v1.walk_steps(p.steps)}
                ),
                whole_rule_verified=False,
            )
            for d in pack.definitions
        ],
    )


for model in (Branch, Each, EachArea, Repeat, Program, RulePack):
    model.model_rebuild()
