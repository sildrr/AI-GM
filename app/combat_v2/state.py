"""Serializable battle data. Executable functions stay in the registry."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Position(Record):
    x: int
    y: int

    def key(self):
        return self.x, self.y


class RetreatPlan(Record):
    hp_at_most: int = Field(ge=0, le=10000)
    cells: list[Position] = Field(min_length=1, max_length=12)


class EnemyTactics(Record):
    priority_targets: list[str] = Field(default_factory=list, max_length=12)
    retreat: RetreatPlan | None = None


class MetamagicChoice(Record):
    id: str
    targets: list[str] = Field(default_factory=list, max_length=20)
    from_type: str | None = None
    to_type: str | None = None


class BattleItem(Record):
    name: str
    quantity: int = Field(ge=0)
    effect: Literal["heal", "scroll", "ammunition", "throw-save", "healers-kit", "feat-poison", "chef-treat"]
    definition_id: str | None = None
    dice: int = 0
    sides: int = 0
    bonus: int = 0
    spell: str | None = None
    reach: int = 0
    saving_throw: str | None = None
    damage_type: str | None = None
    expires_round: int | None = None


class Creature(Record):
    id: str
    name: str
    controller: str
    side: str
    location: Position
    model_controlled: bool = False
    tactics: EnemyTactics = Field(default_factory=EnemyTactics)
    retreated: bool = False
    classes: dict[str, int] = Field(default_factory=dict)
    hp: int = Field(ge=0)
    max_hp: int = Field(gt=0)
    temp_hp: int = Field(default=0, ge=0)
    temp_hp_source: str | None = None
    initiative: int = 0
    ability_scores: dict[str, int] = Field(default_factory=dict)
    ac: int = Field(ge=0)
    speed: int = Field(default=30, ge=0)
    movement: int = Field(default=30, ge=0)
    movement_spent: int = Field(default=0, ge=0)
    walked_this_turn: int = Field(default=0, ge=0)
    sentinel_stopped: bool = False
    charge_origin: Position | None = None
    dashes: int = Field(default=0, ge=0)
    incapacitated: bool = False
    unconscious: bool = False
    actions: int = Field(default=1, ge=0)
    bonus_actions: int = Field(default=1, ge=0)
    reactions: int = Field(default=1, ge=0)
    spell_slots: dict[str, int] = Field(default_factory=dict)
    spell_slot_maxima: dict[str, int] = Field(default_factory=dict)
    resources: dict[str, int] = Field(default_factory=dict)
    feature: list[str] = Field(default_factory=list)
    buff: list["Effect"] = Field(default_factory=list)
    saves: dict[str, int] = Field(default_factory=dict)
    skills: dict[str, int] = Field(default_factory=dict)
    hidden: "Hidden | None" = None
    spell_attack: int = 0
    spell_dc: int = Field(default=13, gt=0)
    spell_modifier: int = 3
    size: int = Field(default=2, ge=0, le=5)
    darkvision: int = Field(default=0, ge=0)
    altitude: int = Field(default=0, ge=0)
    natural_flight: int = Field(default=0, ge=0)
    prone: bool = False
    haste_action: int = Field(default=0, ge=0, le=1)
    in_antimagic: bool = False
    disintegrated: bool = False
    concentration: str | None = None
    summoner: str | None = None
    familiar: bool = False
    expires_on_summoner_long_rest: bool = False
    creature_type: str = "unknown"
    challenge_rating: float | None = Field(default=None, ge=0, le=30)
    wizard_school: Literal["evoker", "illusionist", "abjurer", "diviner"] | None = None
    wizard_spells: list[str] = Field(default_factory=list)
    spell_ability: Literal["str", "dex", "con", "int", "wis", "cha"] = "int"
    mastered_spells: list[str] = Field(default_factory=list)
    signature_spells: list[str] = Field(default_factory=list)
    portent: list[Annotated[int, Field(ge=1, le=20)]] = Field(
        default_factory=list, max_length=3
    )
    arcane_ward_hp: int | None = Field(default=None, ge=0)
    armor_worn: bool = False
    heavy_armor: bool = False
    shield_worn: bool = False
    fighting_styles: list[str] = Field(default_factory=list)
    items: dict[str, BattleItem] = Field(default_factory=dict)
    hand_weapons: dict[str, str] | None = None
    blindsight: int = Field(default=0, ge=0)
    warlock_patron: str | None = None
    cleric_domain: str | None = None
    paladin_oath: str | None = None
    barbarian_subclass: str | None = None
    barbarian_aspect: str | None = None
    barbarian_attacks: int = Field(default=0, ge=0, le=1)
    fighter_subclass: str | None = None
    fighter_attacks: int = Field(default=0, ge=0, le=3)
    fighter_surge_actions: int = Field(default=0, ge=0, le=1)
    fighter_charge_ready: bool = False
    fighter_war_magic: bool = False
    fighter_moved_straight: bool = False
    fighter_spells: list[str] = Field(default_factory=list)
    fighter_maneuvers: list[str] = Field(default_factory=list)
    fighter_maneuver_ability: Literal["str", "dex"] = "str"
    fighter_bonds: list[str] = Field(default_factory=list)
    fighter_unavailable_weapons: list[str] = Field(default_factory=list)
    heroic_inspiration: bool = False
    combat_prowess_used: bool = False
    used_until_turn_start: list[str] = Field(default_factory=list)
    offense_ability: Literal["str", "dex"] | None = None
    telekinetic_ability: Literal["int", "wis", "cha"] | None = None
    sleep_immune: bool = False
    ranger_subclass: str | None = None
    ranger_prey: Literal["colossus-slayer", "horde-breaker"] = "colossus-slayer"
    ranger_defense: Literal["escape-the-horde", "multiattack-defense"] = (
        "multiattack-defense"
    )
    ranger_iron_mind: Literal["int", "cha"] | None = None
    ranger_companion_form: Literal["land", "sea", "sky"] = "land"
    ranger_companion_damage: Literal["bludgeoning", "piercing", "slashing"] | None = (
        None
    )
    ranger_companion_hp: int | None = Field(default=None, ge=0)
    ranger_beast: Literal["land", "sea", "sky"] | None = None
    ranger_restore_round: int | None = None
    ranger_trail: list[Position] = Field(default_factory=list)
    ranger_attacks: int = Field(default=0, ge=0, le=1)
    ranger_leapt: bool = False
    climb_speed: int = Field(default=0, ge=0)
    rogue_subclass: str | None = None
    rogue_poisoner_kit: bool = False
    rogue_thieves_tools: bool = False
    rogue_stolen_spells: list[str] = Field(default_factory=list)
    rogue_blocked_spells: list[str] = Field(default_factory=list)
    bard_college: str | None = None
    bard_attacks: int = Field(default=0, ge=0, le=1)
    bard_used_cantrip: bool = False
    skill_proficiencies: list[str] = Field(default_factory=list)
    monk_subclass: str | None = None
    monk_attacks: int = Field(default=0, ge=0, le=1)
    sorcerer_subclass: str | None = None
    sorcerer_affinity: str | None = None
    sorcerer_spells: list[str] = Field(default_factory=list)
    metamagic: list[str] = Field(default_factory=list)
    created_slots: dict[str, int] = Field(default_factory=dict)
    extended_concentration: str | None = None
    sense_previous: list[dict] | None = None
    paladin_attacks: int = Field(default=0, ge=0, le=1)
    cleric_blessing: str | None = None
    cleric_wish_lockout: int = Field(default=0, ge=0, le=8)
    fiend_resistance: str | None = None
    pact_weapon: str | None = None
    pact_attacks: int = Field(default=0, ge=0, le=2)
    invocations: dict[str, list[str]] = Field(default_factory=dict)
    arcanum: list[str] = Field(default_factory=list)
    prayer_received: bool = False
    resource_maxima: dict[str, int] = Field(default_factory=dict)
    short_rest_recovery: dict[str, int] = Field(default_factory=dict)
    hit_dice: int = Field(default=0, ge=0)
    hit_die: int = Field(default=8, ge=2)
    true_sight: int = Field(default=0, ge=0)
    magic_darkvision: bool = False
    magic_resistance: bool = False
    banished: bool = False
    death_successes: int = Field(default=0, ge=0, le=3)
    death_failures: int = Field(default=0, ge=0, le=3)
    stable: bool = False
    dead: bool = False
    died_round: int | None = None
    summon_spell: str | None = None
    summon_illusory: bool = False
    summon_cast: str | None = None
    summon_rank: int = Field(default=0, ge=0, le=9)
    summon_option: str | None = None
    summon_expires_round: int | None = None
    summon_attacks: int = Field(default=0, ge=0)
    flyby: bool = False
    swim_speed: int = Field(default=0, ge=0)
    druid_circle: Literal["land", "moon", "sea", "stars"] | None = None
    druid_land: Literal["arid", "polar", "temperate", "tropical"] | None = None
    druid_fury: Literal["potent", "primal"] | None = None
    druid_spells: list[str] = Field(default_factory=list)
    star_map_held: bool = False
    star_omen: Literal["weal", "woe"] | None = None
    condition_immunities: list[str] = Field(default_factory=list)
    damage_immunities: list[str] = Field(default_factory=list)
    damage_vulnerabilities: list[str] = Field(default_factory=list)
    damage_resistances: list[str] = Field(default_factory=list)
    form: "WolfForm | None" = None
    beast_form: "BeastForm | None" = None
    ritual: "Ritual | None" = None
    weapons: dict[str, "Weapon"] = Field(default_factory=dict)
    mastered_weapons: list[str] = Field(default_factory=list)
    light_starters: dict[str, bool] = Field(default_factory=dict)
    polearm_starters: list[str] = Field(default_factory=list)
    elemental_adept: list[str] = Field(default_factory=list)
    feat_spell_abilities: dict[str, str] = Field(default_factory=dict)
    feat_spell_payments: dict[str, list[str]] = Field(default_factory=dict)
    energy_resistance: list[str] = Field(default_factory=list)
    poison_ability: Literal["dex", "int"] | None = None
    poisoned_weapons: dict[str, int] = Field(default_factory=dict)
    poisoned_ammunition: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_counters(self):
        from app.creature_types import validate

        validate(self.creature_type)
        if self.hp > self.max_hp:
            raise ValueError("HP exceeds maximum")
        if any(
            value < 0
            for value in [*self.resources.values(), *self.spell_slots.values()]
        ):
            raise ValueError("Negative resource count")
        return self


class Weapon(Record):
    id: str
    kind: Literal["weapon", "unarmed", "spell"] = "weapon"
    mode: Literal["melee", "ranged"] = "melee"
    base_id: str | None = None
    instance_id: str | None = None
    attack_ability: Literal["str", "dex", "con", "int", "wis", "cha"] | None = None
    damage_type: str | None = None
    finesse: bool = False
    reach: int = Field(default=5, ge=0)
    normal_reach: int | None = Field(default=None, ge=0)
    hands: int = Field(default=1, ge=1, le=2)
    thrown: bool = False
    attack_bonus: int = 0
    damage_dice: int = Field(default=1, ge=0)
    damage_sides: int = Field(default=8, ge=2, le=100)
    damage_bonus: int = 0
    bonus_damage: list["DamageDie"] = Field(default_factory=list)
    magical: bool = False
    attuned_to: str | None = None
    pact_owner: str | None = None
    pack_tactics: bool = False
    topple_medium: bool = False


class WolfForm(Record):
    ac: int
    speed: int
    size: int
    darkvision: int
    natural_flight: int = 0
    skills: dict[str, int] | None = None
    physical_scores: dict[str, int]
    saves: dict[str, int]
    weapons: dict[str, Weapon]
    expires_round: int | None = None


class BeastStatistics(Record):
    ac: int
    speed: int
    size: int
    ability_scores: dict[str, int]
    weapons: dict[str, Weapon]
    saves: dict[str, int] = Field(default_factory=dict)
    skills: dict[str, int] = Field(default_factory=dict)
    classes: dict[str, int] = Field(default_factory=dict)
    feature: list[str] = Field(default_factory=list)
    fighting_styles: list[str] = Field(default_factory=list)
    damage_resistances: list[str] = Field(default_factory=list)
    damage_immunities: list[str] = Field(default_factory=list)
    damage_vulnerabilities: list[str] = Field(default_factory=list)
    condition_immunities: list[str] = Field(default_factory=list)
    armor_worn: bool = False
    heavy_armor: bool = False
    shield_worn: bool = False
    darkvision: int = 0
    blindsight: int = 0
    true_sight: int = 0
    natural_flight: int = 0
    climb_speed: int = 0
    swim_speed: int = 0
    flyby: bool = False
    magic_darkvision: bool = False
    magic_resistance: bool = False


class BeastForm(Record):
    name: str
    original: BeastStatistics
    effect_id: str


class Ritual(Record):
    id: str
    started_round: int
    maintained_round: int
    rounds: int = 1
    purpose: str | None = None
    slot: int = Field(default=1, ge=1, le=9)
    target_ids: list[str] = Field(default_factory=list, max_length=5)
    point: Position | None = None
    companion_point: Position | None = None
    option: str | None = None
    dice_count: int | None = None


class Effect(Record):
    instance_id: str
    definition_id: str
    source_id: str
    started_round: int | None = None
    path_power: str | None = None
    travel_spent: bool = False
    fanatical_spent: bool = False
    expires_on_owner_turn_start: bool = False
    expires_on_source_turn_start: bool = False
    expires_on_source_turn_end: bool = False
    expires_on_target_turn_end: bool = False
    expires_round: int | None = None
    concentration_id: str | None = None
    dc: int | None = None
    spell_id: str | None = None
    spell_rank: int | None = Field(default=None, ge=0, le=9)
    skill: str | None = None
    option: str | None = None
    direction: list[float] | None = Field(default=None, min_length=2, max_length=2)
    command_point: Position | None = None
    spell_source_point: Position | None = None
    spell_source_altitude: int = 0
    successes: int = 0
    failures: int = 0
    points: list[Position] = Field(default_factory=list)
    target_ids: list[str] = Field(default_factory=list)
    metamagic: list[MetamagicChoice] = Field(default_factory=list)
    surge_save_disadvantage: bool = False


class Hidden(Record):
    dc: int
    from_ids: list[str]


class ObjectTransition(Record):
    from_state: str
    to_state: str


class BattleObject(Record):
    id: str
    name: str
    location: Position
    hp: int | None = Field(default=None, ge=0)
    max_hp: int | None = Field(default=None, ge=0)
    ac: int = Field(default=15, ge=0)
    condition: str = "intact"
    kind: Literal["object", "door", "mechanism", "container"] = "object"
    interactions: dict[str, ObjectTransition] = Field(default_factory=dict)
    interaction_dc: int = Field(default=15, ge=1)
    blocks_movement: bool = False
    blocks_sight: bool = False
    height: int = Field(default=5, ge=0)
    size: int = Field(default=2, ge=0, le=5)
    covered: bool = False
    carried_by: str | None = None
    magical: bool = False
    anchored: bool = False
    magical_force: bool = False
    structure: bool = False
    map_obstacle_id: str | None = None
    damage_immunities: list[str] = Field(default_factory=list)
    damage_vulnerabilities: list[str] = Field(default_factory=list)
    payload: Effect | None = None
    water_gallons: int = Field(default=0, ge=0)
    water_capacity_gallons: int | None = Field(default=None, ge=0)
    weapon_owner: str | None = None
    weapon_key: str | None = None
    flammable: bool = False
    burning: bool = False
    cells: list[Position] = Field(default_factory=list)
    supports_ground: bool = False
    expires_round: int | None = Field(default=None, ge=1)
    light: list[Effect] = Field(default_factory=list)

    @property
    def footprint(self):
        return self.cells or [self.location]


class HexCell(Record):
    location: Position
    height: int | float = 0
    brightness: Literal["dark", "dim", "bright"] = "bright"
    surface: str = "normal"


class Zone(Record):
    effect: Effect
    cells: list[Position]
    protected: list[str] = Field(default_factory=list)
    center: Position | None = None
    endpoint: Position | None = None
    altitude: int = Field(default=0, ge=0, le=300)
    radius: int | None = Field(default=None, gt=0)
    damage_dice: int = Field(default=0, ge=0)
    maximized: bool = False
    created_round: int = Field(default=1, ge=1)
    created_turn: str | None = None
    known_to: list[str] = Field(default_factory=list)
    burning_cells: dict[str, int] = Field(default_factory=dict)
    burning_turns: dict[str, str] = Field(default_factory=dict)


AttackStage = Literal["build", "roll", "miss", "hit", "final", "resolve", "damage", "complete"]


class ActionFrame(Record):
    dimensional_travel: bool = False
    spell_source_point: Position | None = None
    spell_source_altitude: int = 0
    id: str
    actor_id: str
    use_haste: bool = False
    reflected: bool = False
    paladin_channel_save: bool = False


class DamageDie(Record):
    damage_type: str
    sides: int = Field(ge=2, le=100)


class AttackFrame(ActionFrame):
    poisoned_projectile_until: int = 0
    kind: Literal["attack"] = "attack"
    reaction: bool = False
    opportunity: bool = False
    free_strike: bool = False
    weapon_use: Literal["melee", "ranged", "thrown"] | None = None
    two_handed: bool | None = None
    thrown_released: bool = False
    generated_ammunition: bool = False
    confused_strike: bool = False
    cunning_strikes: list[
        Literal["poison", "trip", "withdraw", "daze", "knockout", "obscure", "stealth"]
    ] = Field(default_factory=list, max_length=2)
    rogue_sneak: bool = False
    rogue_sneak_dice: int = Field(default=0, ge=0)
    rogue_hidden: Hidden | None = None
    mastery_override: Literal["push", "sap", "slow"] | None = None
    fighter_maneuver: str | None = None
    fighter_maneuver_die: int | None = None
    fighter_finished: bool = False
    fighter_warded: bool = False
    orb_can_jump: bool = False
    orb_origin_altitude: int = 0
    level_one_resolved: bool = False
    spell_fizzled: bool = False
    ranger_finished: bool = False
    ranger_shadow_dodge: bool = False
    ranger_dreadful_strike: bool = False
    ranger_beast_charge: bool = False
    rogue_bonus_blade: bool = False
    reckless: bool | None = None
    brutal_strikes: list[
        Literal["forceful", "hamstring", "staggering", "sundering"]
    ] = Field(default_factory=list, max_length=2)
    monk_flurry: bool = False
    monk_harm: bool = False
    monk_technique: str | None = None
    attack_ac_bonus: int = 0
    ignores_cover: bool = False
    dropped_target: bool = False
    charger_push: bool = False
    defense_owner: str | None = None
    retaliated: list[str] = Field(default_factory=list)
    secondary_target_id: str | None = None
    smite_cast: bool = False
    smite_dice: int = Field(default=0, ge=0)
    mastery: bool | None = None
    push_distance: Literal[0, 5, 10] = 10
    cleave_target_id: str | None = None
    extra_attack: Literal["light", "cleave", "war_priest", "dual_wielder", "polearm"] | None = None
    spell_weapon: Weapon | None = None
    spell_id: str | None = None
    overchannel: bool = False
    spell_rank: int | None = Field(default=None, ge=0, le=9)
    damage_choice: str | None = None
    pact_charisma: bool = True
    attack_origin_id: str | None = None
    attack_origin_point: Position | None = None
    primal_type: Literal["cold", "fire", "lightning", "thunder"] | None = None
    lunar_bonus: bool = True
    forced_path: list[Position] = Field(default_factory=list)
    advantage: bool = False
    disadvantage: bool = False
    target_id: str
    weapon_id: str
    stage: AttackStage = "build"
    next_hook: int = 0
    critical_min: int = 20
    natural: int | None = None
    total: int = 0
    critical: bool = False
    hit: bool = False
    extra_damage: list[int] = Field(default_factory=list)
    typed_damage: list[DamageDie] = Field(default_factory=list)
    halve_damage: bool = False
    exile_target: bool = False
    psychic_damage: bool = False


class MoveFrame(ActionFrame):
    ignored_opportunity: list[str] = Field(default_factory=list)
    kind: Literal["move"] = "move"
    path: list[Position]
    turned: bool = False
    jump_cost: int | None = Field(default=None, ge=1)
    free_movement: int | None = Field(default=None, ge=0)
    compulsion_effect_id: str | None = None
    confused_movement: bool = False
    altitude: int | None = Field(default=None, ge=0, le=300)
    index: int = 0
    offered: list[str] = Field(default_factory=list)
    weapon_id: str | None = None


class MonkStrike(Record):
    target: str
    mode: Literal["damage", "grapple", "shove", "prone", "heal"] = "damage"
    damage_type: str | None = None
    technique: Literal["addle", "push", "topple"] | None = None
    condition: (
        Literal["blinded", "deafened", "paralyzed", "poisoned", "stunned"] | None
    ) = None


class CastFrame(ActionFrame):
    war_caster: bool = False
    item_id: str | None = None
    replace_attack: bool = False
    orb_targets: list[str] = Field(default_factory=list)
    sanctuary_targets: list[str] = Field(default_factory=list)
    light_points: list[Position] = Field(default_factory=list, max_length=4)
    area_points: list[Position] = Field(default_factory=list, max_length=10)
    independent_summon: bool = False
    ranger_shared_target: str | None = None
    kind: Literal["cast"] = "cast"
    rogue_ambush: list[str] = Field(default_factory=list)
    rogue_theft_offered: list[str] = Field(default_factory=list)
    rogue_spell_protected: list[str] = Field(default_factory=list)
    barb_path: list[Position] = Field(default_factory=list, max_length=60)
    path_power: str | None = None
    long_travel: bool = False
    travel_allies: dict[str, Position] = Field(default_factory=dict, max_length=6)
    through_gaze: bool = False
    through_duplicate: bool = False
    quickened: bool = False
    monk_strikes: list[MonkStrike] = Field(default_factory=list, max_length=3)
    monk_mercy_used: bool = False
    metamagic: list[MetamagicChoice] = Field(default_factory=list, max_length=4)
    metamagic_used: list[str] = Field(default_factory=list)
    free_metamagic: str | None = None
    spell_range_kind: str = "point"
    spell_sniper: bool = False
    silent_metamagic: bool = False
    surge_save_disadvantage: bool = False
    surge_max_damage: bool = False
    paid_slot: int | None = None
    allocations: dict[str, int] = Field(default_factory=dict)
    shape_choices: dict[str, str] = Field(default_factory=dict)
    altitude: int | None = Field(default=None, ge=0, le=300)
    psychic_damage: bool = False
    effect_index: int = 0
    spell_id: str | None = None
    overchannel: bool = False
    recover_slot: int | None = Field(default=None, ge=1, le=5)
    option: str | None = None
    payment: str | None = None
    secondary_target_id: str | None = None
    companion_point: Position | None = None
    protected: list[str] = Field(default_factory=list)
    targets: list[str] = Field(default_factory=list)
    point: Position | None = None
    slot: int = Field(default=0, ge=0, le=9)
    dice_count: int | None = Field(default=None, ge=1)
    stage: Literal["build", "counter", "resolve", "canceled", "complete"] = "build"
    offered: list[str] = Field(default_factory=list)
    missile_targets: list[str] = Field(default_factory=list)


class UtilityFrame(ActionFrame):
    kind: Literal["utility"] = "utility"
    target_id: str | None = None
    skill: (
        Literal[
            "stealth",
            "perception",
            "investigation",
            "athletics",
            "acrobatics",
            "intimidation",
            "persuasion",
            "deception",
            "performance",
        ]
        | None
    ) = None
    interaction: str | None = None


Frame = Annotated[
    AttackFrame | MoveFrame | CastFrame | UtilityFrame, Field(discriminator="kind")
]


class Window(Record):
    target_ids: list[str] = Field(default_factory=list)
    id: str
    rule_id: str
    owner_id: str
    controller: str
    attack_id: str
    revision: int
    subject_id: str | None = None
    purpose: str | None = None
    option: str | None = None


class PendingAction(Record):
    action_id: str
    frame: Frame
    parent: "PendingAction | None" = None
    window: Window | None = None


class DeferredTest(Record):
    window: Window
    operation: Literal["act", "answer", "end_turn", "initiative"]
    arguments: dict
    controller: str
    base_revision: int
    rolls: list[list[int]] = Field(default_factory=list)
    answers: list[bool | str] = Field(default_factory=list)


class BattleState(Record):
    id: str
    version: Literal["combat-v2.1"] = "combat-v2.1"
    revision: int = 0
    turn_index: int = 0
    round: int = 1
    order: list[str]
    opening_started: list[str] = Field(default_factory=list)
    opening_done: list[str] = Field(default_factory=list)
    opening_extra_done: list[str] = Field(default_factory=list)
    opening_bonus: bool = False
    creatures: dict[str, Creature]
    objects: dict[str, BattleObject] = Field(default_factory=dict)
    cells: list[HexCell]
    terrain: dict | None = None
    pending: PendingAction | None = None
    reaction_moves: list[MoveFrame] = Field(default_factory=list)
    reaction_attacks: list[AttackFrame] = Field(default_factory=list)
    deferred_test: DeferredTest | None = None
    zones: list[Zone] = Field(default_factory=list)
    stormy: bool = False
    time_stop_owner: str | None = None
    time_stop_origin: Position | None = None
    time_stop_altitude: int = 0
    time_stop_turns: int = 0
    time_stop_reactions: dict[str, int] = Field(default_factory=dict)
    initiative_rolled: bool = False
    used_this_turn: list[str] = Field(default_factory=list)

    def command_source(self, unit):
        from .domination import command_source

        return command_source(self, unit)

    def controller_for(self, unit):
        return self.command_source(unit).controller

    def allied(self, first, second):
        return self.command_source(first).side == self.command_source(second).side

    @property
    def current(self):
        return self.creatures[self.order[self.turn_index]]

    @property
    def decision(self):
        if self.deferred_test:
            return self.deferred_test.window
        return self.pending.window if self.pending else None

    @model_validator(mode="before")
    @classmethod
    def restore_old_objects(cls, data):
        if not isinstance(data, dict) or not isinstance(data.get("objects"), dict):
            return data
        obsolete = {
            "illusion",
            "discerned_by",
            "illusory_shape",
            "reality_expires",
            "reality_owner",
        }
        objects = {}
        ended = set()
        for key, obj in data["objects"].items():
            if not isinstance(obj, dict) or not obsolete.intersection(obj):
                objects[key] = obj
                continue
            effect = obj.get("illusion") or {}
            if effect.get("concentration_id"):
                ended.add(effect["concentration_id"])
            if obj.get("reality_expires"):
                objects[key] = {
                    **{
                        field: value
                        for field, value in obj.items()
                        if field not in obsolete
                    },
                    "expires_round": obj["reality_expires"],
                    "supports_ground": obj.get("illusory_shape") == "bridge",
                }
            elif not effect:
                objects[key] = {
                    field: value
                    for field, value in obj.items()
                    if field not in obsolete
                }
        if ended:
            data = {
                **data,
                "creatures": {
                    key: (
                        {**unit, "concentration": None}
                        if isinstance(unit, dict) and unit.get("concentration") in ended
                        else unit
                    )
                    for key, unit in data["creatures"].items()
                },
            }
        return {**data, "objects": objects}

    @model_validator(mode="after")
    def validate_roster(self):
        if (
            not self.order
            or set(self.order) != self.creatures.keys()
            or len(self.order) != len(self.creatures)
            or not 0 <= self.turn_index < len(self.order)
        ):
            raise ValueError("Invalid initiative order")
        for collection in (self.creatures, self.objects):
            if any(key != value.id for key, value in collection.items()):
                raise ValueError("Entity ID does not match its key")
        positions = {cell.location.key() for cell in self.cells}
        if len(positions) != len(self.cells):
            raise ValueError("Duplicate hex cell")
        for entity in [*self.creatures.values(), *self.objects.values()]:
            if entity.location.key() not in positions:
                raise ValueError("Entity outside map")
        for obj in self.objects.values():
            footprint = {location.key() for location in obj.footprint}
            if len(footprint) != len(obj.footprint) or not footprint <= positions:
                raise ValueError("Invalid battle object footprint")
        return self
