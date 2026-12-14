"""Fourth-rank spirit forms and actions in the combat engine."""

import pytest

from app.combat_v2.effects import has, speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_04.spirits import CONSTRUCT, ELEMENTAL, LASH, LETHARGY
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import attack, roll, setup
from test_combat_v2_warlock import answer


def summon(spell, form):
    state, caster, enemy, ally = setup(spell, large=True)
    caster.spell_slots["5"] = 1
    ally.location = point(0, 3)
    enemy.ac = 10
    enemy.weapons["sword"].attack_bonus = 10
    engine = CombatEngine(roll)
    state = use(engine, state, spell, slot=5, point=point(1, 1), option=form).state
    spirit = state.creatures[state.order[1]]
    assert spirit.summoner == caster.id and spirit.summon_cast == state.current.concentration
    return engine, state, spirit, enemy.id


@pytest.mark.parametrize(
    "form, kind, resistance, immunity", [
        ("air", "lightning", "thunder", "poison"),
        ("earth", "bludgeoning", "slashing", "poison"),
        ("fire", "fire", None, "fire"),
        ("water", "cold", "acid", "poison"),
    ]
)
def test_elemental_forms_scale_and_keep_distinct_defenses(form, kind, resistance, immunity):
    engine, state, spirit, enemy_id = summon(ELEMENTAL, form)
    assert spirit.hp == 60 and spirit.ac == 16
    assert spirit.weapons["slam"].damage_type == kind
    assert immunity in spirit.damage_immunities
    if resistance is None:
        assert not spirit.damage_resistances
    else:
        assert resistance in spirit.damage_resistances
    assert spirit.natural_flight == (40 if form == "air" else 0)
    assert spirit.swim_speed == (40 if form == "water" else 0)
    state = advance(engine, state)
    for _ in range(2):
        state = use(engine, state, "core.attack", target_id=enemy_id, weapon_id="slam").state
    assert state.creatures[enemy_id].hp == 74


def test_metal_retaliates_when_hit_with_melee():
    engine, state, spirit, enemy_id = summon(CONSTRUCT, "metal")
    assert spirit.hp == 55 and spirit.ac == 18
    state = advance(engine, advance(engine, state))
    state = attack(engine, state, spirit.id).state
    assert state.creatures[enemy_id].hp == 96
    assert state.creatures[spirit.id].hp == 48


def test_clay_can_spend_reaction_to_strike_its_attacker():
    engine, state, spirit, enemy_id = summon(CONSTRUCT, "clay")
    state = advance(engine, advance(engine, state))
    state = attack(engine, state, spirit.id).state
    assert state.decision.owner_id == spirit.id
    state = answer(engine, state, rule=LASH)
    assert state.creatures[enemy_id].hp == 87
    assert state.creatures[spirit.id].reactions == 0


def test_clay_can_move_toward_a_ranged_attacker():
    engine, state, spirit, enemy_id = summon(CONSTRUCT, "clay")
    enemy = state.creatures[enemy_id]
    enemy.location = point(5, 1)
    enemy.weapons["sword"].mode = "ranged"
    enemy.weapons["sword"].reach = 60
    state = advance(engine, advance(engine, state))
    state = attack(engine, state, spirit.id).state
    assert state.decision.owner_id == spirit.id and state.decision.purpose == "move"
    state = answer(engine, state, choice="3,1", rule=LASH)
    assert state.creatures[spirit.id].location == point(3, 1)
    assert state.creatures[spirit.id].reactions == 0


def test_stone_lethargy_is_optional_and_halves_speed_until_next_turn():
    engine, state, spirit, enemy_id = summon(CONSTRUCT, "stone")
    state = advance(engine, state)
    state = advance(engine, state)
    assert state.decision.owner_id == spirit.id
    state = answer(engine, state, rule=LETHARGY)
    assert state.current.id == enemy_id and speed(state.current) == 15
    assert has(state.current, LETHARGY)
    for _ in range(len(state.order) - 1):
        state = advance(engine, state)
        while state.decision:
            state = answer(engine, state, accept=False, rule=LETHARGY)
    state = advance(engine, state)
    state = answer(engine, state, accept=False, rule=LETHARGY)
    assert state.current.id == enemy_id and not has(state.current, LETHARGY)
