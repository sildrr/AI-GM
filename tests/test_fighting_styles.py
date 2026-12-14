"""Reviewed fighting styles through actual weapon, spell, reaction and growth paths."""

import copy
import pytest
from app import (
    dnd2024 as dnd,
    rule_passives as passives,
    rule_runtime as rt,
    rule_decisions as decisions,
    character_rules as cr,
    rules,
    tactical,
)
from app.rule_library import library
from test_class_abilities import build
from test_battle_improvements import command, fallen


@pytest.fixture(autouse=True)
def private_versions(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path / "runtime"))


def choose(room, c, *styles):
    room["host"] = "host"
    c["dnd"]["rule_selections"] = {
        str(i): dict(entry_id="feat:" + key, name=key, level=1)
        for i, key in enumerate(styles)
    }
    passives.sync(room, c)


def roller(monkeypatch, twenty=15, other=2):
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda n, s: [twenty if s == 20 else other] * n
    )


def turn(room, c):
    room["combat"]["index"] = room["combat"]["order"].index(c["id"])
    room["combat"]["budgets"][c["id"]] = dnd.budget(c)


def answer(room, choice="accept", selections=None):
    w = decisions.public(room, "host")[0]
    return decisions.answer(
        room,
        "host",
        dict(
            window_id=w["id"],
            choice=choice,
            selections=selections or [],
            expected_revision=room["revision"],
            control_version=w["control_version"],
        ),
    )


def attack(room, c, e, weapon, **p):
    return command(
        room,
        c,
        "action",
        action="attack",
        target_id=e["id"],
        parameters=dict(weapon=weapon, **p),
    )


def test_all_ten_styles_have_complete_ready_source_mappings():
    from app.rules_content import get, entries

    styles = [e for e in entries().values() if e.get("category") == "fighting"]
    assert len(styles) == 10
    for row in styles:
        assert get(row["id"])["implementation"]["state"] == "executable"
    assert len(library().definitions) == len(list((library().root / "rules").rglob("*.rule.json")))


def test_archery_only_ranged_weapon_not_thrown_or_spell(monkeypatch):
    room, c, e = build()
    c["dnd"]["weapons"] = ["longbow", "dagger"]
    c["dnd"]["shield"] = False
    choose(room, c, "archery")
    roller(monkeypatch)
    before = dnd.modifier(c["dnd"]["abilities"]["dex"]) + c["dnd"]["proficiency"]
    hit = attack(room, c, e, "longbow")
    assert hit["attack"]["bonus"] == before + 2
    turn(room, c)
    hit = attack(room, c, e, "dagger", attack_mode="ranged")
    assert (
        hit["attack"]["bonus"]
        == max(
            dnd.modifier(c["dnd"]["abilities"]["str"]),
            dnd.modifier(c["dnd"]["abilities"]["dex"]),
        )
        + c["dnd"]["proficiency"]
    )


@pytest.mark.parametrize(
    "shield,other,versatile,bonus",
    [(True, False, False, 2), (False, True, False, 0), (False, False, True, 0)],
)
def test_dueling_hands_and_shield(monkeypatch, shield, other, versatile, bonus):
    room, c, e = build()
    c["dnd"]["weapons"] = ["longsword"] + (["dagger"] if other else [])
    c["dnd"]["shield"] = shield
    choose(room, c, "dueling")
    roller(monkeypatch)
    result = attack(room, c, e, "longsword", versatile="on" if versatile else "off")
    assert (
        result["damage"]["original_incoming"]
        == 2 + dnd.modifier(c["dnd"]["abilities"]["str"]) + bonus
    )


def test_thrown_weapon_bonus_is_only_for_ranged_use(monkeypatch):
    room, c, e = build()
    c["dnd"]["weapons"] = ["dagger"]
    c["dnd"]["shield"] = False
    choose(room, c, "thrown-weapon-fighting")
    roller(monkeypatch)
    melee = attack(room, c, e, "dagger")
    turn(room, c)
    thrown = attack(room, c, e, "dagger", attack_mode="ranged")
    assert (
        thrown["damage"]["original_incoming"]
        == melee["damage"]["original_incoming"] + 2
    )


def test_great_weapon_floor_applies_per_die_and_to_critical(monkeypatch):
    room, c, e = build()
    c["dnd"]["weapons"] = ["greatsword"]
    c["dnd"]["shield"] = False
    choose(room, c, "great-weapon-fighting")
    roller(monkeypatch, twenty=20, other=1)
    result = attack(room, c, e, "greatsword")
    assert result["critical"] and result["damage"][
        "original_incoming"
    ] == 12 + dnd.modifier(c["dnd"]["abilities"]["str"])
    adjusted = [r for r in result["rolls"] if r.get("minimum_face")]
    assert len(adjusted) == 2 and all(
        r["raw_rolls"] == [[1, 1]] and r["rolls"] == [[3, 3]] for r in adjusted
    )


def test_great_weapon_floor_requires_two_handed_attack(monkeypatch):
    room, c, e = build()
    c["dnd"]["weapons"] = ["longsword"]
    c["dnd"]["shield"] = False
    choose(room, c, "great-weapon-fighting")
    roller(monkeypatch, other=1)
    one = attack(room, c, e, "longsword")
    turn(room, c)
    two = attack(room, c, e, "longsword", versatile="on")
    assert two["damage"]["original_incoming"] == one["damage"]["original_incoming"] + 2


@pytest.mark.parametrize("style", [False, True])
def test_light_extra_cost_bonus_once_and_modifier_only_with_style(monkeypatch, style):
    room, c, e = build()
    c["dnd"]["weapons"] = ["shortsword", "dagger"]
    c["dnd"]["shield"] = False
    c["dnd"]["masteries"] = []
    if style:
        choose(room, c, "two-weapon-fighting")
    roller(monkeypatch)
    attack(room, c, e, "shortsword")
    remaining = room["combat"]["budgets"][c["id"]]["attacks"]
    extra = attack(room, c, e, "dagger", attack_kind="light_extra")
    ability = max(
        dnd.modifier(c["dnd"]["abilities"]["str"]),
        dnd.modifier(c["dnd"]["abilities"]["dex"]),
    )
    assert extra["damage"]["original_incoming"] == 2 + (
        ability if style else min(0, ability)
    )
    b = room["combat"]["budgets"][c["id"]]
    assert b["bonus"] == 0 and b["attacks"] == remaining
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        attack(room, c, e, "dagger", attack_kind="light_extra")
    assert room == before


def test_nick_extra_attack_uses_no_bonus_and_still_only_once(monkeypatch):
    room, c, e = build()
    c["dnd"]["weapons"] = ["shortsword", "dagger"]
    c["dnd"]["shield"] = False
    c["dnd"]["masteries"] = ["dagger"]
    roller(monkeypatch)
    attack(room, c, e, "shortsword")
    result = attack(room, c, e, "dagger", attack_kind="light_extra")
    assert room["combat"]["budgets"][c["id"]]["bonus"] == 1
    with pytest.raises(ValueError):
        attack(room, c, e, "dagger", attack_kind="light_extra")


def test_light_extra_cannot_reuse_same_weapon_or_start_without_source():
    room, c, e = build()
    c["dnd"]["weapons"] = ["shortsword"]
    c["dnd"]["shield"] = False
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        attack(room, c, e, "shortsword", attack_kind="light_extra")
    assert room == before


@pytest.mark.parametrize(
    "armed,shield,die", [(False, False, 8), (True, False, 6), (False, True, 6)]
)
def test_unarmed_style_uses_d6_or_d8_according_to_holding(
    monkeypatch, armed, shield, die
):
    room, c, e = build()
    c["dnd"]["weapons"] = ["longsword"] if armed else []
    c["dnd"]["shield"] = shield
    choose(room, c, "unarmed-fighting")
    roller(monkeypatch, other=die)
    result = command(room, c, "unarmed", target_id=e["id"], choice="damage")
    assert result["damage"]["original_incoming"] == die + dnd.modifier(
        c["dnd"]["abilities"]["str"]
    )


def test_unarmed_style_does_not_reduce_high_level_monk_die(monkeypatch):
    room, c, e = build("monk", 11)
    c["dnd"]["weapons"] = []
    c["dnd"]["shield"] = False
    c["dnd"]["armor"] = "none"
    choose(room, c, "unarmed-fighting")
    roller(monkeypatch, other=10)
    result = command(room, c, "unarmed", target_id=e["id"], choice="damage")
    assert result["damage"]["original_incoming"] == 10 + max(
        dnd.modifier(c["dnd"]["abilities"][a]) for a in ["str", "dex"]
    )


def defending(style):
    room, c, e = build()
    c["dnd"]["weapons"] = ["longsword"]
    c["dnd"]["shield"] = style == "protection"
    ally = fallen(room, x=1, y=2)
    ally["hp"] = ally["max_hp"] = 100
    ally["conditions"] = []
    room["combat"]["positions"][e["id"]] = dict(x=2, y=2)
    e["dnd"]["enemy_range"] = [5, 5]
    choose(room, c, style)
    turn(room, e)
    return room, c, e, ally


def test_protection_asks_owner_and_persists_without_extra_reaction(monkeypatch):
    room, c, e, ally = defending("protection")
    roller(monkeypatch)
    waiting = command(room, e, "attack", target_id=ally["id"], weapon="npc")
    assert waiting["waiting_for_rule_decision"]
    result = answer(room)
    assert (
        result["attack"]["disadvantage"]
        and room["combat"]["budgets"][c["id"]]["reaction"] == 0
    )
    turn(room, e)
    result = command(room, e, "attack", target_id=ally["id"], weapon="npc")
    assert result["attack"]["disadvantage"] and not decisions.pending(room)


def test_protection_decline_or_missing_shield_does_not_spend_reaction(monkeypatch):
    room, c, e, ally = defending("protection")
    roller(monkeypatch)
    command(room, e, "attack", target_id=ally["id"], weapon="npc")
    result = answer(room, "decline")
    assert (
        room["combat"]["budgets"][c["id"]]["reaction"] == 1
        and not result["attack"]["disadvantage"]
    )
    c["dnd"]["shield"] = False
    turn(room, e)
    result = command(room, e, "attack", target_id=ally["id"], weapon="npc")
    assert not result.get("waiting_for_rule_decision")


def test_protection_ends_when_guard_leaves_and_does_not_resume(monkeypatch):
    from app import rule_world

    room, c, e, ally = defending("protection")
    roller(monkeypatch)
    command(room, e, "attack", target_id=ally["id"], weapon="npc")
    answer(room)
    origin = copy.deepcopy(room["combat"]["positions"][c["id"]])
    room["combat"]["positions"][c["id"]] = dict(x=0, y=0)
    rule_world.moved(room, c["id"], origin, dict(x=0, y=0), forced=True)
    room["combat"]["positions"][c["id"]] = origin
    assert not any(e.get("type") == "style_protection" for e in ally["dnd"]["effects"])


def test_interception_only_after_hit_and_before_resistance(monkeypatch):
    room, c, e, ally = defending("interception")
    roller(monkeypatch, other=4)
    ally["dnd"]["resistances"] = ["slashing"]
    before = ally["hp"]
    command(room, e, "attack", target_id=ally["id"], weapon="npc")
    result = answer(room)
    damage = result["damage"]
    assert (
        damage["intercepted"] > 0
        and damage["applied"]
        == max(0, damage["original_incoming"] - damage["intercepted"]) // 2
    )
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 0


def test_interception_does_not_apply_to_miss_or_save_damage(monkeypatch):
    room, c, e, ally = defending("interception")
    roller(monkeypatch, twenty=1)
    result = command(room, e, "attack", target_id=ally["id"], weapon="npc")
    assert not result["hit"] and not decisions.pending(room)
    dnd.damage(room, ally, 10, "fire", spell=True)
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 1


def test_unarmed_grapple_damage_is_optional_and_chooses_real_grapple(monkeypatch):
    room, c, e = build()
    c["dnd"]["weapons"] = []
    c["dnd"]["shield"] = False
    choose(room, c, "unarmed-fighting")
    roller(monkeypatch, twenty=1, other=3)
    command(room, c, "unarmed", target_id=e["id"], choice="grapple")
    room["combat"]["order"] = [e["id"], c["id"]]
    turn(room, e)
    before = e["hp"]
    waiting = command(room, e, "end_turn")
    assert waiting["waiting_for_rule_decision"]
    w = decisions.public(room, "host")[0]
    assert w["parameters"][0]["options"] == [e["id"]]
    answer(
        room,
        selections=[dict(id="target", value=dict(kind="actor", actor_ids=[e["id"]]))],
    )
    assert e["hp"] == before - 3 and room["combat"]["budgets"][c["id"]]["action"] == 1


def test_style_retrain_only_during_fighter_level_confirmation_and_replaces_effect():
    room, c, e = build("fighter", 2)
    room["combat"]["active"] = False
    c["dnd"]["detailed_rules"] = True
    cr.select(room, c, dict(choice_id="fighting-style", entry_id="feat:defense"))
    with pytest.raises(ValueError):
        cr.replace_style(room, c, dict(entry_id="feat:archery"))
    c["dnd"]["level"] = 3
    c["dnd"]["level_confirmation"] = dict(
        id="upgrade", from_level=2, to_level=3, changes=[]
    )
    cr.replace_style(room, c, dict(entry_id="feat:archery"))
    assert c["dnd"]["rule_selections"]["fighting-style"]["entry_id"] == "feat:archery"
    assert not any(
        x["definition_id"] == "feat.defense" for x in c["dnd"].get("rule_derived", [])
    )
    with pytest.raises(ValueError):
        cr.replace_style(room, c, dict(entry_id="feat:dueling"))


def test_champion_seven_gets_second_style_and_cannot_duplicate():
    room, c, e = build("fighter", 7, "champion")
    room["combat"]["active"] = False
    c["dnd"]["detailed_rules"] = True
    cr.select(room, c, dict(choice_id="fighting-style", entry_id="feat:defense"))
    assert any(r["id"] == "additional-fighting-style" for r in cr.requirements(c))
    with pytest.raises(ValueError):
        cr.select(
            room,
            c,
            dict(choice_id="additional-fighting-style", entry_id="feat:defense"),
        )
    cr.select(
        room, c, dict(choice_id="additional-fighting-style", entry_id="feat:archery")
    )
    assert not any(
        r["category"] == "fighting" for r in cr.requirements(c) if r.get("category")
    )


@pytest.mark.parametrize("style", ["protection", "interception"])
@pytest.mark.parametrize("spell", ["fire-bolt", "ray-of-sickness"])
def test_styles_react_to_native_and_template_spell_attacks(monkeypatch, style, spell):
    room, c, caster, ally = defending(style)
    roller(monkeypatch)
    caster["dnd"] = dnd.make_sheet(caster, class_id="wizard")
    caster["dnd"].update(level=5, slots=dnd.slots("wizard", 5), prepared=[spell])
    dnd.refresh(caster)
    turn(room, caster)
    waiting = command(
        room,
        caster,
        "cast",
        spell=spell,
        slot_level=1 if spell == "ray-of-sickness" else 0,
        targets=[ally["id"]],
    )
    assert waiting["waiting_for_rule_decision"]
    result = answer(room)
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 0
    if style == "protection":
        assert any(e.get("type") == "style_protection" for e in ally["dnd"]["effects"])


def test_style_effect_import_checks_trusted_spec(monkeypatch):
    from app.rule_state_validation import restore

    room, c, e = build()
    choose(room, c, "archery")
    imported = copy.deepcopy(room)
    restore(imported)
    row = next(
        e
        for e in imported["characters"][0]["dnd"]["effects"]
        if e.get("type") == "combat_style"
    )
    row["spec"]["attack_bonus"]["value"] = 99
    with pytest.raises(ValueError, match="受信规则"):
        restore(imported)


def test_light_two_identical_daggers_use_different_item_instances(monkeypatch):
    from app import inventory
    from test_inventory import give

    room, c, e = build()
    inventory.ensure_room(room)
    for slot in ["main_hand", "off_hand"]:
        c["dnd"]["equipment_slots"].pop(slot, None)
    a = give(room, c, "dagger")
    give(room, c, "dagger")
    b = inventory.split(c, a["id"], 1)
    c["dnd"]["equipment_slots"].update(main_hand=a["id"], off_hand=b["id"])
    inventory.sync(room, c)
    c["dnd"]["masteries"] = []
    choose(room, c, "two-weapon-fighting")
    roller(monkeypatch)
    attack(room, c, e, "dagger", hand="main_hand")
    extra = attack(room, c, e, "dagger", attack_kind="light_extra", hand="off_hand")
    assert extra["hit"] and room["combat"]["budgets"][c["id"]]["bonus"] == 0


def test_fighter_can_replace_style_from_api_without_host_manual_edits(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import create_app

    app = create_app(tmp_path)
    with TestClient(app) as client:
        client.post(
            "/api/auth/register",
            json=dict(username="host", password="test-password-123"),
        )
        room = client.post("/api/rooms", json=dict(name="风格升级")).json()
        rid = room["id"]
        cid = room["characters"][0]["id"]
        with app.state.store.edit(rid) as live:
            live["party_confirmed"] = True
            c = live["characters"][0]
            c["dnd"].update(
                class_id="fighter",
                level=2,
                detailed_rules=True,
                rule_selections={
                    "fighting-style": dict(
                        entry_id="feat:defense", name="防御", level=1, ability_boosts={}
                    )
                },
                level_confirmation=dict(
                    id="upgrade", from_level=1, to_level=2, changes=[]
                ),
            )
        response = client.post(
            f"/api/rooms/{rid}/dnd/command",
            json=dict(
                request_id="retrain-style",
                command=dict(
                    op="replace_fighting_style", actor_id=cid, entry_id="feat:archery"
                ),
            ),
        )
        assert response.status_code == 200, response.text
        c = app.state.store.get("rooms", rid)["characters"][0]
        assert (
            c["dnd"]["rule_selections"]["fighting-style"]["entry_id"] == "feat:archery"
        )


def test_great_weapon_floor_replays_identical_dice_through_interception(monkeypatch):
    room, c, e = build()
    c["dnd"]["weapons"] = ["greatsword"]
    c["dnd"]["shield"] = False
    choose(room, c, "great-weapon-fighting")
    guard = room["combat"]["enemies"][1]
    room["combat"]["positions"][guard["id"]] = dict(x=2, y=2)
    guard["dnd"]["shield"] = True
    guard["dnd"]["rule_grants"] = ["feat.interception"]
    passives.sync(room, guard)
    roller(monkeypatch, other=1)
    waiting = attack(room, c, e, "greatsword")
    assert waiting["waiting_for_rule_decision"]
    before = e["hp"]
    result = answer(room)
    assert result["damage"]["intercepted"] > 0
    adjusted = [r for r in result["rolls"] if r.get("minimum_face")]
    assert adjusted[0]["raw_rolls"] == [[1, 1]] and adjusted[0]["rolls"] == [[3, 3]]


def test_versatile_two_hands_rejects_occupied_offhand(monkeypatch):
    from app import inventory
    from test_inventory import give

    room, c, e = build()
    inventory.ensure_room(room)
    c["dnd"]["equipment_slots"].clear()
    sword = give(room, c, "longsword")
    dagger = give(room, c, "dagger")
    c["dnd"]["equipment_slots"].update(main_hand=sword["id"], off_hand=dagger["id"])
    inventory.sync(room, c)
    choose(room, c, "great-weapon-fighting")
    with pytest.raises(ValueError, match="另一只手"):
        attack(room, c, e, "longsword", versatile="on")
