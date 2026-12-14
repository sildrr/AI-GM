"""Fifth-level cold and psychic bursts through the combat engine."""

import pytest

from app.combat_v2.d20 import test as roll_test
from app.combat_v2.effects import has, save
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_05.areas import CONE, MUDDLED, STATIC
from app.combat_v2.state import ActionFrame
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup


def test_cone_of_cold_upcasts_and_resolves_full_and_half_damage():
    state, caster, enemy, ally = setup(CONE)
    caster.spell_slots["6"] = 1
    enemy.location, ally.location = point(2), point(3)
    ally.saves["con"] = 10
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, CONE, slot=6, point=caster.location)
    result = use(engine, state, CONE, slot=6, point=point(3)).state
    assert result.creatures[enemy.id].hp == 64
    assert result.creatures[ally.id].hp == 82
    assert result.creatures[caster.id].hp == 100


def test_synaptic_static_penalizes_only_attacks_checks_and_concentration():
    state, caster, enemy, ally = setup(STATIC)
    caster.spell_slots["5"] = 1
    enemy.location, ally.location = point(5), point(6)
    enemy.saves.update({"int": -8, "con": 0})
    ally.saves["int"] = 10
    engine = CombatEngine(roll)
    result = use(engine, state, STATIC, slot=5, point=point(5)).state
    victim = result.creatures[enemy.id]
    assert victim.hp == 68 and has(victim, MUDDLED)
    assert result.creatures[ally.id].hp == 84 and not has(result.creatures[ally.id], MUDDLED)
    context = engine.context(result)
    frame = ActionFrame(id="checks", actor_id=victim.id)
    assert roll_test(context, frame, victim, "attack") == (12, -4)
    assert roll_test(context, frame, victim, "check:athletics") == (12, -4)
    assert save(context, frame, victim, "con", 10)
    assert not save(context, frame, victim, "con", 10, concentration=True)
    result = advance(engine, result)
    result.current.saves["int"] = 10
    result = advance(engine, result)
    assert not has(result.creatures[enemy.id], MUDDLED)
