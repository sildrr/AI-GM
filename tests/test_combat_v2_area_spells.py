"""Acceptance tests for area selection, spell shaping and persistent damage."""

import pytest

from app.combat_v2.spells.level_02.areas import MOVE_CLOUD
from app.combat_v2.area_spells import SCULPT
from app.combat_v2.effects import BLINDED, CLOUD
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import visible
from app.combat_v2.actions import MOVE
from app.combat_v2.state import BattleObject, BattleState, Creature, Weapon

from test_combat_v2 import FixedDice, answer
from test_combat_v2_actions import advance, point, scene, use, use_attack
from test_combat_v2_concentration import next_round


def test_burning_hands_shares_upcast_damage_and_ignites_only_exposed_objects():
    state, _, enemy, ally = scene("spell.burning-hands")
    ally.location = point(2)
    state.objects = {
        "oil": BattleObject(id="oil", name="油", location=point(3), flammable=True),
        "carried": BattleObject(
            id="carried",
            name="包",
            location=point(2),
            flammable=True,
            carried_by=ally.id,
        ),
    }
    engine = CombatEngine(FixedDice(*[(6, n) for n in (2, 1, 2, 2)], (20, 5), (20, 18)))
    outcome = use(engine, state, "spell.burning-hands", slot=2, point=point(1))
    assert outcome.state.creatures[enemy.id].hp == 13
    assert outcome.state.creatures[ally.id].hp == 12
    assert (
        outcome.state.objects["oil"].burning
        and not outcome.state.objects["carried"].burning
    )
    assert outcome.state.current.spell_slots["2"] == 1
    assert (
        len(
            [event for event in outcome.events if event.get("purpose") == "area_damage"]
        )
        == 4
    )


def test_color_spray_blinds_until_casters_next_turn_ends():
    state, actor, enemy, ally = scene("spell.color-spray")
    enemy.weapons = {"rapier": Weapon(id="rapier", attack_bonus=6)}
    engine = CombatEngine(FixedDice((20, 2), (20, 18), (20, 3)))
    cast = use(engine, state, "spell.color-spray", slot=1, point=point(1)).state
    assert cast.creatures[enemy.id].buff[0].definition_id == BLINDED
    assert not cast.creatures[ally.id].buff
    assert not visible(cast, cast.creatures[enemy.id], actor.location)
    enemy_turn = advance(engine, cast)
    attack = use_attack(engine, enemy_turn, target=actor.id)
    assert attack.events[-1]["kind"] == "final_miss"
    next_caster = advance(engine, advance(engine, attack.state))
    assert next_caster.creatures[enemy.id].buff
    assert not advance(engine, next_caster).creatures[enemy.id].buff


def test_shatter_disadvantages_constructs_and_damages_only_exposed_mundane_objects():
    state, _, enemy, ally = scene("spell.shatter")
    enemy.location, ally.location = point(4), point(5)
    enemy.creature_type = "construct"
    state.objects = {
        "vase": BattleObject(id="vase", name="花瓶", location=point(4), hp=7),
        "wand": BattleObject(
            id="wand", name="法杖", location=point(5), hp=7, magical=True
        ),
        "worn": BattleObject(
            id="worn", name="护符", location=point(5), hp=7, carried_by=ally.id
        ),
    }
    engine = CombatEngine(
        FixedDice((8, 3), (8, 4), (8, 2), (20, 18), (20, 3), (20, 18))
    )
    cast = use(engine, state, "spell.shatter", slot=2, point=point(4)).state
    assert cast.creatures[enemy.id].hp == 11 and cast.creatures[ally.id].hp == 11
    assert cast.objects["vase"].condition == "destroyed"
    assert cast.objects["wand"].hp == cast.objects["worn"].hp == 7


def test_lightning_bolt_sculpts_only_chosen_units_and_keeps_plan_across_reaction():
    state, caster, enemy, ally = scene("spell.lightning-bolt", SCULPT)
    ally.location, enemy.location = point(1), point(3)
    enemy.feature = ["spell.counterspell"]
    enemy.spell_slots = {"3": 1}
    state.creatures["off_line"] = Creature(
        id="off_line",
        name="侧方",
        controller="dm",
        side="party",
        location=point(2, 1),
        hp=20,
        max_hp=20,
        ac=12,
    )
    state.order.append("off_line")
    engine = CombatEngine(FixedDice(*[(6, 1)] * 8, (20, 4)))
    cast = use(
        engine,
        state,
        "spell.lightning-bolt",
        slot=3,
        point=point(1),
        protected=[ally.id],
    )
    assert cast.state.pending.window.rule_id == "spell.counterspell"
    restored = BattleState.model_validate_json(cast.state.model_dump_json())
    done = answer(engine, restored, enemy.controller, accept=False)
    assert done.state.creatures[enemy.id].hp == 12
    assert done.state.creatures[ally.id].hp == 15
    assert done.state.creatures["off_line"].hp == 20
    assert [event["target"] for event in done.events if event["kind"] == "save"] == [
        enemy.id
    ]
    assert [
        event["target"] for event in done.events if event["kind"] == "sculpted"
    ] == [ally.id]
    assert not engine.dice.rolls


@pytest.mark.parametrize(
    "case",
    [
        "locked",
        "outside",
        "repeat",
        "too_many",
        "unseen",
        "illusion",
        "conjuration",
        "manual_targets",
    ],
)
def test_invalid_sculpt_does_not_spend_slots_or_roll(case):
    spell = {
        "illusion": "spell.color-spray",
        "conjuration": "spell.cloud-of-daggers",
    }.get(case, "spell.burning-hands")
    state, caster, enemy, ally = scene(spell, SCULPT)
    ally.location = point(2)
    protected = [ally.id]
    if case == "locked":
        caster.feature.remove(SCULPT)
    elif case == "outside":
        ally.location = point(5)
    elif case == "repeat":
        protected *= 2
    elif case == "too_many":
        state.creatures["third"] = Creature(
            id="third",
            name="第三人",
            controller="dm",
            side="party",
            location=point(3),
            hp=20,
            max_hp=20,
            ac=12,
        )
        state.order.append("third")
        protected = [ally.id, enemy.id, "third"]
    elif case == "unseen":
        next(
            cell for cell in state.cells if cell.location == ally.location
        ).brightness = "dark"
    kwargs = {"targets": [enemy.id]} if case == "manual_targets" else {}
    before = state.model_dump()
    with pytest.raises(ValueError):
        use(
            CombatEngine(FixedDice()),
            state,
            spell,
            slot=2 if case == "conjuration" else 1,
            point=point(1),
            protected=protected,
            **kwargs
        )
    assert state.model_dump() == before


def test_cloud_applies_on_creation_entry_and_relocation_once_per_creature_turn():
    state, _, enemy, ally = scene("spell.cloud-of-daggers")
    enemy.location, ally.location = point(2), point(3)
    engine = CombatEngine(FixedDice(*[(4, 1)] * 16))
    cast = use(engine, state, "spell.cloud-of-daggers", slot=2, point=point(2)).state
    assert cast.creatures[enemy.id].hp == 16
    assert cast.zones[0].effect.definition_id == CLOUD
    assert cast.zones[0].effect.concentration_id == cast.current.concentration
    cast = BattleState.model_validate_json(cast.model_dump_json())
    enemy_turn = advance(engine, cast)
    # Remaining inside on the enemy's own turn applies damage again.
    ally_turn = advance(engine, enemy_turn)
    assert ally_turn.creatures[enemy.id].hp == 12
    # The enemy leaves on its next turn, then the ally enters twice.
    enemy_turn = advance(engine, advance(engine, ally_turn))
    enemy_moved = use(engine, enemy_turn, MOVE, path=[point(1)]).state
    ally_turn = advance(engine, enemy_moved)
    moved = use(engine, ally_turn, MOVE, path=[point(2), point(3), point(2)]).state
    assert moved.current.hp == 11 and moved.current.movement == 15
    caster_turn = advance(engine, moved)
    assert caster_turn.creatures[ally.id].hp == 11
    shifted = use(engine, caster_turn, MOVE_CLOUD, point=point(1)).state
    assert shifted.zones[0].center == point(1)
    assert shifted.creatures[enemy.id].hp == 8
    assert shifted.current.spell_slots["2"] == 1 and shifted.current.actions == 0
    assert not engine.dice.rolls


def test_cloud_disappears_when_concentration_fails_or_is_replaced():
    state, _, enemy, _ = scene("spell.cloud-of-daggers", "spell.bless")
    enemy.weapons = {"rapier": Weapon(id="rapier", attack_bonus=5)}
    engine = CombatEngine(FixedDice((20, 16), (8, 1), (20, 3)))
    cast = use(engine, state, "spell.cloud-of-daggers", slot=3, point=point(4)).state
    assert cast.zones[0].damage_dice == 6
    hit = use_attack(engine, advance(engine, cast), target="fighter").state
    assert not hit.zones and hit.creatures["fighter"].concentration is None
    later = use(
        engine, next_round(engine, cast), "spell.bless", slot=1, targets=["fighter"]
    ).state
    assert not later.zones and later.current.concentration != cast.current.concentration


def test_cloud_expires_at_start_of_casters_eleventh_round():
    state, _, _, _ = scene("spell.cloud-of-daggers")
    engine = CombatEngine(FixedDice())
    cast = use(engine, state, "spell.cloud-of-daggers", slot=2, point=point(5)).state
    with pytest.raises(ValueError):
        use(engine, cast, MOVE_CLOUD, point=point(4))
    for _ in range(9):
        cast = next_round(engine, cast)
    assert cast.zones and cast.round == 10
    ended = next_round(engine, cast)
    assert not ended.zones and ended.current.concentration is None


def test_line_does_not_hit_behind_a_solid_obstacle():
    state, _, enemy, ally = scene("spell.lightning-bolt")
    enemy.location, ally.location = point(1), point(4)
    state.objects["wall"] = BattleObject(
        id="wall", name="墙", location=point(3), blocks_sight=True
    )
    engine = CombatEngine(FixedDice(*[(6, 1)] * 8, (20, 4)))
    result = use(engine, state, "spell.lightning-bolt", slot=3, point=point(1))
    assert result.state.creatures[enemy.id].hp == 12
    assert result.state.creatures[ally.id].hp == 15


def test_sculpt_cap_uses_the_cast_slot_and_can_cover_every_creature_in_area():
    state, _, enemy, ally = scene("spell.burning-hands", SCULPT)
    ally.location = point(2)
    state.creatures["third"] = Creature(
        id="third",
        name="第三人",
        controller="dm",
        side="party",
        location=point(3),
        hp=20,
        max_hp=20,
        ac=12,
    )
    state.order.append("third")
    engine = CombatEngine(FixedDice())
    result = use(
        engine,
        state,
        "spell.burning-hands",
        slot=2,
        point=point(1),
        protected=[enemy.id, ally.id, "third"],
    )
    assert [
        event["target"] for event in result.events if event["kind"] == "sculpted"
    ] == [enemy.id, ally.id, "third"]
    assert result.state.current.spell_slots["2"] == 1
