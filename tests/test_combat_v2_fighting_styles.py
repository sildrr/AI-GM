"""Combat commands for reactions and the unarmed style's grapple damage."""

import pytest

from app.combat_v2.actions import ATTACK
from app.combat_v2.effects import has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.monk import CONTROL, GRAPPLE, UNARMED_STYLE_GRAPPLE
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import setup
from test_combat_v2_warlock import answer


@pytest.mark.parametrize("style", ["protection", "interception"])
def test_shield_style_can_protect_a_neutral_target(style):
    state, protector, attacker, target = setup()
    protector.fighting_styles = [style]
    protector.shield_worn = True
    target.side = "neutral"
    target.location = point(0, 1)
    rolls = iter([18, 2]) if style == "protection" else iter([18, 8, 10])
    engine = CombatEngine(lambda sides: next(rolls))
    state = advance(engine, state)
    state = use(engine, state, ATTACK, target_id=target.id, weapon_id="sword").state
    assert state.decision.owner_id == protector.id
    assert state.decision.subject_id == target.id
    state = answer(engine, state, rule=f"fighting-style.{style}")
    assert state.creatures[target.id].hp == target.hp
    assert state.creatures[protector.id].reactions == 0


@pytest.mark.parametrize("accept", [True, False])
def test_unarmed_style_can_grapple_and_offer_damage_at_next_turn_start(accept):
    state, fighter, target, _ = setup()
    fighter.classes = {"fighter": 1}
    fighter.fighting_styles = ["unarmed-fighting"]
    target.saves.update(str=-8, dex=-8)
    engine = CombatEngine(lambda sides: 4 if sides == 4 else 1)
    state = use(engine, state, CONTROL, targets=[target.id], option="grapple").state
    assert has(state.creatures[target.id], GRAPPLE)
    assert state.creatures[target.id].hp == target.hp
    for _ in state.order:
        state = advance(engine, state)
    assert state.decision.owner_id == fighter.id
    assert state.decision.target_ids == [target.id]
    state = answer(
        engine, state, accept=accept, choice=target.id if accept else None,
        rule=UNARMED_STYLE_GRAPPLE,
    )
    assert state.current.id == fighter.id
    assert state.creatures[target.id].hp == target.hp - (4 if accept else 0)
    assert (state.current.actions, state.current.bonus_actions, state.current.reactions) == (1, 1, 1)
