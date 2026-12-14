"""Real reaction windows resume one atomic attack/cast without rerolling."""

import copy
import pytest
from app import dnd2024 as dnd, rules, rule_decisions as decisions, rule_runtime, tactical
from app.rule_context import room_scope
from test_class_abilities import build
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def versions(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path / "runtime"))


def setup(cls="wizard", level=5, subclass=None):
    room, c, enemy = build(cls, level, subclass)
    room["host"] = "host"
    c["dnd"].update(prepared=["shield"], spellcasting="int", slots={"1": dict(max=2, remaining=2)})
    dnd.refresh(c)
    enemy["dnd"]["enemy_range"] = [5, 5]
    enemy["dnd"]["enemy_attack_bonus"] = c["ac"] - 9
    room["combat"]["index"] = room["combat"]["order"].index(enemy["id"])
    return room, c, enemy


def die(monkeypatch, natural=10):
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [natural if sides == 20 else min(4, sides)] * n)


def answer(room, choice="accept", rank=None):
    window = decisions.pending(room)["window"]
    return decisions.answer(room, "host", dict(
        window_id=window["id"], choice=choice, selections=[] if rank is None else [dict(id="slot", value=dict(kind="integer", value=rank))],
        expected_revision=room["revision"], control_version=window["control_version"],
    ))


def attack(room, enemy, c):
    return command(room, enemy, "attack", target_id=c["id"], weapon=enemy["dnd"]["weapons"][0])


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 5, None), ("fighter", 7, "eldritch-knight")])
def test_shield_rechecks_triggering_hit_and_spends_one_reaction_and_slot(cls, level, subclass, monkeypatch):
    room, c, enemy = setup(cls, level, subclass)
    die(monkeypatch)
    hp, ac = c["hp"], c["ac"]
    result = attack(room, enemy, c)
    assert result["waiting_for_rule_decision"]
    assert c["hp"] == hp and c["ac"] == ac
    assert c["dnd"]["slots"]["1"]["remaining"] == 2
    assert decisions.pending(room)["window"]["definition_id"] == "spell.shield"
    # Once offered, acceptance must replay the original attack roll.
    monkeypatch.setattr(rules.dice, "roll_dice", lambda *_: pytest.fail("rerolled recorded attack"))
    result = answer(room)
    assert not result["hit"] and result["damage"] is None
    assert c["hp"] == hp and c["ac"] == ac + 5
    assert result["attack"]["dc"] == ac + 5
    assert c["dnd"]["slots"]["1"]["remaining"] == 1
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 0
    assert room["combat"]["budgets"][c["id"]]["action"] == 1


def test_shield_decline_commits_original_hit_and_keeps_resources(monkeypatch):
    room, c, enemy = setup()
    die(monkeypatch)
    hp, ac = c["hp"], c["ac"]
    attack(room, enemy, c)
    result = answer(room, "decline")
    assert result["hit"] and c["hp"] < hp and c["ac"] == ac
    assert c["dnd"]["slots"]["1"]["remaining"] == 2
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 1


@pytest.mark.parametrize("unavailable", ["no_slot", "no_reaction", "slot_this_turn", "silence", "unprepared"])
def test_unavailable_shield_does_not_offer_window(unavailable, monkeypatch):
    room, c, enemy = setup()
    die(monkeypatch)
    if unavailable == "no_slot": c["dnd"]["slots"]["1"]["remaining"] = 0
    elif unavailable == "no_reaction": room["combat"]["budgets"][c["id"]]["reaction"] = 0
    elif unavailable == "slot_this_turn": c["dnd"]["slot_serial"] = room["combat"]["serial"]
    elif unavailable == "silence": c["dnd"]["effects"].append(dict(type="silence"))
    elif unavailable == "unprepared": c["dnd"]["prepared"] = []
    result = attack(room, enemy, c)
    assert not result.get("waiting_for_rule_decision") and result["hit"]


def test_shield_uses_higher_slot_when_no_first_level_slots_exist(monkeypatch):
    room, c, enemy = setup()
    c["dnd"]["slots"] = {"2": dict(max=2, remaining=2)}
    die(monkeypatch)
    attack(room, enemy, c)
    result = answer(room)
    assert not result["hit"]
    assert c["dnd"]["slots"]["2"]["remaining"] == 1


def test_shield_cannot_be_manually_cast_without_trigger():
    room, c, enemy = setup()
    room["combat"]["index"] = room["combat"]["order"].index(c["id"])
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="触发事件"):
        command(room, c, "cast", spell="shield", slot_level=1)
    assert room == before


def test_shield_does_not_cancel_natural_twenty(monkeypatch):
    room, c, enemy = setup()
    die(monkeypatch, 20)
    hp = c["hp"]
    attack(room, enemy, c)
    result = answer(room)
    assert result["hit"] and result["critical"] and c["hp"] < hp


def test_shield_blocks_magic_missile_and_expires_at_owner_next_turn_start(monkeypatch):
    room, c, enemy = setup()
    enemy["dnd"].update(prepared=["magic-missile"], spellcasting="int", slots={"1": dict(max=2, remaining=2)}, rule_grants=["spell.magic_missile"])
    dnd.refresh(enemy)
    die(monkeypatch)
    hp, ac = c["hp"], c["ac"]
    result = command(room, enemy, "cast", spell="magic-missile", slot_level=1, targets=[c["id"]])
    assert result["waiting_for_rule_decision"]
    result = answer(room)
    assert c["hp"] == hp and c["ac"] == ac + 5
    # The shield also protects against further missiles and ordinary attacks.
    with room_scope(room):
        assert dnd.damage(room, c, 15, "force", spell=True, spell_id="spell.magic_missile")["applied"] == 0
    room["combat"]["serial"] += 1
    rule_runtime.on_turn(room, "turn_start", c["id"])
    assert c["ac"] == ac
    with room_scope(room):
        assert dnd.damage(room, c, 15, "force", spell=True, spell_id="spell.magic_missile")["applied"] == 15


def counter_setup(spell="magic-missile"):
    room, c, enemy = setup()
    c["dnd"].update(prepared=["counterspell"], slots={"3": dict(max=2, remaining=2)})
    enemy["dnd"].update(prepared=[spell], spellcasting="int", slots={"1": dict(max=2, remaining=2)},
                        rule_grants=["spell." + spell.replace("-", "_")])
    dnd.refresh(enemy)
    return room, c, enemy


def test_counterspell_failed_con_save_refunds_original_slot_but_spends_action(monkeypatch):
    room, c, enemy = counter_setup()
    die(monkeypatch, 1)
    hp = c["hp"]
    result = command(room, enemy, "cast", spell="magic-missile", slot_level=1, targets=[c["id"]])
    assert result["waiting_for_rule_decision"]
    assert decisions.pending(room)["window"]["definition_id"] == "spell.counterspell"
    result = answer(room)
    assert result["interrupted"] and c["hp"] == hp
    assert enemy["dnd"]["slots"]["1"]["remaining"] == 2
    assert room["combat"]["budgets"][enemy["id"]]["action"] == 0
    assert c["dnd"]["slots"]["3"]["remaining"] == 1
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 0


def test_counterspell_successful_save_does_not_refund_original_slot(monkeypatch):
    room, c, enemy = counter_setup()
    die(monkeypatch, 20)
    hp = c["hp"]
    command(room, enemy, "cast", spell="magic-missile", slot_level=1, targets=[c["id"]])
    result = answer(room)
    assert not result.get("interrupted") and c["hp"] < hp
    assert enemy["dnd"]["slots"]["1"]["remaining"] == 1
    assert c["dnd"]["slots"]["3"]["remaining"] == 1


@pytest.mark.parametrize("reason", ["range", "blind", "self"])
def test_counterspell_only_offers_for_visible_other_creature_in_range(reason, monkeypatch):
    room, c, enemy = counter_setup()
    die(monkeypatch)
    if reason == "range":
        from app import battlefield as grid
        room["combat"]["map"] = grid.validate(dict(width=20, height=8, regions=[dict(
            id="field", name="空地", runs=[[y, 0, 20] for y in range(8)], elevation_ft=0)],
            transitions=[], obstacles=[]))
        room["combat"]["positions"][c["id"]] = dict(x=0, y=1)
        room["combat"]["positions"][enemy["id"]] = dict(x=15, y=1)
        # Magic Missile still reaches 120 feet, Counterspell does not reach 60.
    elif reason == "blind": c["conditions"].append("blinded")
    elif reason == "self":
        c["dnd"]["prepared"] = []
        enemy["dnd"]["prepared"].append("counterspell")
        enemy["dnd"]["rule_grants"].append("spell.counterspell")
        enemy["dnd"]["slots"]["3"] = dict(max=2, remaining=2)
    result = command(room, enemy, "cast", spell="magic-missile", slot_level=1, targets=[c["id"]])
    assert not result.get("waiting_for_rule_decision")


def test_counterspell_can_itself_be_countered_and_only_outer_target_is_interrupted(monkeypatch):
    room, c, enemy = counter_setup("fire-bolt")
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    enemy["dnd"]["prepared"].append("counterspell")
    enemy["dnd"]["rule_grants"].append("spell.counterspell")
    enemy["dnd"]["slots"]["3"] = dict(max=2, remaining=2)
    values = iter([1, 20])  # C fails the nested counter; original bolt hits.
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [next(values) if sides == 20 else 4] * n)
    hp = c["hp"]
    command(room, enemy, "cast", spell="fire-bolt", targets=[c["id"]])
    result = answer(room)  # C declares Counterspell, enemy receives its own window.
    assert result["waiting_for_rule_decision"]
    assert decisions.pending(room)["window"]["actor_id"] == enemy["id"]
    result = answer(room)
    assert not result.get("interrupted") and c["hp"] < hp
    assert c["dnd"]["slots"]["3"]["remaining"] == 2  # Countered slot refunded.
    assert enemy["dnd"]["slots"]["3"]["remaining"] == 1
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 0
    assert room["combat"]["budgets"][enemy["id"]]["reaction"] == 0


def test_shield_continues_protecting_against_later_attacks_without_spending_again(monkeypatch):
    room, c, enemy = setup()
    die(monkeypatch)
    ac, hp = c["ac"], c["hp"]
    attack(room, enemy, c)
    answer(room)
    room["combat"]["budgets"][enemy["id"]]["action"] = 1
    result = attack(room, enemy, c)
    assert not result["hit"] and not result.get("waiting_for_rule_decision")
    assert result["attack"]["dc"] == ac + 5 and c["hp"] == hp
    assert c["dnd"]["slots"]["1"]["remaining"] == 1


def test_shield_also_rechecks_compiled_spell_attacks(monkeypatch):
    room, c, enemy = setup()
    enemy["dnd"].update(prepared=["fire-bolt"], spellcasting="int", rule_grants=["spell.fire_bolt"])
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    # A natural 10 hits the original AC and misses the protected AC.
    enemy["dnd"]["abilities"]["int"] = 18
    dnd.refresh(enemy)
    die(monkeypatch)
    hp = c["hp"]
    result = command(room, enemy, "cast", spell="fire-bolt", targets=[c["id"]])
    assert result["waiting_for_rule_decision"]
    result = answer(room)
    assert any(e.get("hit") is False for e in result["effects"])
    assert c["hp"] == hp


def test_counterspell_does_not_trigger_for_componentless_cast(tmp_path, monkeypatch):
    import json, shutil
    from app.rule_library import ROOT, Library
    root = tmp_path / "rules"
    shutil.copytree(ROOT, root)
    path = root / "rules/shared/spells/fire-bolt.rule.json"
    document = json.loads(path.read_text())
    document["definition"]["components"] = dict(verbal=False, somatic=False, material=False)
    path.write_text(json.dumps(document))
    lib = Library(root)
    monkeypatch.setattr(rule_runtime, "library", lambda: lib)
    room, c, enemy = counter_setup("fire-bolt")
    die(monkeypatch, 1)
    result = command(room, enemy, "cast", spell="fire-bolt", targets=[c["id"]])
    assert not result.get("waiting_for_rule_decision")
    assert c["dnd"]["slots"]["3"]["remaining"] == 2


def test_shield_round_duration_expires_when_time_advances_after_combat(monkeypatch):
    room, c, enemy = setup()
    die(monkeypatch)
    ac = c["ac"]
    attack(room, enemy, c)
    answer(room)
    room["combat"]["active"] = False
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1 / 60
    rule_runtime.expire(room)
    dnd.refresh(c)
    assert c["ac"] == ac
    from app.rule_constraints import spell_immune
    assert not spell_immune(c, "spell.magic_missile")


def test_shield_pending_window_survives_json_roundtrip_and_revalidates_controller(monkeypatch):
    import json
    room, c, enemy = setup()
    die(monkeypatch)
    cid = c["id"]
    attack(room, enemy, c)
    restored = json.loads(json.dumps(room))
    window = decisions.pending(restored)["window"]
    with pytest.raises(PermissionError):
        decisions.answer(restored, "not-the-controller", dict(window_id=window["id"], choice="accept", selections=[],
            expected_revision=restored["revision"], control_version=window["control_version"]))
    result = answer(restored)
    assert not result["hit"] and not decisions.pending(restored)
    assert dnd.actor(restored, cid)["dnd"]["slots"]["1"]["remaining"] == 1


@pytest.mark.parametrize("war_caster", [False, True])
def test_shield_somatic_component_requires_free_hand_or_war_caster(war_caster, monkeypatch):
    from app import inventory
    room, c, enemy = setup("fighter", 7, "eldritch-knight")
    inventory.ensure_room(room)
    sword = inventory.add(room, inventory.items(c), "longsword", 1)[0]
    shield = inventory.add(room, inventory.items(c), "shield", 1)[0]
    c["dnd"]["equipment_slots"].update(main_hand=sword, off_hand=shield)
    inventory.sync(room, c)
    if war_caster:
        c["dnd"]["rule_selections"] = {"test": dict(entry_id="feat:war-caster", choices={})}
    enemy["dnd"]["enemy_attack_bonus"] = c["ac"] - 9
    die(monkeypatch)
    result = attack(room, enemy, c)
    assert bool(result.get("waiting_for_rule_decision")) == war_caster
    if war_caster:
        result = answer(room)
        assert not result["hit"]
    else:
        assert result["hit"] and c["dnd"]["slots"]["1"]["remaining"] == 2


def test_reaction_slot_override_is_checked_without_losing_pending_window(monkeypatch):
    room, c, enemy = setup()
    c["dnd"]["slots"]["2"] = dict(max=2, remaining=2)
    die(monkeypatch)
    attack(room, enemy, c)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="法术位不可用"):
        answer(room, rank=9)
    assert room == before
    result = answer(room, rank=2)
    assert not result["hit"]
    assert c["dnd"]["slots"]["1"]["remaining"] == 2
    assert c["dnd"]["slots"]["2"]["remaining"] == 1
