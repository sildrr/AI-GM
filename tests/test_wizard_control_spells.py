"""Control spell eligibility and lifetimes use the same shared execution path."""

import copy
import pytest
from app import dnd2024 as dnd, rules, rule_runtime, battle_preview, tactical
from app.creature_types import category
from test_class_abilities import build
from test_battle_improvements import command


def hold_caster():
    room, c, enemy = build("wizard", 9)
    c["dnd"]["prepared"] = ["hold-person"]
    return room, c, enemy


def die(monkeypatch, value):
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [min(value, sides)] * n)


def test_hold_person_failed_save_paralyzes_and_repeat_save_ends_only_target(monkeypatch):
    room, c, enemy = hold_caster()
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=4, y=1)
    die(monkeypatch, 1)
    command(room, c, "cast", spell="hold-person", slot_level=3, targets=[enemy["id"], other["id"]])
    assert "paralyzed" in enemy["conditions"] and "paralyzed" in other["conditions"]
    assert enemy["dnd"]["effective_speed"] == 0
    assert c["dnd"]["concentration"]["spell"] == "hold-person"
    # A successful repeat save ends that recipient's effect, not the other one.
    die(monkeypatch, 20)
    room["combat"]["serial"] += 1
    rule_runtime.on_turn(room, "turn_end", enemy["id"])
    assert "paralyzed" not in enemy["conditions"]
    assert "paralyzed" in other["conditions"]
    dnd.drop_concentration(room, c)
    assert "paralyzed" not in other["conditions"]


@pytest.mark.parametrize("kind", ["beast", "undead", "construct", "unknown"])
def test_hold_person_rejects_non_humanoids_before_cost_and_preview_agrees(kind):
    room, c, enemy = hold_caster()
    enemy["dnd"]["creature_type"] = kind
    before = copy.deepcopy(room)
    preview = battle_preview.preview(room, c["id"], tactical.turn_id(room), "cast", spell="hold-person", slot_level=2)
    assert enemy["id"] not in preview["targets"]
    assert room == before
    with pytest.raises(ValueError):
        command(room, c, "cast", spell="hold-person", slot_level=2, targets=[enemy["id"]])
    assert room == before


def test_hold_person_successful_initial_save_does_not_leave_concentration(monkeypatch):
    room, c, enemy = hold_caster()
    die(monkeypatch, 20)
    command(room, c, "cast", spell="hold-person", slot_level=2, targets=[enemy["id"]])
    assert "paralyzed" not in enemy["conditions"]
    assert not c["dnd"]["concentration"]


def test_hold_person_expires_at_one_minute(monkeypatch):
    room, c, enemy = hold_caster()
    die(monkeypatch, 1)
    command(room, c, "cast", spell="hold-person", slot_level=2, targets=[enemy["id"]])
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1 / 60
    rule_runtime.expire(room)
    assert "paralyzed" not in enemy["conditions"]
    assert not c["dnd"]["concentration"]


def test_improved_war_magic_reuses_hold_person_and_eldritch_strike(monkeypatch):
    from app import eldritch_knight
    room, c, enemy = build("fighter", 18, "eldritch-knight")
    c["dnd"].update(prepared=["hold-person"], spellcasting="int", slots={"2": dict(max=2, remaining=2)})
    dnd.refresh(c)
    eldritch_knight.weapon_hit(room, c, enemy)
    die(monkeypatch, 1)
    result = command(room, c, "feature", feature="improved_war_magic", targets=[enemy["id"]], parameters=dict(spell="hold-person", slot=2))
    assert "paralyzed" in enemy["conditions"]
    assert room["combat"]["budgets"][c["id"]]["attacks"] == 1
    assert c["dnd"]["slots"]["2"]["remaining"] == 1
    assert not any(e.get("type") == "eldritch_strike" for e in enemy["dnd"]["effects"])
    nested = next(effect["result"] for effect in result["effects"] if effect.get("operation") == "improved_war_magic")
    assert any(row.get("result", {}).get("disadvantage") for row in nested["trace"])


def test_creature_type_legacy_fallback_does_not_classify_unknown_npcs_as_humanoid():
    room, c, enemy = hold_caster()
    c["dnd"].pop("creature_type", None)
    enemy["dnd"].pop("creature_type", None)
    assert category(c) == "humanoid"
    assert category(enemy) == "unknown"


def test_hold_person_does_not_spend_when_more_targets_than_slot_allows():
    room, c, enemy = hold_caster()
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=4, y=1)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "cast", spell="hold-person", slot_level=2, targets=[enemy["id"], other["id"]])
    assert room == before


def test_hold_person_respects_condition_immunity_without_residual_effect(monkeypatch):
    room, c, enemy = hold_caster()
    enemy["dnd"]["condition_immunities"] = ["paralyzed"]
    die(monkeypatch, 1)
    result = command(room, c, "cast", spell="hold-person", slot_level=2, targets=[enemy["id"]])
    assert "paralyzed" not in enemy["conditions"]
    assert any(e.get("immune") for e in result["effects"])
    assert not c["dnd"]["concentration"]


def test_hold_person_repeat_save_keeps_spell_context(monkeypatch):
    room, c, enemy = hold_caster()
    die(monkeypatch, 1)
    command(room, c, "cast", spell="hold-person", slot_level=2, targets=[enemy["id"]])
    observed, original = [], dnd.d20
    def save(*args, **kwargs):
        observed.append(kwargs)
        return original(*args, **kwargs)
    monkeypatch.setattr(dnd, "d20", save)
    room["combat"]["serial"] += 1
    rule_runtime.on_turn(room, "turn_end", enemy["id"])
    assert any(row.get("spell") is True for row in observed)


def test_enemy_creature_type_survives_rehearsal_and_unknown_input_is_rejected():
    room, c, enemy = hold_caster()
    enemy["dnd"]["creature_type"] = "undead"
    rehearsal = tactical.legacy_example(room)
    assert rehearsal["enemies"][0]["creature_type"] == "undead"
    room["combat"]["active"] = False
    rehearsal["enemies"][0]["creature_type"] = "not-a-type"
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="生物类型"):
        dnd.execute(room, rehearsal)
    assert room == before


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 5, None), ("fighter", 7, "eldritch-knight")])
def test_color_spray_uses_2024_save_not_hit_point_pool_and_expires_next_caster_end(cls, level, subclass, monkeypatch):
    room, c, enemy = build(cls, level, subclass)
    c["dnd"].update(prepared=["color-spray"], spellcasting="int", slots={"1": dict(max=2, remaining=2)})
    dnd.refresh(c)
    die(monkeypatch, 1)
    hp = enemy["hp"]
    result = command(room, c, "cast", spell="color-spray", slot_level=1, target_point=dict(x=4, y=1))
    assert enemy["hp"] == hp and "blinded" in enemy["conditions"]
    assert "blinded" not in c["conditions"]
    assert result["definition_id"] == "spell.color_spray"
    rule_runtime.on_turn(room, "turn_end", c["id"])
    assert "blinded" in enemy["conditions"]
    room["combat"]["serial"] += 2
    rule_runtime.on_turn(room, "turn_end", c["id"])
    assert "blinded" not in enemy["conditions"]


def test_color_spray_successful_save_or_outside_cone_is_unaffected(monkeypatch):
    room, c, enemy = build("wizard", 5)
    c["dnd"]["prepared"] = ["color-spray"]
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=0, y=1)
    die(monkeypatch, 20)
    result = command(room, c, "cast", spell="color-spray", slot_level=1, target_point=dict(x=4, y=1))
    assert "blinded" not in enemy["conditions"] and "blinded" not in other["conditions"]
    assert enemy["id"] in [row.get("target") for row in result["trace"]]
    assert other["id"] not in [row.get("target") for row in result["trace"]]


def test_ongoing_spell_save_retains_caster_for_later_eldritch_strike(monkeypatch):
    from app import eldritch_knight
    room, c, enemy = build("fighter", 18, "eldritch-knight")
    c["dnd"].update(prepared=["hold-person"], spellcasting="int", slots={"2": dict(max=2, remaining=2)})
    dnd.refresh(c)
    die(monkeypatch, 1)
    command(room, c, "cast", spell="hold-person", slot_level=2, targets=[enemy["id"]])
    # A later weapon hit marks a creature already affected by this caster's spell.
    eldritch_knight.weapon_hit(room, c, enemy)
    seen, original = [], dnd.d20
    def save(*args, **kwargs):
        result = original(*args, **kwargs)
        seen.append(result)
        return result
    monkeypatch.setattr(dnd, "d20", save)
    room["combat"]["serial"] += 1
    rule_runtime.on_turn(room, "turn_end", enemy["id"])
    assert any(row["disadvantage"] for row in seen)
    assert not any(e.get("type") == "eldritch_strike" for e in enemy["dnd"]["effects"])


def test_charm_person_requires_humanoid_fails_save_and_ends_on_damage(monkeypatch):
    room, c, enemy = build("wizard", 5)
    c["dnd"]["prepared"] = ["charm-person"]
    enemy["dnd"]["creature_type"] = "humanoid"
    die(monkeypatch, 1)
    command(room, c, "cast", spell="charm-person", slot_level=1, targets=[enemy["id"]])
    assert "charmed" in enemy["conditions"]
    dnd.damage(room, enemy, 1, "slashing", damage_source=c)
    assert "charmed" not in enemy["conditions"]


def test_charm_person_rejects_non_humanoid_atomically():
    room, c, enemy = build("wizard", 5)
    c["dnd"]["prepared"] = ["charm-person"]
    enemy["dnd"]["creature_type"] = "undead"
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "cast", spell="charm-person", slot_level=1, targets=[enemy["id"]])
    assert room == before


def test_charm_person_hostile_save_advantage_and_damage_source(monkeypatch):
    room, caster, enemy = build("wizard", 5)
    caster["dnd"]["prepared"] = ["charm-person"]
    enemy["dnd"]["creature_type"] = "humanoid"
    die(monkeypatch, 1)
    result = command(room, caster, "cast", spell="charm-person", slot_level=1,
                     targets=[enemy["id"]])
    saves = [row["result"] for row in result["trace"] if row.get("step") == "control_initial_save"]
    assert saves[0]["advantage"]
    assert not caster["dnd"]["concentration"]
    dnd.damage(room, enemy, 1, "slashing")
    assert "charmed" in enemy["conditions"]
    other = room["combat"]["enemies"][1]
    dnd.damage(room, enemy, 1, "slashing", damage_source=other)
    assert "charmed" in enemy["conditions"]
    dnd.damage(room, enemy, 1, "slashing", damage_source=caster)
    assert "charmed" not in enemy["conditions"]


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_charm_person_upcast_expires_without_concentration(cls, level, subclass, monkeypatch):
    room, caster, enemy = build(cls, level, subclass)
    caster["dnd"].update(prepared=["charm-person"], spellcasting="int")
    other = room["combat"]["enemies"][1]
    for target in (enemy, other):
        target["dnd"]["creature_type"] = "humanoid"
    room["combat"]["positions"][other["id"]] = dict(x=4, y=1)
    die(monkeypatch, 1)
    result = command(room, caster, "cast", spell="charm-person", slot_level=2,
                     targets=[enemy["id"], other["id"]])
    assert result["definition_id"] == "spell.charm_person"
    assert all("charmed" in target["conditions"] for target in (enemy, other))
    assert not caster["dnd"]["concentration"]
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1
    rule_runtime.expire(room)
    assert all("charmed" not in target["conditions"] for target in (enemy, other))


def test_charm_person_snapshot_preserves_damage_source_policy(monkeypatch, tmp_path):
    import json
    from app.rule_state_validation import restore

    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))
    room, caster, enemy = build("wizard", 5)
    caster["dnd"]["prepared"] = ["charm-person"]
    enemy["dnd"]["creature_type"] = "humanoid"
    die(monkeypatch, 1)
    command(room, caster, "cast", spell="charm-person", slot_level=1, targets=[enemy["id"]])
    restored = json.loads(json.dumps(room))
    restore(restored)
    target = dnd.actor(restored, enemy["id"])
    source = dnd.actor(restored, caster["id"])
    dnd.damage(restored, target, 1, "slashing")
    assert "charmed" in target["conditions"]
    dnd.damage(restored, target, 1, "slashing", damage_source=source)
    assert "charmed" not in target["conditions"]


def test_charm_monster_accepts_any_creature_and_uses_shared_control(monkeypatch):
    room, caster, enemy = build("wizard", 7)
    caster["dnd"]["prepared"] = ["charm-monster"]
    enemy["dnd"]["creature_type"] = "undead"
    die(monkeypatch, 1)
    result = command(room, caster, "cast", spell="charm-monster", slot_level=4,
                     targets=[enemy["id"]])
    assert result["definition_id"] == "spell.charm_monster"
    assert "charmed" in enemy["conditions"]
    dnd.damage(room, enemy, 1, "slashing", damage_source=caster)
    assert "charmed" not in enemy["conditions"]


@pytest.mark.parametrize("cls,level,subclass,rank", [("wizard", 9, None, 5), ("fighter", 19, "eldritch-knight", 4)])
def test_charm_monster_upcast_targets_and_eldritch_knight_reuse(cls, level, subclass, rank, monkeypatch):
    room, caster, enemy = build(cls, level, subclass)
    caster["dnd"].update(prepared=["charm-monster"], spellcasting="int")
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=4, y=1)
    die(monkeypatch, 1)
    targets = [enemy, other] if rank == 5 else [enemy]
    result = command(room, caster, "cast", spell="charm-monster", slot_level=rank,
                     targets=[target["id"] for target in targets])
    assert result["definition_id"] == "spell.charm_monster"
    assert all("charmed" in target["conditions"] for target in targets)
    assert not caster["dnd"]["concentration"]


def test_charm_monster_initial_save_advantage_and_atomic_target_limit(monkeypatch):
    room, caster, enemy = build("wizard", 7)
    caster["dnd"]["prepared"] = ["charm-monster"]
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=4, y=1)
    die(monkeypatch, 1)
    result = command(room, caster, "cast", spell="charm-monster", slot_level=4,
                     targets=[enemy["id"]])
    save_rows = [row["result"] for row in result["trace"] if row.get("step") == "control_initial_save"]
    assert save_rows[0]["advantage"]
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, caster, "cast", spell="charm-monster", slot_level=4,
                targets=[enemy["id"], other["id"]])
    assert room == before
