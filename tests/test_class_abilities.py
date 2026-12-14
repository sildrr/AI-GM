"""Behavioural checks for the first executable class-ability batch."""

import copy
import pytest
from app import class_abilities as abilities, dnd2024 as dnd, tactical, rules
from app.main import character
from test_battle_improvements import setup, command, fallen


def build(cls="fighter", level=5, subclass=None):
    room, c = setup()
    c["dnd"] = dnd.make_sheet(c, class_id=cls)
    c["dnd"].update(level=level, slots=dnd.slots(cls, level))
    if subclass:
        c["dnd"]["subclass"] = subclass
    c["max_hp"] = 100
    c["hp"] = 100
    dnd.refresh(c)
    if subclass == "eldritch-knight":
        from app.rule_passives import sync

        sync(room, c)
    for enemy in room["combat"]["enemies"]:
        enemy["hp"] = enemy["max_hp"] = 1000
    enemy = room["combat"]["enemies"][0]
    room["combat"]["positions"][enemy["id"]] = {"x": 2, "y": 1}
    return room, c, enemy


def fixed(monkeypatch, n):
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda count, sides: [min(n, sides)] * count
    )


def option(room, c, key):
    return next(x for x in abilities.options(room, c) if x["id"] == key)


def test_action_surge_nonmagic_budget_stays_separate_from_magic(monkeypatch):
    room, c, enemy = build()
    fixed(monkeypatch, 10)
    b = room["combat"]["budgets"][c["id"]]
    command(room, c, "feature", feature="action_surge")
    assert b["action"] == 1 and b["nonmagic_actions"] == 1
    assert abilities.remaining(c, "action_surge") == 0
    c["dnd"].update(prepared=["fire-bolt"], spellcasting="int")
    command(room, c, "cast", spell="fire-bolt", targets=[enemy["id"]])
    assert b["action"] == 0 and b["nonmagic_actions"] == 1
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="资源"):
        command(room, c, "cast", spell="fire-bolt", targets=[enemy["id"]])
    assert room == before
    command(room, c, "attack", target_id=enemy["id"], weapon=c["dnd"]["weapons"][0])
    assert b["nonmagic_actions"] == 0 and b["attacks"] == 1


def test_surge_once_each_turn_even_with_two_uses_and_short_rest_recovers():
    room, c, _ = build(level=17)
    command(room, c, "feature", feature="action_surge")
    assert abilities.remaining(c, "action_surge") == 1
    with pytest.raises(ValueError, match="本回合"):
        command(room, c, "feature", feature="action_surge")
    room["combat"]["serial"] += 1
    assert option(room, c, "action_surge")["available"]
    command(room, c, "feature", feature="action_surge")
    room["combat"]["active"] = False
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="short"))
    assert abilities.remaining(c, "action_surge") == 2


def test_resource_migration_never_refills_on_read_and_grows_by_new_entitlement():
    room, c, _ = build("cleric", 5)
    before = copy.deepcopy(room)
    assert option(room, c, "divine_spark_heal")["remaining"] == 2
    assert room == before
    abilities.sync(c)
    c["dnd"]["resources"]["channel_divinity"] = 0
    assert option(room, c, "divine_spark_heal")["remaining"] == 0
    c["dnd"]["level"] = 6
    assert option(room, c, "divine_spark_heal")["remaining"] == 1
    abilities.sync(c)
    assert c["dnd"]["resources"]["channel_divinity"] == 1
    abilities.sync(c)
    assert c["dnd"]["resources"]["channel_divinity"] == 1
    room["combat"]["active"] = False
    dnd.rest(room, c, "short")
    assert c["dnd"]["resources"]["channel_divinity"] == 2
    dnd.rest(room, c, "long")
    assert c["dnd"]["resources"]["channel_divinity"] == 3


def test_divine_spark_cannot_target_self_but_can_rescue_fallen(monkeypatch):
    room, c, _ = build("cleric", 7)
    fixed(monkeypatch, 4)
    ally = fallen(room)
    ally["max_hp"] = 40
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="目标"):
        command(room, c, "feature", feature="divine_spark_heal", target_id=c["id"])
    assert room == before
    result = command(
        room, c, "feature", feature="divine_spark_heal", target_id=ally["id"]
    )
    assert result["healing"]["healed"] == 8 + dnd.modifier(c["dnd"]["abilities"]["wis"])
    assert ally["hp"] > 0 and "unconscious" not in ally["conditions"]
    assert c["dnd"]["resources"]["channel_divinity"] == 2  # level7 has three
    assert room["combat"]["budgets"][c["id"]]["action"] == 0


@pytest.mark.parametrize("kind", ["radiant", "necrotic"])
def test_divine_spark_saves_half_and_obeys_server_visibility(monkeypatch, kind):
    room, c, enemy = build("cleric", 2)
    fixed(monkeypatch, 4)
    result = command(
        room, c, "feature", feature="divine_spark_" + kind, target_id=enemy["id"]
    )
    assert result["damage"]["incoming"] == 4 + dnd.modifier(
        c["dnd"]["abilities"]["wis"]
    )
    assert not result["save"]["success"]
    room["combat"]["budgets"][c["id"]]["action"] = 1
    room["combat"]["positions"][enemy["id"]] = {"x": 10, "y": 6}
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="目标"):
        command(
            room,
            c,
            "feature",
            feature="divine_spark_" + kind,
            target_id=enemy["id"],
            distance=0,
        )
    assert room == before


def test_preserve_life_allocation_is_atomic_and_capped_at_half():
    room, c, _ = build("cleric", 3, "life-domain")
    ally = fallen(room)
    ally["max_hp"] = 21
    c["hp"] = 1
    invalid = [dict(target_id=c["id"], amount=10), dict(target_id=ally["id"], amount=6)]
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="上限"):
        command(room, c, "feature", feature="preserve_life", allocations=invalid)
    assert room == before
    result = command(
        room,
        c,
        "feature",
        feature="preserve_life",
        allocations=[
            dict(target_id=c["id"], amount=5),
            dict(target_id=ally["id"], amount=10),
        ],
    )
    assert c["hp"] == 6 and ally["hp"] == 10 and "unconscious" not in ally["conditions"]
    assert sum(x["healed"] for x in result["healing"]) == 15
    assert c["dnd"]["resources"]["channel_divinity"] == 1


def test_life_spell_healing_bonuses_maximization_and_self_heal(monkeypatch):
    room, c, _ = build("cleric", 17, "life-domain")
    fixed(monkeypatch, 1)
    ally = fallen(room)
    ally["max_hp"] = 100
    c["hp"] = 50
    c["dnd"]["prepared"] = ["cure-wounds"]
    result = command(
        room, c, "cast", spell="cure-wounds", slot_level=2, targets=[ally["id"]]
    )
    assert (
        result["effects"][0]["healed"]
        == 32 + dnd.modifier(c["dnd"]["abilities"]["wis"]) + 4
    )
    assert c["hp"] == 54
    assert result["effects"][1]["blessed_healer"]["healed"] == 4
    assert c["dnd"]["slots"]["2"]["remaining"] == 2


def test_arcane_recovery_selects_exact_slots_and_expires_after_another_action():
    room, c, _ = build("wizard", 5)
    room["combat"]["active"] = False
    s = c["dnd"]
    s["slots"]["1"]["remaining"] = 0
    s["slots"]["2"]["remaining"] = 0
    assert not option(room, c, "arcane_recovery")["available"]
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="short"))
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="超过"):
        dnd.execute(
            room,
            dict(
                op="feature",
                actor_id=c["id"],
                feature="arcane_recovery",
                restore_slots=[2, 2],
            ),
        )
    assert room == before
    dnd.execute(
        room,
        dict(
            op="feature",
            actor_id=c["id"],
            feature="arcane_recovery",
            restore_slots=[2, 1],
        ),
    )
    assert s["slots"]["2"]["remaining"] == 1 and s["slots"]["1"]["remaining"] == 1
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="short"))
    assert not option(room, c, "arcane_recovery")[
        "available"
    ]  # short rest does not refill daily use
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="long"))
    assert s["resources"]["arcane_recovery"] == 1
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="short"))
    dnd.execute(room, dict(op="check", actor_id=c["id"], ability="int"))
    assert not s.get("arcane_recovery_window")


def test_ward_is_created_by_slot_cast_then_absorbs_before_temp_hp_and_concentration(
    monkeypatch,
):
    room, c, _ = build("wizard", 3, "abjurer")
    fixed(monkeypatch, 1)
    s = c["dnd"]
    s["prepared"] = ["mage-armor"]
    command(room, c, "cast", spell="mage-armor", slot_level=1, targets=[c["id"]])
    maximum = 6 + dnd.modifier(s["abilities"]["int"])
    assert s["arcane_ward"] == dict(hp=maximum, max_hp=maximum)
    assert c["ac"] == 13 + dnd.modifier(s["abilities"]["dex"])
    s["resistances"] = ["fire"]
    s["temp_hp"] = 3
    s["concentration"] = dict(spell="bless")
    with rules.capture_rolls() as rolls:
        result = dnd.damage(room, c, 8, "fire")
    assert result["ward_absorbed"] == 4 and result["applied"] == 0 and not rolls
    assert s["temp_hp"] == 3 and s["concentration"] and c["hp"] == 100
    command(room, c, "feature", feature="recharge_ward", slot_level=2)
    assert s["arcane_ward"]["hp"] == maximum and s["slots"]["2"]["remaining"] == 1
    dnd.damage(room, c, 100)
    assert s["arcane_ward"]["hp"] == 0
    # Exhausted ward is recharged, not recreated at full HP.
    room["combat"]["budgets"][c["id"]]["action"] = 1
    room["combat"]["serial"] += 1
    command(room, c, "cast", spell="mage-armor", slot_level=1, targets=[c["id"]])
    assert s["arcane_ward"]["hp"] == 2
    room["combat"]["active"] = False
    dnd.rest(room, c, "long")
    assert "arcane_ward" not in s


def test_evoker_missed_cantrip_still_damages_but_does_not_slow(monkeypatch):
    room, c, enemy = build("wizard", 3, "evoker")
    fixed(monkeypatch, 1)
    c["dnd"]["prepared"] = ["ray-of-frost"]
    enemy["ac"] = 50
    result = command(room, c, "cast", spell="ray-of-frost", targets=[enemy["id"]])
    effect = result["effects"][0]
    assert (
        not effect["hit"] and effect["damage"]["incoming"] == 0
    )  # 1d8=1, half rounds down
    assert not any(e["type"] == "ray-of-frost" for e in enemy["dnd"]["effects"])
    room["combat"]["budgets"][c["id"]]["action"] = 1
    fixed(monkeypatch, 4)
    result = command(room, c, "cast", spell="ray-of-frost", targets=[enemy["id"]])
    assert result["effects"][0]["damage"]["incoming"] == 2


def test_sculpt_auto_saves_without_rolling_and_empowers_shared_aoe_once(monkeypatch):
    room, c, enemy = build("wizard", 10, "evoker")
    fixed(monkeypatch, 3)
    ally = fallen(room)
    ally["max_hp"] = 50
    ally["hp"] = 50
    ally["conditions"] = []
    c["dnd"]["prepared"] = ["fireball"]
    with rules.capture_rolls() as rolls:
        result = dnd.cast(
            room,
            c,
            "fireball",
            [ally["id"], enemy["id"]],
            3,
            5,
            sculpt_targets=[ally["id"]],
        )
    safe, hurt = result["effects"]
    assert safe["save"]["automatic"] and safe["damage"]["applied"] == 0
    assert hurt["damage"]["incoming"] == 24 + dnd.modifier(c["dnd"]["abilities"]["int"])
    assert len([r for r in rolls if r["notation"].startswith("d20")]) == 1
    assert ally["hp"] == 50


def test_invalid_sculpt_intent_does_not_spend_slot_or_action():
    room, c, enemy = build("wizard", 5, "evoker")
    c["dnd"]["prepared"] = ["fireball"]
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="保护目标"):
        dnd.cast(room, c, "fireball", [enemy["id"]], 3, 5, sculpt_targets=[enemy["id"]])
    assert room == before


def test_champion_start_turn_runs_once_and_death_save_18_recovers(monkeypatch):
    room, c, _ = build("fighter", 18, "champion")
    c["hp"] = 20
    c["dnd"]["heroic_inspiration"] = False
    abilities.start_turn(room, c)
    hp = c["hp"]
    assert (
        hp == 25 + dnd.modifier(c["dnd"]["abilities"]["con"])
        and c["dnd"]["heroic_inspiration"]
    )
    abilities.start_turn(room, c)
    assert c["hp"] == hp
    c["hp"] = 0
    c["conditions"] = ["unconscious"]
    fixed(monkeypatch, 18)
    with rules.capture_rolls() as rolls:
        result = dnd.death_save(room, c)
    assert result["hp"] == 1 and rolls[0]["notation"] == "d20 adv"


def test_old_indomitable_policy_does_not_spend_without_a_decision(monkeypatch):
    room, c, _ = build("fighter", 9)
    fixed(monkeypatch, 1)
    c["dnd"]["ability_policies"] = {"auto_indomitable": True}
    result = dnd.d20(c, "wis", "save", dc=30)
    assert not result["success"] and "indomitable_bonus" not in result
    assert abilities.remaining(c, "indomitable") == 1
    assert not any(o["id"] == "auto_indomitable" for o in abilities.options(room, c))


def test_projected_ward_consumes_reaction_after_target_resistance(monkeypatch):
    room, c, _ = build("wizard", 6, "abjurer")
    ally = fallen(room)
    ally["hp"] = 30
    ally["max_hp"] = 40
    ally["conditions"] = []
    ally["dnd"]["resistances"] = ["fire"]
    c["dnd"]["arcane_ward"] = dict(hp=8, max_hp=15)
    command(room, c, "feature", feature="auto_projected_ward")
    result = dnd.damage(room, ally, 20, "fire")
    assert (
        result["projected_absorbed"] == 8
        and result["applied"] == 2
        and ally["hp"] == 28
    )
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 0
    c["dnd"]["arcane_ward"]["hp"] = 5
    result = dnd.damage(room, ally, 4, "fire")
    assert result["projected_absorbed"] == 0 and c["dnd"]["arcane_ward"]["hp"] == 5


def test_light_flare_rolls_before_attack_and_improved_version_adds_temp_hp(monkeypatch):
    room, c, enemy = build("cleric", 6, "light-domain")
    fixed(monkeypatch, 4)
    command(room, c, "feature", feature="auto_warding_flare")
    room["combat"]["positions"][enemy["id"]] = {"x": 4, "y": 1}
    room["combat"]["index"] = room["combat"]["order"].index(enemy["id"])
    result = command(room, enemy, "attack", target_id=c["id"], weapon="npc")
    assert result["attack"]["disadvantage"] and c["dnd"]["temp_hp"] > 0
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 0
    assert (
        abilities.remaining(c, "warding_flare")
        == abilities.maximum(c, "warding_flare") - 1
    )
    room["combat"]["active"] = False
    dnd.rest(room, c, "short")
    assert abilities.remaining(c, "warding_flare") == abilities.maximum(
        c, "warding_flare"
    )


def test_spell_resistance_applies_only_to_spells_and_does_not_stack(monkeypatch):
    room, c, _ = build("wizard", 14, "abjurer")
    fixed(monkeypatch, 4)
    assert dnd.damage(room, c, 10, "fire")["applied"] == 10
    c["dnd"]["resistances"] = ["fire"]
    assert dnd.damage(room, c, 10, "fire", spell=True)["applied"] == 5
    assert dnd.d20(c, "wis", "save", dc=99, spell=True)["advantage"]
    assert not dnd.d20(c, "wis", "save", dc=99)["advantage"]


def test_trickster_blessing_is_unique_and_cleared_by_source_long_rest():
    room, c, _ = build("cleric", 3, "trickery-domain")
    ally = fallen(room)
    ally["hp"] = 5
    ally["conditions"] = []
    room["host"] = "host"
    waiting = command(
        room, c, "feature", feature="blessing_of_trickster", target_id=ally["id"]
    )
    assert waiting["waiting_for_rule_decision"]
    from app import rule_decisions

    w = rule_decisions.public(room, "other")[0]
    rule_decisions.answer(
        room,
        "other",
        dict(
            window_id=w["id"],
            choice="accept",
            expected_revision=room["revision"],
            control_version=ally.get("control_version", 0),
        ),
    )
    assert dnd.d20(ally, "dex", skill="stealth")["advantage"]
    room["combat"]["budgets"][c["id"]]["action"] = 1
    command(room, c, "feature", feature="blessing_of_trickster", target_id=c["id"])
    assert not dnd.d20(ally, "dex", skill="stealth")["advantage"]
    assert dnd.d20(c, "dex", skill="stealth")["advantage"]
    room["combat"]["active"] = False
    dnd.rest(room, c, "long")
    assert not dnd.d20(c, "dex", skill="stealth")["advantage"]


def test_registry_abilities_have_verified_source_identity():
    from app import rules_content

    for a in abilities.ABILITIES.values():
        assert any(
            e.get("english_name")
            == ("Channel Divinity" if a["english"] == "Divine Spark" else a["english"])
            and e.get("subclass_id") == a["subclass"]
            and e.get("level", 0) <= a["level"]
            for e in rules_content.find("feature", class_id=a["cls"])
        )
    unsupported = next(
        e
        for e in rules_content.find("feature", class_id="wizard")
        if e["english_name"] == "Illusory Reality"
    )
    assert abilities.coverage(unsupported)["state"] == "reference"
    assert (
        abilities.coverage(
            next(
                e
                for e in rules_content.find("feature", class_id="wizard")
                if e["english_name"] == "Sculpt Spells"
            )
        )["state"]
        == "executable"
    )


def test_import_preserves_new_ability_state_and_rejects_forged_ward():
    from app.playtest_scenarios import build_items_playtest, export_items_playtest
    from app.restore import restore_bundle
    from fastapi import HTTPException

    room = build_items_playtest("host", "fake")
    c = room["characters"][0]
    c["dnd"]["subclass"] = "abjurer"
    c["dnd"]["arcane_ward"] = dict(
        hp=2, max_hp=2 * c["dnd"]["level"] + dnd.modifier(c["dnd"]["abilities"]["int"])
    )
    c["dnd"]["ability_policies"] = {"auto_projected_ward": True}
    abilities.sync(c)
    c["dnd"]["resources"]["arcane_recovery"] = 0
    bundle = export_items_playtest(room)
    restored = restore_bundle(bundle, "副本", "new-host", "fake")
    assert restored["characters"][0]["dnd"]["arcane_ward"] == c["dnd"]["arcane_ward"]
    assert (
        restored["characters"][0]["dnd"]["ability_policies"]
        == c["dnd"]["ability_policies"]
    )
    assert restored["characters"][0]["dnd"]["resources"]["arcane_recovery"] == 0
    bundle["characters"][0]["dnd"]["arcane_ward"]["hp"] = 100000
    with pytest.raises(HTTPException):
        restore_bundle(bundle, "坏存档", "new-host", "fake")


def test_http_ability_parameters_permissions_and_surge_idempotency(
    tmp_path, monkeypatch
):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from test_main_battle_flow import ready

    app = create_app(tmp_path, battle_lab=True)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as host, TestClient(app) as guest:
        rid = ready(app, host)
        prefix = "/api/rooms/" + rid
        room = app.state.store.get("rooms", rid)
        c = room["characters"][0]
        cid = c["id"]
        with app.state.store.edit(rid) as live:
            pc = live["characters"][0]
            pc["dnd"] = dnd.make_sheet(pc, class_id="fighter")
            pc["dnd"]["level"] = 9
            dnd.refresh(pc)
        assert host.post(prefix + "/battle/example").status_code == 200
        with app.state.store.edit(rid) as live:
            live["combat"]["index"] = live["combat"]["order"].index(cid)
        view = host.get(prefix + "/battle/view").json()
        payload = dict(
            request_id="fighter-surge-once",
            command=dict(
                op="feature",
                feature="action_surge",
                actor_id=cid,
                turn_id=view["combat"]["turn_id"],
            ),
        )
        first = host.post(prefix + "/dnd/command", json=payload)
        assert first.status_code == 200, first.text
        assert host.post(prefix + "/dnd/command", json=payload).status_code == 200
        saved = app.state.store.get("rooms", rid)
        assert saved["combat"]["budgets"][cid]["nonmagic_actions"] == 1
        before = copy.deepcopy(saved)
        guest.post(
            "/api/auth/register", json=dict(username="guest", password="test-password")
        )
        assert guest.post(
            prefix + "/dnd/command", json=dict(payload, request_id="outsider")
        ).status_code in (403, 404)
        assert app.state.store.get("rooms", rid) == before
        again = host.get(prefix + "/battle/view").json()
        assert any(
            o["id"] == "action_surge" and not o["available"]
            for o in again["feature_options"]
        )


def test_mage_armor_expires_after_time_and_ends_on_wearing_armor():
    room, c, _ = build("wizard", 3, "abjurer")
    room["combat"] = {}
    c["dnd"]["prepared"] = ["mage-armor"]
    dnd.execute(
        room,
        dict(
            op="cast",
            actor_id=c["id"],
            spell="mage-armor",
            targets=[c["id"]],
            slot_level=1,
        ),
    )
    assert any(e["definition_id"] == "spell.mage_armor" for e in c["dnd"]["rule_derived"])
    assert c["ac"] == 13 + dnd.modifier(c["dnd"]["abilities"]["dex"])
    dnd.execute(room, dict(op="wait", hours=8))
    assert not any(e["definition_id"] == "spell.mage_armor" for e in c["dnd"]["rule_derived"])
    dnd.cast(room, c, "mage-armor", [c["id"]], 1)
    c["dnd"]["armor"] = "leather"
    dnd.refresh(c)
    assert not any(e["definition_id"] == "spell.mage_armor" for e in c["dnd"]["rule_derived"])
    c["dnd"]["armor"] = "none"
    dnd.refresh(c)
    assert c["ac"] == 10 + dnd.modifier(c["dnd"]["abilities"]["dex"])


def test_sight_required_abilities_and_reactions_do_not_see_through_blindness():
    room, c, enemy = build("cleric", 6, "light-domain")
    command(room, c, "feature", feature="auto_warding_flare")
    c["conditions"] = ["blinded"]
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(
            room, c, "feature", feature="divine_spark_radiant", target_id=enemy["id"]
        )
    assert room == before
    assert not abilities.warding_flare(room, enemy, c)
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 1
