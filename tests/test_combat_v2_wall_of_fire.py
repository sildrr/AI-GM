"""Wall of Fire placement, damage, and visibility."""

from app.combat_v2.effects import drop_concentration
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import sees_creature
from app.combat_v2.spells.level_04.fire_wall import SPELL
from app.combat_v2.state import ActionFrame, BattleState
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup


def test_line_wall_saves_on_appearance_and_blocks_sight_until_dismissed():
    state, caster, enemy, ally = setup(SPELL, large=True)
    caster.spell_slots["5"] = 1
    enemy.location = point(8, 2)
    enemy.saves["dex"] = 10
    ally.location = point(8, 4)
    engine = CombatEngine(roll)
    state = use(
        engine, state, SPELL, slot=5, point=point(2, 2),
        companion_point=point(12, 2), option="left",
    ).state
    assert state.creatures[enemy.id].hp == 88
    assert not sees_creature(state, state.current, state.creatures[ally.id])
    state = BattleState.model_validate_json(state.model_dump_json())
    source = state.current
    drop_concentration(engine.context(state), ActionFrame(id="end", actor_id=source.id), source)
    assert not state.zones
    assert sees_creature(state, source, state.creatures[ally.id])


def test_ring_wall_hits_entry_and_only_chosen_side_at_end_of_turn():
    state, caster, enemy, ally = setup(SPELL, large=True)
    caster.spell_slots["4"] = 1
    enemy.location = point(5)
    ally.location = point(8)
    engine = CombatEngine(roll)
    state = use(engine, state, SPELL, slot=4, point=point(8), option="inside").state
    assert state.creatures[enemy.id].hp == 100
    state = advance(engine, state)
    state = use(engine, state, "core.move", path=[point(6), point(5), point(6), point(7)]).state
    assert state.current.hp == 80
    state = advance(engine, state)
    assert state.creatures[enemy.id].hp == 60
    state = advance(engine, state)
    assert state.creatures[ally.id].hp == 80
