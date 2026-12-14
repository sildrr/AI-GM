"""Independent Ice Knife impact/burst and 2024 Thunderclap emanation."""

import copy
import pytest
from app import dnd2024 as dnd, rules, tactical, battle_preview, battlefield as grid
from app.rule_library import library
from test_wizard_persistent_spells import setup
from test_battle_improvements import command, fallen


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(spell, cls="wizard", level=7, subclass=None):
    room, c, enemy = setup(spell, cls, level, subclass)
    c["dnd"]["spellcasting"] = "int"
    dnd.refresh(c)
    room["combat"]["positions"][c["id"]] = dict(x=1, y=1)
    room["combat"]["positions"][enemy["id"]] = dict(x=4, y=1)
    for other in room["combat"]["enemies"][1:]:
        room["combat"]["positions"][other["id"]] = dict(x=23, y=10)
    return room, c, enemy


def fixed(monkeypatch, attack=10, save=1):
    first = True
    def roll(n, sides):
        nonlocal first
        if sides != 20:
            return [sides] * n
        value = attack if first else save
        first = False
        return [value] * n
    monkeypatch.setattr(rules.dice, "roll_dice", roll)


def friend(room, x, y):
    ally = fallen(room, x=x, y=y)
    ally.update(hp=100, max_hp=100, conditions=[])
    return ally


@pytest.mark.parametrize("cls,subclass", [("wizard", None), ("fighter", "eldritch-knight")])
@pytest.mark.parametrize("level,dice", [(3, 1), (5, 2), (11, 3), (17, 4)])
def test_thunderclap_scaling_excludes_caster_but_not_allies(cls, subclass, level, dice, monkeypatch):
    room, c, enemy = prepare("thunderclap", cls, level, subclass)
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    ally = friend(room, x=1, y=2)
    fixed(monkeypatch, 1)
    hp = enemy["hp"]
    slots = copy.deepcopy(c["dnd"]["slots"])
    result = command(room, c, "cast", spell="thunderclap")
    assert hp - enemy["hp"] == dice * 6
    assert ally["hp"] == 100 - dice * 6
    assert c["hp"] == 100 and c["dnd"]["slots"] == slots
    assert room["combat"]["budgets"][c["id"]]["action"] == 0
    assert result["definition_id"] == "spell.thunderclap"


@pytest.mark.parametrize("subclass,damage", [(None, 0), ("evoker", 3)])
def test_thunderclap_save_success_and_potent_cantrip(subclass, damage, monkeypatch):
    room, c, enemy = prepare("thunderclap", level=3, subclass=subclass)
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    fixed(monkeypatch, 20, 20)
    before = enemy["hp"]
    command(room, c, "cast", spell="thunderclap")
    assert before - enemy["hp"] == damage


def test_thunderclap_empty_area_still_emits_sound_and_ends_hiding(monkeypatch):
    room, c, enemy = prepare("thunderclap")
    c["conditions"].append("invisible")
    c["dnd"]["effects"].append(dict(type="hiding", preserve_invisible=False))
    enemy["conditions"].append("deafened")
    ally = friend(room, x=5, y=1)
    fixed(monkeypatch)
    result = command(room, c, "cast", spell="thunderclap")
    sound = next(e for e in result["effects"] if e["type"] == "sound")
    assert sound["radius_ft"] == 100 and ally["id"] in sound["listener_ids"]
    assert enemy["id"] not in sound["listener_ids"]
    assert room["combat"]["enemies"][-1]["id"] not in sound["listener_ids"]
    assert not any(e.get("type") == "hiding" for e in c["dnd"]["effects"])
    assert "invisible" not in c["conditions"] and enemy["hp"] == 1000
    assert not any(e["type"] == "test" for e in result["trace"])


def test_somatic_only_thunderclap_can_cast_while_silenced_but_makes_no_sound(monkeypatch):
    room, c, enemy = prepare("thunderclap")
    c["dnd"]["effects"].append(dict(type="silence"))
    fixed(monkeypatch)
    result = command(room, c, "cast", spell="thunderclap")
    sound = next(e for e in result["effects"] if e["type"] == "sound")
    assert sound["suppressed"] and not sound["listener_ids"]


@pytest.mark.parametrize("state", ["unconscious", "dead", "silence"])
def test_sound_does_not_report_unaware_or_silenced_creatures_as_listeners(state, monkeypatch):
    room, c, enemy = prepare("thunderclap")
    if state == "dead":
        enemy["dnd"]["death"]["dead"] = True
    elif state == "silence":
        enemy["dnd"]["effects"].append(dict(type="silence"))
    else:
        enemy["conditions"].append(state)
    fixed(monkeypatch)
    result = command(room, c, "cast", spell="thunderclap")
    sound = next(e for e in result["effects"] if e["type"] == "sound")
    assert enemy["id"] not in sound["listener_ids"]


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
@pytest.mark.parametrize("attack,impact", [(1, 0), (10, 10), (20, 20)])
@pytest.mark.parametrize("rank", [1, 4])
def test_ice_knife_explodes_hit_or_miss_without_critical_burst(cls, level, subclass, attack, impact, rank, monkeypatch):
    room, c, enemy = prepare("ice-knife", cls, level, subclass)
    enemy["ac"] = 5
    ally = friend(room, x=5, y=1)
    fixed(monkeypatch, attack)
    result = command(room, c, "cast", spell="ice-knife", slot_level=rank, targets=[enemy["id"]])
    cold = (rank + 1) * 6
    assert enemy["hp"] == 1000 - impact - cold
    assert ally["hp"] == 100 - cold
    assert c["hp"] == 100
    assert c["dnd"]["slots"][str(rank)]["remaining"] == c["dnd"]["slots"][str(rank)]["max"] - 1
    rolls = [r for r in result["rolls"] if r["notation"].endswith("d6")]
    assert len(rolls) == 1 and rolls[0]["notation"] == f"{rank + 1}d6"
    cold_effects = [e for e in result["trace"] if e.get("step") == "explosion"]
    assert len(cold_effects) == 2
    assert all(e["result"]["incoming"] == cold for e in cold_effects)
    assert all(not e.get("attack_id") for e in result["effects"] if e.get("type") == "damage" and e["target"] == ally["id"])


def test_ice_knife_successful_save_negates_burst_only(monkeypatch):
    room, c, enemy = prepare("ice-knife")
    enemy["ac"] = 5
    fixed(monkeypatch, 10, 20)
    command(room, c, "cast", spell="ice-knife", slot_level=2, targets=[enemy["id"]])
    assert enemy["hp"] == 990


def test_ice_knife_burst_can_hit_its_caster(monkeypatch):
    room, c, enemy = prepare("ice-knife")
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    fixed(monkeypatch, 1)
    command(room, c, "cast", spell="ice-knife", slot_level=1, targets=[enemy["id"]])
    assert c["hp"] == 88 and enemy["hp"] == 988


def test_ice_knife_explosion_uses_airborne_target_height(monkeypatch):
    room, c, enemy = prepare("ice-knife")
    enemy["dnd"]["psi_air"] = dict(elevation_ft=15)
    ally = friend(room, x=5, y=1)
    fixed(monkeypatch, 1)
    command(room, c, "cast", spell="ice-knife", slot_level=1, targets=[enemy["id"]])
    assert enemy["hp"] == 988 and ally["hp"] == 100


def test_ice_knife_preview_highlights_secondary_geometry_without_changing_room():
    room, c, enemy = prepare("ice-knife")
    ally = friend(room, x=5, y=1)
    before = copy.deepcopy(room)
    result = battle_preview.preview(room, c["id"], tactical.turn_id(room), "cast", spell="ice-knife", slot_level=1,
                                    to=room["combat"]["positions"][enemy["id"]])
    assert set(result["secondary_targets"]) == {enemy["id"], ally["id"]}
    assert dict(x=5, y=1) in result["area_cells"]
    assert dict(x=6, y=1) not in result["area_cells"]
    assert room == before


def test_ice_knife_invalid_primary_target_rolls_back():
    room, c, enemy = prepare("ice-knife")
    room["combat"]["positions"][enemy["id"]] = dict(x=23, y=10)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="范围"):
        command(room, c, "cast", spell="ice-knife", slot_level=1, targets=[enemy["id"]])
    assert room == before


@pytest.mark.parametrize("spell,feature", [("ice-knife", "improved_war_magic"), ("thunderclap", "war_magic")])
def test_war_magic_reuses_same_definitions(spell, feature, monkeypatch):
    room, c, enemy = prepare(spell, "fighter", 18, "eldritch-knight")
    room["combat"]["positions"][enemy["id"]] = dict(x=4 if spell == "ice-knife" else 2, y=1)
    fixed(monkeypatch, 1)
    parameters = dict(spell=spell, slot=1 if spell == "ice-knife" else 0)
    result = command(room, c, "feature", feature=feature, targets=[enemy["id"]], parameters=parameters)
    assert not result.get("waiting_for_rule_decision")
    assert enemy["hp"] < 1000
    assert room["combat"]["budgets"][c["id"]]["attacks"] == (1 if spell == "ice-knife" else 2)


def test_area_iteration_contract_rejects_undeclared_origin_choice():
    from app.rule_library import Library
    snapshot = copy.deepcopy(library().snapshot())
    definition = next(d for d in snapshot["pack"]["definitions"] if d["id"] == "spell.ice_knife")
    definition["programs"][0]["steps"][-1]["target"]["parameter"] = "invented"
    with pytest.raises(ValueError, match="declared choices"):
        Library.from_snapshot(snapshot)


def test_actor_emanation_preview_needs_no_point_and_uses_actual_flight_height(monkeypatch):
    room, c, enemy = prepare("thunderclap")
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    c["dnd"]["psi_air"] = dict(elevation_ft=15)
    enemy["dnd"]["psi_air"] = dict(elevation_ft=15)
    ally = friend(room, x=1, y=2)
    result = battle_preview.preview(room, c["id"], tactical.turn_id(room), "cast", spell="thunderclap")
    assert result["targets"] == [enemy["id"]]
    fixed(monkeypatch, 1)
    command(room, c, "cast", spell="thunderclap")
    assert enemy["hp"] == 988 and ally["hp"] == 100


def test_ice_knife_burst_respects_cover_from_impact_point(monkeypatch):
    room, c, enemy = prepare("ice-knife")
    ally = friend(room, x=5, y=1)
    a, b = grid.center(dict(x=4, y=1)), grid.center(dict(x=5, y=1))
    mid = (a["x"] + b["x"]) / 2
    terrain = copy.deepcopy(room["combat"]["map"])
    terrain["obstacles"] = [dict(id="burst-wall", kind="wall", **{
        "from": dict(x=mid, y=max(0, a["y"] - 10)), "to": dict(x=mid, y=a["y"] + 10)})]
    room["combat"]["map"] = grid.validate(terrain)
    fixed(monkeypatch, 1)
    command(room, c, "cast", spell="ice-knife", slot_level=1, targets=[enemy["id"]])
    assert enemy["hp"] == 988 and ally["hp"] == 100


def test_ice_knife_burst_has_no_attack_source_or_maneuver_frame(monkeypatch):
    room, c, enemy = prepare("ice-knife")
    fixed(monkeypatch, 20)
    original = dnd.damage
    packets = []
    def capture(room, actor, amount, damage_type, **kwargs):
        packets.append((damage_type, kwargs))
        return original(room, actor, amount, damage_type, **kwargs)
    monkeypatch.setattr(dnd, "damage", capture)
    command(room, c, "cast", spell="ice-knife", slot_level=1, targets=[enemy["id"]])
    assert [p[0] for p in packets] == ["piercing", "cold"]
    assert packets[0][1]["attack_source"]["id"] == c["id"]
    assert packets[1][1]["attack_source"] is None and packets[1][1]["attack_frame"] is None


def test_thunderclap_sculpt_protection_still_applies(monkeypatch):
    room, c, enemy = prepare("thunderclap", level=10, subclass="evoker")
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    ally = friend(room, x=1, y=2)
    fixed(monkeypatch, 1)
    result = command(room, c, "cast", spell="thunderclap", sculpt_targets=[ally["id"]])
    assert result["definition_id"] == "spell.thunderclap" and ally["hp"] == 100
    assert enemy["hp"] < 1000


def test_ice_knife_burst_reaches_collateral_outside_original_casting_range(monkeypatch):
    room, c, enemy = prepare("ice-knife")
    room["combat"]["positions"][enemy["id"]] = dict(x=13, y=1)
    ally = friend(room, x=14, y=1)
    assert tactical.distance(room, c["id"], ally["id"]) > 60
    fixed(monkeypatch, 1)
    command(room, c, "cast", spell="ice-knife", slot_level=1, targets=[enemy["id"]])
    assert enemy["hp"] == 988 and ally["hp"] == 88


def test_ice_knife_burst_never_redeclares_or_recasts_spell(monkeypatch):
    from app import rule_runtime
    room, c, enemy = prepare("ice-knife")
    fixed(monkeypatch, 20)
    original = rule_runtime.dispatch_event
    declarations = []
    def capture(room, actor, event_name, event, **kwargs):
        if event_name == "spell_declared":
            declarations.append(event)
        return original(room, actor, event_name, event, **kwargs)
    monkeypatch.setattr(rule_runtime, "dispatch_event", capture)
    command(room, c, "cast", spell="ice-knife", slot_level=1, targets=[enemy["id"]])
    assert len(declarations) == 1
    assert room["combat"]["budgets"][c["id"]]["action"] == 0
    assert c["dnd"]["slots"]["1"]["remaining"] == c["dnd"]["slots"]["1"]["max"] - 1
