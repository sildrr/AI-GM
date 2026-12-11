"""Register battle spells in base level order."""

from .cantrips import (
    areas as cantrip_areas,
    attacks as cantrip_attacks,
    effects as cantrip_effects,
)
from .level_01 import (
    areas as level01_areas,
    attacks as level01_attacks,
    command as level01_command,
    effects as level01_effects,
    familiar as level01_familiar,
    hex as level01_hex,
    mark as level01_mark,
    weapon as level01_weapon,
)
from .level_02 import (
    areas as level02_areas,
    attacks as level02_attacks,
    conditions as level02_conditions,
    prayer as level02_prayer,
    terrain as level02_terrain,
    effects as level02_effects,
    illusions as level02_illusions,
    step as level02_step,
    weapon as level02_weapon,
)
from .level_03 import (
    areas as level03_areas,
    conditions as level03_conditions,
    conjurations as level03_conjurations,
    effects as level03_effects,
    dispel as level03_dispel,
    fey as level03_fey,
    guardians as level03_guardians,
    hazards as level03_hazards,
    support as level03_support,
    undead as level03_undead,
    weapons as level03_weapons,
)
from .level_04 import areas as level04_areas, effects as level04_effects
from .level_04 import auras as level04_auras
from .level_04 import behavior as level04_behavior
from .level_04 import control as level04_control
from .level_04 import freedom as level04_freedom
from .level_04 import insects as level04_insects
from .level_04 import polymorph as level04_polymorph
from .level_04 import protection as level04_protection
from .level_04 import spirits as level04_spirits
from .level_04 import tentacles as level04_tentacles
from .level_04 import vine as level04_vine
from .level_04 import fire_wall as level04_fire_wall
from .level_05 import (
    areas as level05_areas,
    celestial as level05_celestial,
    control as level05_control,
    hand as level05_hand,
    strikes as level05_strikes,
    zones as level05_zones,
    clouds as level05_clouds,
    dragon as level05_dragon,
    effects as level05_effects,
    quiver as level05_quiver,
    telekinesis as level05_telekinesis,
)
from .level_06 import (
    areas as level06_areas, control as level06_control, effects as level06_effects,
    freezing as level06_freezing, globe as level06_globe, rays as level06_rays,
    summons as level06_summons, walls as level06_walls,
)
from .level_07 import effects as level07_effects
from .level_07 import areas as level07_areas
from .level_07 import conjurations as level07_conjurations
from .level_07 import prismatic as level07_prismatic
from .level_08 import effects as level08_effects
from .level_08 import compulsion as level08_compulsion
from .level_08 import protection as level08_protection
from .level_08 import terrain as level08_terrain
from .level_08 import animal_shapes as level08_animal_shapes
from .level_08 import areas as level08_areas
from .level_08 import clouds as level08_clouds
from .level_09 import areas as level09_areas
from .level_09 import effects as level09_effects
from .level_09 import prismatic as level09_prismatic
from .level_09 import words as level09_words

SPELL_ACTIONS = (
    *cantrip_areas.ACTIONS,
    *cantrip_attacks.ACTIONS,
    *cantrip_effects.ACTIONS,
    *level01_areas.ACTIONS,
    *level01_attacks.ACTIONS,
    *level01_command.ACTIONS,
    *level01_effects.ACTIONS,
    *level01_familiar.ACTIONS,
    *level01_hex.ACTIONS,
    *level01_mark.ACTIONS,
    *level01_weapon.ACTIONS,
    *level02_areas.ACTIONS,
    *level02_attacks.ACTIONS,
    *level02_conditions.ACTIONS,
    *level02_prayer.ACTIONS,
    *level02_terrain.ACTIONS,
    *level02_effects.ACTIONS,
    *level02_illusions.ACTIONS,
    *level02_step.ACTIONS,
    *level02_weapon.ACTIONS,
    *level03_areas.ACTIONS,
    *level03_conditions.ACTIONS,
    *level03_conjurations.ACTIONS,
    *level03_effects.ACTIONS,
    *level03_dispel.ACTIONS,
    *level03_fey.ACTIONS,
    *level03_guardians.ACTIONS,
    *level03_hazards.ACTIONS,
    *level03_support.ACTIONS,
    *level03_undead.ACTIONS,
    *level03_weapons.ACTIONS,
    *level04_areas.ACTIONS,
    *level04_auras.ACTIONS,
    *level04_behavior.ACTIONS,
    *level04_control.ACTIONS,
    *level04_effects.ACTIONS,
    *level04_freedom.ACTIONS,
    *level04_insects.ACTIONS,
    *level04_polymorph.ACTIONS,
    *level04_protection.ACTIONS,
    *level04_spirits.ACTIONS,
    *level04_tentacles.ACTIONS,
    *level04_vine.ACTIONS,
    *level04_fire_wall.ACTIONS,
    *level05_areas.ACTIONS,
    *level05_celestial.ACTIONS,
    *level05_control.ACTIONS,
    *level05_hand.ACTIONS,
    *level05_strikes.ACTIONS,
    *level05_zones.ACTIONS,
    *level05_clouds.ACTIONS,
    *level05_dragon.ACTIONS,
    *level05_effects.ACTIONS,
    *level05_quiver.ACTIONS,
    *level05_telekinesis.ACTIONS,
    *level06_areas.ACTIONS,
    *level06_effects.ACTIONS,
    *level06_control.ACTIONS,
    *level06_freezing.ACTIONS,
    *level06_globe.ACTIONS,
    *level06_rays.ACTIONS,
    *level06_summons.ACTIONS,
    *level06_walls.ACTIONS,
    *level07_effects.ACTIONS,
    *level07_areas.ACTIONS,
    *level07_conjurations.ACTIONS,
    *level07_prismatic.ACTIONS,
    *level08_effects.ACTIONS,
    *level08_compulsion.ACTIONS,
    *level08_protection.ACTIONS,
    *level08_terrain.ACTIONS,
    *level08_animal_shapes.ACTIONS,
    *level08_areas.ACTIONS,
    *level08_clouds.ACTIONS,
    *level09_areas.ACTIONS,
    *level09_effects.ACTIONS,
    *level09_prismatic.ACTIONS,
    *level09_words.ACTIONS,
)
SPELL_BUFFS = (
    *cantrip_attacks.BUFFS,
    *cantrip_effects.BUFFS,
    *level01_areas.BUFFS,
    *level01_attacks.BUFFS,
    *level01_command.BUFFS,
    *level01_effects.BUFFS,
    *level01_hex.BUFFS,
    *level01_mark.BUFFS,
    *level02_areas.BUFFS,
    *level02_attacks.BUFFS,
    *level02_conditions.BUFFS,
    *level02_terrain.BUFFS,
    *level02_effects.BUFFS,
    *level02_illusions.BUFFS,
    *level02_weapon.BUFFS,
    *level03_conditions.BUFFS,
    *level03_conjurations.BUFFS,
    *level03_effects.BUFFS,
    *level03_fey.BUFFS,
    *level03_guardians.BUFFS,
    *level03_hazards.BUFFS,
    *level03_support.BUFFS,
    *level03_undead.BUFFS,
    *level03_weapons.BUFFS,
    *level04_areas.BUFFS,
    *level04_auras.BUFFS,
    *level04_behavior.BUFFS,
    *level04_control.BUFFS,
    *level04_effects.BUFFS,
    *level04_freedom.BUFFS,
    *level04_insects.BUFFS,
    *level04_polymorph.BUFFS,
    *level04_protection.BUFFS,
    *level04_spirits.BUFFS,
    *level04_tentacles.BUFFS,
    *level04_vine.BUFFS,
    *level05_areas.BUFFS,
    *level05_control.BUFFS,
    *level05_hand.BUFFS,
    *level05_strikes.BUFFS,
    *level05_zones.BUFFS,
    *level05_clouds.BUFFS,
    *level05_quiver.BUFFS,
    *level05_telekinesis.BUFFS,
    *level06_effects.BUFFS,
    *level06_control.BUFFS,
    *level06_freezing.BUFFS,
    *level06_rays.BUFFS,
    *level06_summons.BUFFS,
    *level07_effects.BUFFS,
    *level08_effects.BUFFS,
    *level08_animal_shapes.BUFFS,
    *level08_clouds.BUFFS,
    *level07_prismatic.BUFFS,
    *level08_compulsion.BUFFS,
    *level08_protection.BUFFS,
    *level08_terrain.BUFFS,
    *level09_effects.BUFFS,
)
SPELL_DECISIONS = (
    *level01_effects.DECISIONS,
    *level03_effects.DECISIONS,
)
SPELL_RULES = (
    *level01_effects.RULES,
    *level01_weapon.RULES,
)
TRIGGERED_SPELL_RANKS = {
    **level01_attacks.TRIGGERED_RANKS,
    **level01_weapon.TRIGGERED_RANKS,
    **level02_weapon.TRIGGERED_RANKS,
    **level03_effects.TRIGGERED_RANKS,
    **level03_weapons.TRIGGERED_RANKS,
    **level04_control.TRIGGERED_RANKS,
    **level05_strikes.TRIGGERED_RANKS,
}
