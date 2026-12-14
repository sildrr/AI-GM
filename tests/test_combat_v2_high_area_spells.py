"""High-level evocations with shared area and save resolution."""

import pytest

from app.combat_v2.effects import BLINDED, has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_02.areas import MAGICAL_DARKNESS
from app.combat_v2.spells.level_05.areas import WAVE
from app.combat_v2.spells.level_08.areas import SUNBURST
from app.combat_v2.spells.level_09.areas import METEOR
from app.combat_v2.state import BattleObject, Effect, Zone
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup


@pytest.mark.parametrize("element", ["radiant", "necrotic"])
def test_destructive_wave_affects_only_chosen_targets(element):
    state, caster, enemy, ally = setup(WAVE)
    caster.spell_slots["5"] = 1
    enemy.damage_resistances = [element]
    ally.saves["con"] = 20
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, WAVE, slot=5, option="cold", targets=[enemy.id])
    result = use(
        engine, state, WAVE, slot=5, option=element, targets=[enemy.id, ally.id]
    ).state
    assert result.creatures[enemy.id].hp == 70 and result.creatures[enemy.id].prone
    assert result.creatures[ally.id].hp == 80 and not result.creatures[ally.id].prone
    assert result.current.hp == 100


def test_sunburst_dispels_darkness_and_ends_blindness_on_a_successful_repeat_save():
    state, caster, enemy, ally = setup(SUNBURST, large=True)
    caster.spell_slots["8"] = 1
    enemy.location, ally.location = point(20), point(0, 1)
    enemy.concentration = "dark"
    state.objects["orb"] = BattleObject(id="orb", name="黑暗之球", location=point(18))
    state.zones.append(Zone(effect=Effect(
        instance_id="dark", definition_id=MAGICAL_DARKNESS, source_id=enemy.id,
        concentration_id="dark", spell_id="spell.darkness", spell_rank=2, option="orb",
    ), center=point(18), cells=[]))
    engine = CombatEngine(roll)
    result = use(engine, state, SUNBURST, slot=8, point=point(16)).state
    target = result.creatures[enemy.id]
    assert target.hp == 52 and has(target, BLINDED)
    assert target.concentration is None and not result.zones
    state = advance(engine, result)
    state.current.saves["con"] = 20
    state = advance(engine, state)
    assert not has(state.creatures[enemy.id], BLINDED)


def test_meteor_swarm_rolls_once_per_overlapping_target_and_damages_objects():
    state, caster, enemy, ally = setup(METEOR, large=True)
    caster.spell_slots["9"] = 1
    enemy.location, ally.location = point(20), point(21)
    enemy.hp = enemy.max_hp = 200
    enemy.damage_resistances = ["fire"]
    ally.saves["dex"] = 20
    for key, magical in (("wood", False), ("magic", True)):
        state.objects[key] = BattleObject(
            id=key, name=key, location=point(19), hp=250, max_hp=250,
            magical=magical, flammable=True,
        )
    engine = CombatEngine(roll)
    centers = [point(18), point(19), point(20), point(21)]
    with pytest.raises(ValueError):
        use(engine, state, METEOR, slot=9, area_points=[point(18)] * 4)
    result = use(engine, state, METEOR, slot=9, area_points=centers)
    assert result.state.creatures[enemy.id].hp == 80
    assert result.state.creatures[ally.id].hp == 20
    saves = [event["target"] for event in result.events if event["kind"] == "save"]
    assert sorted(saves) == sorted([ally.id, enemy.id])
    assert result.state.objects["wood"].hp == 90 and result.state.objects["wood"].burning
    assert result.state.objects["magic"].hp == 250 and not result.state.objects["magic"].burning
