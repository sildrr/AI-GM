"""Only the eight new §3.3 cantrips and the hooks they use."""

import pytest

from app.combat_v2.spells.cantrips.effects import (
    BLADE_WARD,
    DANCING,
    ENCHANTED,
    FLAME,
    FLAME_LIGHT,
    FROST,
    FROST_SLOW,
    HURL,
    LANTERN,
    MOVE_LIGHTS,
    NO_OPPORTUNITY,
    RESISTANCE,
    RESISTED,
    SHILLELAGH,
    SHOCK,
    WARDED,
    WISP,
    WISP_GLOW,
)
from app.combat_v2.effects import has, speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import brightness, sees_creature
from app.combat_v2.state import BattleObject, BattleState, Effect, HexCell, Weapon
from app.combat_v2.wizard import GREATER_INVISIBLE
from test_combat_v2_actions import advance, point, scene, use


def setup(*spells, rank=1, dark=False, extended=False):
    state, caster, enemy, ally = scene(*spells)
    caster.classes = {"druid": rank}
    caster.spell_ability = "wis"
    caster.ability_scores = {"str": 10, "wis": 18}
    caster.spell_attack = 7
    enemy.hp = enemy.max_hp = 100
    enemy.ac = 13
    enemy.weapons = {
        "rapier": Weapon(
            id="rapier", attack_bonus=6, damage_bonus=3, damage_type="piercing"
        )
    }
    if extended:
        state.cells = [
            HexCell(location=point(x, y)) for x in range(40) for y in range(4)
        ]
    if dark:
        for cell in state.cells:
            cell.brightness = "dark"
    return state, caster, enemy, ally


def roll(sides):
    return min(sides, 4) if sides != 20 else 11


def test_all_documented_cantrips_have_an_executable_entry():
    from app.combat_v2.content import REGISTRY

    ids = (
        "chill-touch resistance starry-wisp shocking-grasp poison-spray vicious-mockery "
        "light word-of-radiance fire-bolt blade-ward thorn-whip true-strike ray-of-frost "
        "thunderclap eldritch-blast produce-flame sacred-flame sorcerous-burst acid-splash "
        "toll-the-dead spare-the-dying dancing-lights shillelagh mind-sliver"
    )
    assert {f"spell.{key}" for key in ids.split()} <= REGISTRY.actions.keys()


def test_resistance_reduces_only_selected_damage_once_per_turn():
    state, caster, enemy, ally = setup(RESISTANCE)
    caster.damage_resistances = ["piercing"]
    engine = CombatEngine(roll)
    state = use(engine, state, RESISTANCE, targets=[caster.id], option="piercing").state
    from app.combat_v2.state import ActionFrame

    ctx = engine.context(state)
    unit = state.creatures[caster.id]
    strike = ActionFrame(id="mixed", actor_id=enemy.id)
    assert has(unit, RESISTED) and unit.concentration
    amount = ctx.damage(strike, unit, 7, damage_type="piercing", extra=[("fire", 2)])
    assert amount == 3  # (7-4)//2 piercing + 2 fire
    assert ctx.damage(strike, unit, 7, damage_type="piercing") == 3
    state.used_this_turn.clear()
    assert ctx.damage(strike, unit, 3, damage_type="fire") == 3
    assert ctx.damage(strike, unit, 7, damage_type="piercing") == 1


def test_resistance_rejects_force_and_wrong_target():
    state, caster, enemy, ally = setup(RESISTANCE)
    engine = CombatEngine(roll)
    with pytest.raises(ValueError, match="伤害类型"):
        use(engine, state, RESISTANCE, targets=[caster.id], option="force")
    with pytest.raises(ValueError, match="Target"):
        use(engine, state, RESISTANCE, targets=[enemy.id], option="fire")


def test_blade_ward_reduces_attack_roll_and_replaces_concentration():
    state, caster, enemy, _ = setup(RESISTANCE, BLADE_WARD)
    caster.ac = 15
    engine = CombatEngine(roll)
    state = use(engine, state, RESISTANCE, targets=[caster.id], option="piercing").state
    state = advance(engine, advance(engine, advance(engine, state)))
    state = use(engine, state, BLADE_WARD).state
    assert has(state.current, WARDED) and not has(state.current, RESISTED)
    state = advance(engine, state)
    result = use(engine, state, "core.attack", target_id=caster.id, weapon_id="rapier")
    assert result.state.creatures[caster.id].hp == caster.hp
    assert any(e["kind"] == "final_miss" and e["total"] == 13 for e in result.events)


def test_starry_wisp_suppresses_invisibility_and_expires_at_source_turn_end():
    state, caster, enemy, _ = setup(WISP, rank=5, dark=True)
    enemy.buff.append(
        Effect(instance_id="invis", definition_id=GREATER_INVISIBLE, source_id=enemy.id)
    )
    assert not sees_creature(state, caster, enemy)
    engine = CombatEngine(roll)
    state = use(engine, state, WISP, targets=[enemy.id]).state
    target = state.creatures[enemy.id]
    assert target.hp == 92 and has(target, WISP_GLOW)
    assert brightness(state, enemy.location) == "dim"
    assert sees_creature(state, state.current, target)
    for _ in range(3):
        state = advance(engine, state)
    assert has(state.creatures[enemy.id], WISP_GLOW)
    state = advance(engine, state)
    assert not sees_creature(state, state.creatures[caster.id], state.current)


def test_starry_wisp_can_damage_and_illuminate_a_map_object():
    state, caster, enemy, _ = setup(WISP, dark=True)
    state.objects["lantern"] = BattleObject(
        id="lantern", name="灯笼", location=point(4), hp=10, ac=10
    )
    engine = CombatEngine(roll)
    result = use(engine, state, WISP, targets=["lantern"])
    state = result.state
    assert state.objects["lantern"].hp == 6 and brightness(state, point(4)) == "dim"
    assert brightness(state, point(7)) == "dark"
    for _ in range(3):
        state = advance(engine, state)
    assert brightness(state, point(4)) == "dim"
    assert brightness(advance(engine, state), point(4)) == "dark"


def test_shocking_grasp_blocks_opportunity_attacks_until_target_next_turn():
    state, caster, enemy, _ = setup(SHOCK)
    engine = CombatEngine(roll)
    state = use(engine, state, SHOCK, targets=[enemy.id]).state
    assert state.creatures[enemy.id].reactions == 1
    state = use(engine, state, "core.move", path=[point(0, 1), point(0, 2)]).state
    assert state.decision is None and state.current.location == point(0, 2)
    assert has(state.creatures[enemy.id], NO_OPPORTUNITY)
    state = advance(engine, state)
    assert not has(state.current, NO_OPPORTUNITY) and state.current.reactions == 1


def test_ray_of_frost_slows_until_source_next_turn_start():
    state, caster, enemy, _ = setup(FROST, rank=11)
    engine = CombatEngine(roll)
    state = use(engine, state, FROST, targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp == 88
    assert speed(state.creatures[enemy.id]) == 20
    assert has(state.creatures[enemy.id], FROST_SLOW)
    for _ in range(3):
        state = advance(engine, state)
    assert speed(state.creatures[enemy.id]) == 30


def test_produce_flame_cast_and_hurl_use_distinct_budgets_keep_light():
    state, caster, enemy, _ = setup(FLAME, dark=True)
    engine = CombatEngine(roll)
    with pytest.raises(ValueError, match="火焰"):
        use(engine, state, HURL, targets=[enemy.id])
    state.objects["tinder"] = BattleObject(
        id="tinder", name="引火物", location=point(3), hp=10, flammable=True, ac=10
    )
    state = use(engine, state, FLAME).state
    assert state.current.bonus_actions == 0 and state.current.actions == 1
    assert (
        brightness(state, point(4)) == "bright" and brightness(state, point(5)) == "dim"
    )
    state = use(engine, state, HURL, targets=["tinder"]).state
    assert state.current.actions == 0 and state.objects["tinder"].hp == 6
    assert not state.objects["tinder"].burning and has(state.current, FLAME_LIGHT)
    for _ in range(3):
        state = advance(engine, state)
    state = use(engine, state, HURL, targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp == 96 and state.pending is None


def test_dancing_lights_use_concentration_and_move_without_blocking_tiles():
    state, caster, enemy, ally = setup(DANCING, BLADE_WARD, dark=True, extended=True)
    enemy.location, ally.location = point(11), point(11, 2)
    engine = CombatEngine(roll)
    state = use(engine, state, DANCING, light_points=[point(6), point(9)]).state
    assert len(state.zones) == 2 and all(
        z.effect.definition_id == LANTERN for z in state.zones
    )
    assert brightness(state, point(6)) == "dim"
    state = BattleState.model_validate_json(state.model_dump_json())
    state = use(engine, state, MOVE_LIGHTS, light_points=[point(3), point(5)]).state
    assert (
        brightness(state, point(3)) == "dim" and brightness(state, point(9)) == "dark"
    )
    assert state.current.bonus_actions == 0
    state = use(
        engine,
        state,
        "core.move",
        path=[point(0, 1), point(1, 1), point(2, 1), point(3, 0)],
    ).state
    assert state.current.location == point(3)
    for _ in range(3):
        state = advance(engine, state)
    state = use(engine, state, BLADE_WARD).state
    assert not state.zones


def test_dancing_lights_validates_spacing_and_snuffs_out_of_range():
    state, caster, enemy, _ = setup(DANCING, dark=True, extended=True)
    engine = CombatEngine(roll)
    with pytest.raises(ValueError, match="20 尺"):
        use(engine, state, DANCING, light_points=[point(2), point(9)])
    state.current.location = point(2)
    state.creatures[enemy.id].location = point(0, 3)
    state = use(engine, state, DANCING, light_points=[point(26), point(23)]).state
    with pytest.raises(ValueError, match="60 尺"):
        use(engine, state, MOVE_LIGHTS, light_points=[point(12), point(12, 1)])
    state = use(engine, state, "core.move", path=[point(1)]).state
    assert len(state.zones) == 1 and state.zones[0].center == point(23)


@pytest.mark.parametrize(
    "rank, sides, count", [(1, 8, 1), (5, 10, 1), (11, 12, 1), (17, 6, 2)]
)
def test_shillelagh_scales_dice_and_can_use_spellcasting_for_force_damage(
    rank, sides, count
):
    state, caster, enemy, _ = setup(SHILLELAGH, rank=rank)
    caster.weapons = {
        "quarterstaff": Weapon(
            id="quarterstaff", attack_bonus=2, damage_sides=6, damage_type="bludgeoning"
        )
    }
    enemy.ac = 15
    engine = CombatEngine(roll)
    state = use(engine, state, SHILLELAGH, option="quarterstaff").state
    assert has(state.current, ENCHANTED) and state.current.actions == 1
    result = use(
        engine,
        state,
        "core.attack",
        weapon_id="quarterstaff",
        target_id=enemy.id,
        option="force",
    )
    assert [e["sides"] for e in result.events if e["kind"] == "roll"] == [
        20,
        *[sides] * count,
    ]
    assert any(e.get("damage_type") == "force" for e in result.events)
    assert result.state.creatures[enemy.id].hp == 96 - 4 * count
    assert result.state.current.weapons["quarterstaff"].damage_sides == 6


def test_shillelagh_can_use_original_strength_and_ends_when_weapon_dropped():
    state, caster, enemy, _ = setup(SHILLELAGH)
    caster.weapons = {
        "club": Weapon(
            id="club", attack_bonus=2, damage_sides=4, damage_type="bludgeoning"
        )
    }
    enemy.ac = 15
    engine = CombatEngine(roll)
    state = use(engine, state, SHILLELAGH, option="club").state
    result = use(
        engine,
        state,
        "core.attack",
        weapon_id="club",
        target_id=enemy.id,
        option="strength",
    )
    assert any(e["kind"] == "final_miss" for e in result.events)
    state = result.state
    state.current.fighter_unavailable_weapons = ["club"]
    from app.combat_v2.actions import refresh_conditions
    from app.combat_v2.state import ActionFrame

    refresh_conditions(
        engine.context(state), ActionFrame(id="dropped", actor_id=caster.id)
    )
    assert not has(state.current, ENCHANTED)


def test_eldritch_knight_can_use_new_action_cantrip_in_war_magic():
    state, caster, enemy, _ = setup(FROST, rank=7)
    caster.classes = {"fighter": 7}
    caster.fighter_subclass = "eldritch-knight"
    caster.fighter_spells = [FROST]
    result = use(
        CombatEngine(roll), state, FROST, targets=[enemy.id], replace_attack=True
    )
    assert result.state.current.fighter_attacks == 1
    assert result.state.current.actions == 0 and has(
        result.state.creatures[enemy.id], FROST_SLOW
    )


def test_dancing_lights_figure_expires_after_one_minute():
    state, _, enemy, _ = setup(DANCING, dark=True, extended=True)
    engine = CombatEngine(roll)
    state = use(engine, state, DANCING, light_points=[point(5)], option="figure").state
    assert len(state.zones) == 1 and state.zones[0].effect.option == "figure"
    for _ in range(27):
        state = advance(engine, state)
    assert state.round == 10 and brightness(state, point(5)) == "dim"
    for _ in range(3):
        state = advance(engine, state)
    assert state.round == 11 and not state.current.concentration
    assert brightness(state, point(5)) == "dark"
