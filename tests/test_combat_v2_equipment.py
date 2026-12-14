"""Equipment choices and consumption through the battle engine."""

import pytest

from app.combat_v2.actions import ATTACK
from app.combat_v2.engine import CombatEngine
from app.combat_v2.equipment import DRINK, DRAW, SCROLL, STOW, THROW
from app.combat_v2.state import BattleItem, BattleState, Weapon
from test_combat_v2_actions import point, use
from test_combat_v2_level_one import roll, setup


@pytest.mark.parametrize(("style", "two_handed", "expected_sides", "expected_loss"), [
    ("dueling", False, 8, 9), ("great-weapon-fighting", True, 10, 6),
])
def test_longsword_grip_selects_dice_and_fighting_style(style, two_handed, expected_sides, expected_loss):
    state, fighter, target, _ = setup()
    fighter.weapons = {"longsword": Weapon(
        id="longsword", attack_bonus=6, damage_sides=8, damage_bonus=3, instance_id="sword",
    )}
    fighter.hand_weapons = {"main_hand": "longsword"}
    fighter.fighting_styles = [style]
    rolls = []

    def dice(sides):
        rolls.append(sides)
        return 18 if sides == 20 else 4 if sides == 8 else 1

    result = use(CombatEngine(dice), state, ATTACK, target_id=target.id,
                 weapon_id="longsword", two_handed=two_handed)
    assert expected_sides in rolls
    assert result.state.creatures[target.id].hp == target.hp - expected_loss


def test_weapon_hands_and_throwing_from_a_stowed_instance():
    state, fighter, target, _ = setup()
    fighter.weapons["spear"] = Weapon(id="spear", attack_bonus=6, damage_sides=6, instance_id="spear-instance")
    fighter.weapons["sword"].instance_id = "sword-instance"
    fighter.hand_weapons = {"main_hand": "sword"}
    fighter.fighting_styles = ["thrown-weapon-fighting"]
    target.location = point(3)
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, ATTACK, target_id=target.id, weapon_id="spear", weapon_use="melee")
    result = use(engine, state, ATTACK, target_id=target.id, weapon_id="spear", weapon_use="thrown").state
    assert result.creatures[target.id].hp == target.hp - 6
    assert result.current.hand_weapons == {"main_hand": "sword"}
    assert result.current.fighter_unavailable_weapons == ["spear"]
    assert next(iter(result.objects.values())).location == target.location
    state = use(engine, state, STOW, item_id="sword").state
    state = use(engine, state, DRAW, item_id="spear").state
    assert state.current.actions == 0 and state.current.hand_weapons == {"main_hand": "spear"}


def test_potion_and_scroll_use_owned_instances_and_no_spell_slot():
    state, caster, target, _ = setup()
    caster.hp = 70
    caster.spell_slots = {}
    caster.items = {
        "potion": BattleItem(name="药水", quantity=1, effect="heal", dice=2, sides=4, bonus=2),
        "scroll": BattleItem(name="卷轴", quantity=1, effect="scroll", spell="spell.magic-missile"),
    }
    engine = CombatEngine(roll)
    result = use(engine, state, DRINK, item_id="potion", targets=[caster.id])
    assert result.state.current.hp == 80 and result.state.current.items["potion"].quantity == 0
    state = BattleState.model_validate_json(result.state.model_dump_json())
    with pytest.raises(ValueError):
        use(engine, state, "spell.magic-missile", item_id="scroll", payment="equipment.scroll", slot=1,
            targets=[target.id] * 3)
    result = use(engine, state, SCROLL, item_id="scroll", targets=[target.id] * 3)
    assert result.state.current.items["scroll"].quantity == 0 and not result.state.current.spell_slots
    assert result.state.creatures[target.id].hp == target.hp - 15
    assert [event["item_id"] for event in result.events if event["kind"] == "item_consumed"] == ["scroll"]


def test_campaign_consumes_the_projected_potion_instance_once(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from test_combat_v2_campaign import info, operate, setup_encounter

    app = create_app(tmp_path, battle_lab=False)

    def prepare(sheet):
        sheet["inventory"].append({
            "id": "test-potion", "definition_id": "potion-of-healing",
            "quantity": 2, "identified": True,
        })

    with TestClient(app) as client:
        rid, actor_id, _ = setup_encounter(app, client, monkeypatch, prepare=prepare)
        board = info(client, rid)
        row = next(row for row in board["actions"] if row["id"] == DRINK)
        assert any(item["id"] == "test-potion" and item["quantity"] == 2 for item in row["items"])
        intent = dict(action_id=DRINK, item_id="test-potion", targets=[actor_id])
        result = operate(client, rid, board, "act", intent=intent)
        assert result.status_code == 200, result.text
        repeated = operate(client, rid, board, "act", intent=intent)
        assert repeated.status_code == 200 and repeated.json() == result.json()
        saved = app.state.store.get("rooms", rid)
        items = saved["characters"][0]["dnd"]["inventory"]
        assert next(item for item in items if item["id"] == "test-potion")["quantity"] == 1
        assert saved["combat_v2"]["state"]["creatures"][actor_id]["items"]["test-potion"]["quantity"] == 1


def test_loading_limits_extra_attack_and_ammunition_is_spent_once():
    state, fighter, target, _ = setup()
    fighter.classes = {"fighter": 5}
    fighter.hand_weapons = {"main_hand": "light-crossbow"}
    fighter.weapons = {"light-crossbow": Weapon(
        id="light-crossbow", mode="ranged", reach=320, normal_reach=80,
        attack_bonus=6, hands=2, instance_id="bow",
    )}
    fighter.items["arrows"] = BattleItem(name="箭", quantity=1, effect="ammunition", definition_id="arrow")
    fighter.items["bolts"] = BattleItem(name="弩矢", quantity=2, effect="ammunition", definition_id="bolt")
    engine = CombatEngine(roll)
    state = use(engine, state, ATTACK, target_id=target.id, weapon_id="light-crossbow").state
    assert state.current.fighter_attacks == 1 and state.current.items["bolts"].quantity == 1
    with pytest.raises(ValueError, match="装填"):
        use(engine, state, ATTACK, target_id=target.id, weapon_id="light-crossbow")
    assert state.current.fighter_attacks == 1
    assert state.current.items["bolts"].quantity == state.current.items["arrows"].quantity == 1


def test_throw_consumable_replaces_one_fighter_attack_and_saves_for_no_damage():
    state, fighter, target, _ = setup()
    fighter.classes = {"fighter": 5}
    fighter.items["acid"] = BattleItem(
        name="酸液", quantity=2, effect="throw-save", reach=20,
        saving_throw="dex", damage_type="acid", dice=2, sides=6,
    )
    engine = CombatEngine(roll)
    state = use(engine, state, THROW, item_id="acid", targets=[target.id]).state
    assert state.current.fighter_attacks == 1
    assert state.creatures[target.id].hp == target.hp - 8
    state.creatures[target.id].saves["dex"] = 20
    state = use(engine, state, THROW, item_id="acid", targets=[target.id]).state
    assert state.current.fighter_attacks == 0 and state.current.items["acid"].quantity == 0
    assert state.creatures[target.id].hp == target.hp - 8


def test_archery_applies_to_dart_but_not_thrown_spear():
    from app.combat_v2.equipment import weapon_use
    from app.combat_v2.paladin import weapon_style

    _, fighter, _, _ = setup()
    fighter.fighting_styles = ["archery"]
    dart = Weapon(id="dart", mode="ranged", reach=60, normal_reach=20, thrown=True)
    spear = Weapon(id="spear")
    assert weapon_style(fighter, weapon_use(fighter, dart, "thrown"))[0] == 2
    assert weapon_style(fighter, weapon_use(fighter, spear, "thrown"))[0] == 0


def test_unarmed_style_uses_current_hand_slots():
    from app.combat_v2.equipment import weapon_use

    state, fighter, _, _ = setup()
    fighter.fighting_styles = ["unarmed-fighting"]
    fighter.weapons["sword"].instance_id = "sword-instance"
    fighter.hand_weapons = {"main_hand": "sword"}
    unarmed = Weapon(id="unarmed", kind="unarmed")
    assert weapon_use(fighter, unarmed).damage_sides == 6
    state = use(CombatEngine(roll), state, STOW, item_id="sword").state
    assert weapon_use(state.current, unarmed).damage_sides == 8


def test_swift_quiver_uses_held_instance_without_charging_ammunition():
    from app.combat_v2.spells.level_05.quiver import SWIFT

    state, ranger, target, _ = setup(SWIFT)
    ranger.classes = {"ranger": 17}
    ranger.spell_slots = {"5": 1}
    ranger.weapons = {"bow-copy": Weapon(
        id="bow-copy", base_id="longbow", instance_id="bow-copy", mode="ranged",
        hands=2, reach=600, normal_reach=150, attack_bonus=6, damage_sides=8,
    )}
    ranger.hand_weapons = {}
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, SWIFT, slot=5, option="bow-copy", targets=[target.id, target.id])
    ranger.hand_weapons = {"main_hand": "bow-copy"}
    result = use(engine, state, SWIFT, slot=5, option="bow-copy", targets=[target.id, target.id])
    assert result.state.creatures[target.id].hp == target.hp - 8
    assert not any(event["kind"] == "item_consumed" for event in result.events)


def test_bond_summons_only_the_bound_copy_into_an_open_hand():
    from app.combat_v2.fighter import BOND
    from app.combat_v2.party import creature_from_sheet
    from test_class_abilities import build

    _, character, _ = build("fighter", 5, "eldritch-knight")
    character["dnd"].update(
        inventory_version=1, weapons=["longsword"], shield=False,
        inventory=[
            {"id": "ordinary", "definition_id": "longsword", "quantity": 1},
            {"id": "bound", "definition_id": "longsword", "quantity": 1, "war_bond": character["id"]},
        ],
        equipment_slots={"main_hand": "ordinary"}, eldritch_bonds=["bound"],
    )
    state, _, target, _ = setup()
    previous = state.current.id
    fighter = creature_from_sheet(character, point(0))
    state.creatures.pop(previous)
    state.creatures[fighter.id] = fighter
    state.order[0] = fighter.id
    assert fighter.fighter_bonds == ["bound"]
    assert fighter.fighter_unavailable_weapons == ["bound"]
    state = use(CombatEngine(roll), state, BOND, option="bound").state
    assert state.current.hand_weapons == {"main_hand": "longsword", "off_hand": "bound"}
    assert not state.current.fighter_unavailable_weapons
    assert state.creatures[target.id].hp == target.hp
