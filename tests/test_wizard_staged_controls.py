"""Recipient-owned saves, staged sleep and action/damage escape in 2024."""

import copy
import json

import pytest

from app import dnd2024 as dnd, rule_control as control, rule_runtime as runtime
from app import battle_preview, tactical, common_actions, rule_conditions
from app.rule_state_validation import restore
from app.rule_spell_bridge import specifications
from app.rule_effects import end
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(spell, cls="wizard", level=7, subclass=None):
    room, c, enemy = setup(spell, cls, level, subclass)
    c["dnd"]["spellcasting"] = "int"
    dnd.refresh(c)
    # Keep area effects away from the caster and unrelated creatures.
    room["combat"]["positions"][enemy["id"]] = dict(x=7, y=2)
    return room, c, enemy


def cast(room, caster, enemy, spell, rank=None, **kw):
    args = dict(
        spell=spell, slot_level=rank or (3 if spell == "hypnotic-pattern" else 1)
    )
    if spell in {"sleep", "hypnotic-pattern"}:
        args["target_point"] = room["combat"]["positions"][enemy["id"]]
    else:
        args["targets"] = [enemy["id"]]
    return command(room, caster, "cast", **(args | kw))


@pytest.mark.parametrize(
    "spell",
    ["sleep", "hideous-laughter", "tasha-s-hideous-laughter", "hypnotic-pattern"],
)
@pytest.mark.parametrize(
    "cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")]
)
def test_control_shared_cast_and_successful_initial_save(
    spell, cls, level, subclass, monkeypatch
):
    room, c, enemy = prepare(spell, cls, level, subclass)
    dice(monkeypatch, 20)
    before = c["dnd"]["slots"]["3" if spell == "hypnotic-pattern" else "1"]["remaining"]
    result = cast(room, c, enemy, spell)
    assert result["definition_id"] == "spell." + (
        "hideous_laughter"
        if spell == "tasha-s-hideous-laughter"
        else spell.replace("-", "_")
    )
    assert not control.states(enemy) and not enemy["conditions"]
    assert not c["dnd"]["concentration"]
    assert (
        c["dnd"]["slots"]["3" if spell == "hypnotic-pattern" else "1"]["remaining"]
        == before - 1
    )


def test_sleep_second_failed_save_changes_stage_and_never_repeats(monkeypatch):
    room, c, enemy = prepare("sleep")
    dice(monkeypatch, 1)
    cast(room, c, enemy, "sleep", targets=[enemy["id"]])
    assert enemy["conditions"] == ["incapacitated"]
    runtime.on_turn(room, "turn_end", enemy["id"])
    assert enemy["conditions"] == ["incapacitated"]
    turn(room, enemy, "turn_end")
    assert enemy["conditions"] == ["prone", "unconscious"]
    dice(monkeypatch, 20)
    turn(room, enemy, "turn_end")
    assert enemy["conditions"] == ["prone", "unconscious"]
    dnd.drop_concentration(room, c)
    assert enemy["conditions"] == ["prone"] and not control.states(enemy)


def test_sleep_second_success_ends_only_own_recipient(monkeypatch):
    room, c, enemy = prepare("sleep")
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=8, y=2)
    dice(monkeypatch, 1)
    cast(room, c, enemy, "sleep")
    assert control.states(other)
    dice(monkeypatch, 20)
    turn(room, enemy, "turn_end")
    assert not control.states(enemy) and not enemy["conditions"]
    assert control.states(other) and c["dnd"]["concentration"]


@pytest.mark.parametrize("mode", ["all", "one", "none"])
def test_sleep_can_choose_a_subset_or_no_creatures(mode, monkeypatch):
    room, c, enemy = prepare("sleep")
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=8, y=2)
    dice(monkeypatch, 1)
    kw = {} if mode == "all" else dict(targets=[enemy["id"]] if mode == "one" else [])
    cast(room, c, enemy, "sleep", **kw)
    assert bool(control.states(enemy)) == (mode != "none")
    assert bool(control.states(other)) == (mode == "all")
    assert bool(c["dnd"]["concentration"]) == (mode != "none")
    assert specifications(room, c)["sleep"]["area_selectable"]


def test_sleep_outside_area_selection_is_atomic(monkeypatch):
    room, c, enemy = prepare("sleep")
    dice(monkeypatch, 1)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="区域外"):
        cast(room, c, enemy, "sleep", targets=[c["id"]])
    assert room == before


@pytest.mark.parametrize("reason", ["elf", "no_sleep", "exhaustion"])
def test_sleep_automatic_immunity_never_rolls(reason, monkeypatch):
    room, c, enemy = prepare("sleep")
    if reason == "elf":
        enemy["dnd"]["species"] = "elf"
    elif reason == "no_sleep":
        enemy["dnd"]["needs_sleep"] = False
    else:
        enemy["dnd"]["condition_immunities"] = ["exhaustion"]
    monkeypatch.setattr(
        dnd, "d20", lambda *a, **k: pytest.fail("automatic success must not roll")
    )
    cast(room, c, enemy, "sleep", targets=[enemy["id"]])
    assert not control.states(enemy)


def test_sleep_charm_immunity_does_not_protect_and_hp_is_not_a_pool(monkeypatch):
    room, c, enemy = prepare("sleep")
    enemy["dnd"]["condition_immunities"] = ["charmed"]
    dice(monkeypatch, 1)
    cast(room, c, enemy, "sleep", targets=[enemy["id"]])
    assert enemy["hp"] == 1000 and "incapacitated" in enemy["conditions"]


@pytest.mark.parametrize("spell", ["sleep", "hypnotic-pattern"])
@pytest.mark.parametrize("kind", ["zero", "temp", "hp"])
def test_damage_ends_only_on_actual_positive_damage(spell, kind, monkeypatch):
    room, c, enemy = prepare(spell)
    dice(monkeypatch, 1)
    cast(room, c, enemy, spell)
    if kind == "temp":
        enemy["dnd"]["temp_hp"] = 10
    hp = enemy["hp"]
    dnd.damage(room, enemy, 0 if kind == "zero" else 1)
    assert bool(control.states(enemy)) == (kind == "zero")
    assert enemy["hp"] == hp - (kind == "hp")
    if kind != "zero":
        assert not enemy["conditions"]


def test_sleep_zero_hp_unconscious_remains_after_spell_ends(monkeypatch):
    room, c, enemy = prepare("sleep")
    enemy["dnd"]["npc"] = False
    enemy["hp"] = 1
    dice(monkeypatch, 1)
    cast(room, c, enemy, "sleep")
    turn(room, enemy, "turn_end")
    dnd.damage(room, enemy, 1)
    assert not control.states(enemy)
    assert {"unconscious", "prone"} <= set(enemy["conditions"])
    dnd.heal(room, enemy, 1)
    assert "unconscious" not in enemy["conditions"]


def test_healing_does_not_wake_magic_sleep(monkeypatch):
    room, c, enemy = prepare("sleep")
    dice(monkeypatch, 1)
    cast(room, c, enemy, "sleep")
    turn(room, enemy, "turn_end")
    enemy["hp"] -= 10
    dnd.heal(room, enemy, 1)
    assert "unconscious" in enemy["conditions"] and control.states(enemy)


@pytest.mark.parametrize("spell", ["sleep", "hypnotic-pattern"])
def test_rouse_action_discovers_target_costs_action_and_cannot_target_self(
    spell, monkeypatch
):
    room, c, enemy = prepare(spell)
    dice(monkeypatch, 1)
    cast(room, c, enemy, spell)
    room["combat"]["positions"][c["id"]] = dict(x=6, y=2)
    turn(room, c)
    option = next(o for o in common_actions.options(room, c) if o["id"] == "rouse")
    assert option["available"] and {a["id"] for a in option["targets"]} == {enemy["id"]}
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "action", action="rouse", targets=[c["id"]])
    assert room == before
    command(room, c, "action", action="rouse", targets=[enemy["id"]])
    assert not enemy["conditions"] and not control.states(enemy)
    assert room["combat"]["budgets"][c["id"]]["action"] == 0
    assert not c["dnd"]["concentration"]


@pytest.mark.parametrize("fault", ["far", "wall", "no_action", "no_effect"])
def test_rouse_invalid_requests_are_atomic(fault, monkeypatch):
    room, c, enemy = prepare("sleep")
    dice(monkeypatch, 1)
    cast(room, c, enemy, "sleep")
    room["combat"]["positions"][c["id"]] = dict(x=6, y=2)
    turn(room, c)
    if fault == "far":
        room["combat"]["positions"][c["id"]] = dict(x=1, y=1)
    elif fault == "no_action":
        room["combat"]["budgets"][c["id"]]["action"] = 0
    elif fault == "no_effect":
        dnd.drop_concentration(room, c)
    else:
        from app import battlefield as grid

        terrain = room["combat"]["map"]
        x = (
            sum(
                grid.center(room["combat"]["positions"][a["id"]])["x"]
                for a in (c, enemy)
            )
            / 2
        )
        terrain["obstacles"].append(
            dict(
                id="wall",
                kind="wall",
                **{"from": dict(x=x, y=0), "to": dict(x=x, y=45)}
            )
        )
        room["combat"]["map"] = grid.validate(terrain)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "action", action="rouse", targets=[enemy["id"]])
    assert room == before


def test_laughter_damage_rolls_once_with_advantage_and_can_end_independently(
    monkeypatch,
):
    room, c, enemy = prepare("tasha-s-hideous-laughter")
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=6, y=2)
    dice(monkeypatch, 1)
    cast(
        room,
        c,
        enemy,
        "tasha-s-hideous-laughter",
        3,
        targets=[enemy["id"], other["id"]],
    )
    observed, original = [], dnd.d20

    def save(*a, **kw):
        observed.append(kw)
        return original(*a, **kw)

    monkeypatch.setattr(dnd, "d20", save)
    dnd.damage(room, enemy, 1)
    assert (
        len(observed) == 1
        and observed[0]["advantage"]
        and observed[0]["spell_source"] == c["id"]
    )
    assert {"prone", "incapacitated"} <= set(enemy["conditions"])
    dice(monkeypatch, 20)
    dnd.damage(room, enemy, 1)
    assert (
        not enemy["conditions"] and control.states(other) and c["dnd"]["concentration"]
    )
    turn(room, other, "turn_end")
    assert not other["conditions"] and not c["dnd"]["concentration"]


def test_laughter_slot_limits_and_alias_specs(monkeypatch):
    room, c, enemy = prepare("tasha-s-hideous-laughter")
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=6, y=2)
    specs = specifications(room, c)
    assert specs["hideous-laughter"] == specs["tasha-s-hideous-laughter"]
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        cast(room, c, enemy, "hideous-laughter", targets=[enemy["id"], other["id"]])
    assert room == before
    dice(monkeypatch, 1)
    cast(room, c, enemy, "hideous-laughter")
    assert control.states(enemy)


def test_laughter_cannot_stand_with_incapacitated_immunity(monkeypatch):
    room, c, enemy = prepare("hideous-laughter")
    enemy["dnd"]["condition_immunities"] = ["incapacitated"]
    dice(monkeypatch, 1)
    cast(room, c, enemy, "hideous-laughter")
    assert enemy["conditions"] == ["prone"]
    turn(room, enemy)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, enemy, "action", action="stand")
    assert room == before


@pytest.mark.parametrize("condition", ["blinded", "unconscious"])
def test_pattern_targets_must_see_the_pattern(condition, monkeypatch):
    room, c, enemy = prepare("hypnotic-pattern")
    enemy["conditions"].append(condition)
    dice(monkeypatch, 1)
    preview = battle_preview.preview(
        room,
        c["id"],
        tactical.turn_id(room),
        "cast",
        spell="hypnotic-pattern",
        slot_level=3,
        to=room["combat"]["positions"][enemy["id"]],
    )
    assert enemy["id"] not in preview["targets"]
    cast(room, c, enemy, "hypnotic-pattern")
    assert not control.states(enemy)


@pytest.mark.parametrize("immune", ["charmed", "incapacitated"])
def test_pattern_charm_gates_everything_but_incapacitated_immunity_does_not(
    immune, monkeypatch
):
    room, c, enemy = prepare("hypnotic-pattern")
    enemy["dnd"]["condition_immunities"] = [immune]
    dice(monkeypatch, 1)
    cast(room, c, enemy, "hypnotic-pattern")
    assert bool(control.states(enemy)) == (immune != "charmed")
    if immune == "incapacitated":
        assert (
            enemy["conditions"] == ["charmed"] and enemy["dnd"]["effective_speed"] == 0
        )
        dnd.add_condition(room, enemy, "charmed", True)
        assert not control.states(enemy) and enemy["dnd"]["effective_speed"] > 0


def test_pattern_has_no_repeated_save_or_verbal_component(monkeypatch):
    room, c, enemy = prepare("hypnotic-pattern")
    c["dnd"]["effects"].append(dict(type="silence"))
    dice(monkeypatch, 1)
    cast(room, c, enemy, "hypnotic-pattern")
    dice(monkeypatch, 20)
    turn(room, enemy, "turn_end")
    assert control.states(enemy) and enemy["dnd"]["effective_speed"] == 0


def test_pattern_caster_caught_in_area_drops_concentration_and_all_grants(monkeypatch):
    room, c, enemy = prepare("hypnotic-pattern")
    dice(monkeypatch, 1)
    cast(
        room,
        c,
        enemy,
        "hypnotic-pattern",
        target_point=room["combat"]["positions"][c["id"]],
    )
    assert not c["dnd"]["concentration"] and not control.states(c)
    assert not c["conditions"]


@pytest.mark.parametrize("spell", ["sleep", "hideous-laughter", "hypnotic-pattern"])
def test_json_restore_and_duration_preserve_native_conditions(spell, monkeypatch):
    room, c, enemy = prepare(spell)
    enemy["conditions"].append("incapacitated")
    dice(monkeypatch, 1)
    cast(room, c, enemy, spell)
    restored = json.loads(json.dumps(room))
    restore(restored)
    target = dnd.actor(restored, enemy["id"])
    restored["elapsed_hours"] = restored.get("elapsed_hours", 0) + 1 / 60
    runtime.expire(restored)
    assert not control.states(target) and target["conditions"] == ["incapacitated"]


@pytest.mark.parametrize("fault", ["stage", "dc", "preserve", "time", "index"])
def test_restore_rejects_tampered_control_state(fault, monkeypatch):
    room, c, enemy = prepare("sleep")
    dice(monkeypatch, 1)
    cast(room, c, enemy, "sleep")
    state = control.states(enemy)[0]
    key, value = {
        "stage": ("control_stage", 9),
        "dc": ("control_dc", True),
        "preserve": ("control_preserved", {}),
        "time": ("control_transition_hours", float("inf")),
        "index": ("control_index", 999999),
    }[fault]
    state[key] = value
    with pytest.raises(ValueError):
        restore(room)


def test_sleep_outside_combat_transition_and_end_turn_dedup(monkeypatch):
    room, c, enemy = prepare("sleep")
    dice(monkeypatch, 1)
    cast(room, c, enemy, "sleep")
    room["combat"]["active"] = False
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1 / 600
    runtime.expire(room)
    assert enemy["conditions"] == ["prone", "unconscious"]
    dice(monkeypatch, 20)
    runtime.expire(room)
    assert enemy["conditions"] == ["prone", "unconscious"]


def test_control_suppression_disables_conditions_and_restores_them(monkeypatch):
    room, c, enemy = prepare("hypnotic-pattern")
    dice(monkeypatch, 1)
    cast(room, c, enemy, "hypnotic-pattern")
    state = control.states(enemy)[0]
    state["suppressed"] = True
    runtime.expire(room)
    assert not enemy["conditions"] and enemy["dnd"]["effective_speed"] > 0
    runtime.expire(room)
    assert control.states(enemy)
    state.pop("suppressed")
    runtime.expire(room)
    assert {"charmed", "incapacitated"} == set(enemy["conditions"])
    assert enemy["dnd"]["effective_speed"] == 0


@pytest.mark.parametrize("spell", ["sleep", "tasha-s-hideous-laughter"])
def test_improved_war_magic_reuses_control_and_canonical_alias(spell, monkeypatch):
    from app.eldritch_knight import available_spells

    room, c, enemy = prepare(spell, "fighter", 18, "eldritch-knight")
    assert spell in available_spells(room, c)
    dice(monkeypatch, 1)
    params = dict(spell=spell, slot=1)
    if spell == "sleep":
        params.update(room["combat"]["positions"][enemy["id"]])
    command(
        room,
        c,
        "feature",
        feature="improved_war_magic",
        targets=[enemy["id"]],
        parameters=params,
    )
    assert control.states(enemy) and "incapacitated" in enemy["conditions"]
    assert room["combat"]["budgets"][c["id"]]["attacks"] == 1


def test_different_controls_do_not_preserve_each_others_incapacity(monkeypatch):
    room, c, enemy = prepare("hideous-laughter")
    other = copy.deepcopy(c)
    other["id"] = "other-caster"
    other["dnd"]["effects"] = []
    other["dnd"]["prepared"] = ["hypnotic-pattern"]
    room["characters"].append(other)
    room["combat"]["positions"][other["id"]] = dict(x=2, y=2)
    room["combat"]["order"].append(other["id"])
    room["combat"]["budgets"][other["id"]] = dnd.budget(other)
    dice(monkeypatch, 1)
    cast(room, c, enemy, "hideous-laughter")
    turn(room, other)
    cast(room, other, enemy, "hypnotic-pattern")
    dnd.drop_concentration(room, c)
    assert set(enemy["conditions"]) == {"charmed", "incapacitated"}
    dnd.drop_concentration(room, other)
    assert not enemy["conditions"]


def test_sleep_stronger_stage_wins_then_newer_equal_stage_and_old_resumes(monkeypatch):
    room, c, enemy = prepare("sleep")
    other = copy.deepcopy(c)
    other["id"] = "other-caster"
    other["dnd"]["effects"] = []
    room["characters"].append(other)
    room["combat"]["positions"][other["id"]] = dict(x=2, y=2)
    room["combat"]["order"].append(other["id"])
    room["combat"]["budgets"][other["id"]] = dnd.budget(other)
    dice(monkeypatch, 1)
    cast(room, c, enemy, "sleep")
    turn(room, enemy, "turn_end")
    assert enemy["conditions"] == ["prone", "unconscious"]
    turn(room, other)
    cast(room, other, enemy, "sleep")
    assert (
        enemy["conditions"] == ["prone", "unconscious"]
        and len(control.states(enemy)) == 2
    )
    older = min(control.states(enemy), key=lambda e: e["control_index"])
    newer = max(control.states(enemy), key=lambda e: e["control_index"])
    assert control.active(enemy, older) and not control.active(enemy, newer)
    turn(room, enemy, "turn_end")
    assert newer["control_stage"] == 1 and control.active(enemy, newer)
    end(room, newer["id"])
    assert enemy["conditions"] == ["prone", "unconscious"]
    dnd.drop_concentration(room, c)
    assert enemy["conditions"] == ["prone"]


def test_control_snapshot_keeps_old_stages_after_live_template_changes(monkeypatch):
    from app.rule_library import library, Library

    room, c, enemy = prepare("sleep")
    dice(monkeypatch, 1)
    cast(room, c, enemy, "sleep")
    lib = library()
    changed = copy.deepcopy(lib.snapshot())
    mechanic = next(
        m for m in changed["pack"]["mechanics"] if m["id"] == "spell.sleep.control"
    )
    mechanic["control"]["stages"][1]["granted_conditions"] = ["blinded"]
    replacement = Library.from_snapshot(changed)
    monkeypatch.setattr(runtime, "library", lambda: replacement)
    turn(room, enemy, "turn_end")
    assert enemy["conditions"] == ["prone", "unconscious"]


@pytest.mark.parametrize("bad", [0, "no", None])
def test_enemy_sleep_trait_is_boolean_and_condition_immunities_registered(bad):
    room, c, _ = prepare("sleep")
    room["combat"]["active"] = False
    with pytest.raises(ValueError, match="布尔"):
        dnd.start_combat(room, [dict(name="不眠守卫", hp=10, needs_sleep=bad)])
    dnd.start_combat(
        room,
        [
            dict(
                name="不眠守卫",
                hp=10,
                needs_sleep=False,
                condition_immunities=["exhaustion"],
            )
        ],
    )
    enemy = room["combat"]["enemies"][0]
    assert enemy["dnd"]["needs_sleep"] is False
    assert enemy["dnd"]["condition_immunities"] == ["exhaustion"]


@pytest.mark.parametrize("sense", [None, "blindsight", "truesight"])
def test_pattern_visual_stimulus_is_blocked_by_fog_even_with_special_senses(
    sense, monkeypatch
):
    from test_wizard_blur import fog

    room, c, enemy = prepare("hypnotic-pattern")
    fog(room, room["combat"]["positions"][enemy["id"]])
    if sense:
        enemy["dnd"]["senses"] = {sense: 60}
    dice(monkeypatch, 1)
    point = room["combat"]["positions"][enemy["id"]]
    preview = battle_preview.preview(
        room,
        c["id"],
        tactical.turn_id(room),
        "cast",
        spell="hypnotic-pattern",
        slot_level=3,
        to=point,
    )
    assert enemy["id"] not in preview["targets"]
    cast(room, c, enemy, "hypnotic-pattern")
    assert not control.states(enemy)


def test_sleep_unconscious_drops_registered_held_weapon_and_wake_keeps_prone(
    monkeypatch,
):
    from app import inventory

    room, c, _ = prepare("sleep")
    target = copy.deepcopy(c)
    target["id"] = "sleeping-ally"
    # Create independent real equipment instances for this target.
    for key in ("inventory_version", "inventory_revision", "equipment_slots"):
        target["dnd"].pop(key, None)
    target["dnd"]["inventory"] = []
    room["characters"].append(target)
    room["combat"]["positions"][target["id"]] = dict(x=7, y=2)
    room["combat"]["order"].append(target["id"])
    room["combat"]["budgets"][target["id"]] = dnd.budget(target)
    inventory.ensure_character(room, target)
    assert "main_hand" in target["dnd"]["equipment_slots"]
    held = target["dnd"]["equipment_slots"]["main_hand"]
    before_revision = target["dnd"]["inventory_revision"]
    dice(monkeypatch, 1)
    cast(room, c, target, "sleep", targets=[target["id"]])
    assert "main_hand" in target["dnd"]["equipment_slots"]
    turn(room, target, "turn_end")
    assert "main_hand" not in target["dnd"]["equipment_slots"]
    assert all(i["id"] != held for i in inventory.items(target))
    dropped = room["rule_runtime"]["ground_items"]
    assert [i["id"] for g in dropped for i in g["items"]] == [held]
    assert target["dnd"]["inventory_revision"] == before_revision + 1
    runtime.expire(room)
    assert len(room["rule_runtime"]["ground_items"]) == 1
    dnd.drop_concentration(room, c)
    assert (
        target["conditions"] == ["prone"]
        and "main_hand" not in target["dnd"]["equipment_slots"]
    )


def test_unconscious_retains_donned_shield_and_armor(monkeypatch):
    from app import inventory

    room, c, _ = prepare("sleep")
    c["dnd"]["shield"] = True
    c["dnd"]["inventory"] = []
    c["dnd"].pop("inventory_version", None)
    inventory.ensure_character(room, c)
    slots = copy.deepcopy(c["dnd"]["equipment_slots"])
    assert "off_hand" in slots
    dnd.add_condition(room, c, "unconscious")
    assert c["dnd"]["equipment_slots"]["off_hand"] == slots["off_hand"]
    if "body" in slots:
        assert c["dnd"]["equipment_slots"]["body"] == slots["body"]
    assert c["dnd"]["shield"]


def test_explicit_charm_removal_clears_preserved_native_charm_and_dependent_trance(
    monkeypatch,
):
    room, c, enemy = prepare("hypnotic-pattern")
    enemy["conditions"].append("charmed")
    dice(monkeypatch, 1)
    cast(room, c, enemy, "hypnotic-pattern")
    dnd.add_condition(room, enemy, "charmed", True)
    assert not enemy["conditions"] and not control.states(enemy)
    assert not c["dnd"]["concentration"]
