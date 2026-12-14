"""Attack commands and raw template intents share legality and one attack budget."""

import copy
import pytest
from app import dnd2024 as dnd, tactical, rule_runtime as runtime
from app.rule_library import library
from test_class_abilities import build, fixed
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def private_versions(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path / "runtime"))


def use_template(room, c, target, **params):
    return command(
        room, c, "action", action="attack", target_id=target["id"], parameters=params
    )


@pytest.mark.parametrize("level,count", [(1, 1), (5, 2), (11, 3), (20, 4)])
def test_extra_attacks_consume_one_action_across_separate_intents(
    monkeypatch, level, count
):
    room, c, target = build("fighter", level)
    fixed(monkeypatch, 10)
    for index in range(count):
        if index % 2:
            result = use_template(room, c, target, weapon="longsword")
        else:
            result = command(
                room, c, "attack", target_id=target["id"], weapon="longsword"
            )
        assert (
            result["definition_id"] == "action.attack"
            and result["engine"] == "rule-contract/0.2"
        )
        assert result["remaining_attacks"] == count - index - 1
        assert room["combat"]["budgets"][c["id"]]["action"] == 0
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        use_template(room, c, target, weapon="longsword")
    assert room == before


def test_move_between_extra_attacks_does_not_start_another_attack_action(monkeypatch):
    room, c, target = build("fighter", 5)
    fixed(monkeypatch, 10)
    command(room, c, "attack", target_id=target["id"], weapon="longsword")
    command(room, c, "move", to=dict(x=2, y=2))
    result = use_template(room, c, target, weapon="longsword")
    assert (
        result["remaining_attacks"] == 0
        and room["combat"]["budgets"][c["id"]]["action"] == 0
    )


def test_action_surge_has_its_own_extra_attack_sequence(monkeypatch):
    room, c, target = build("fighter", 5)
    fixed(monkeypatch, 10)
    for _ in range(2):
        use_template(room, c, target, weapon="longsword")
    command(room, c, "feature", feature="action_surge")
    for _ in range(2):
        use_template(room, c, target, weapon="longsword")
    b = room["combat"]["budgets"][c["id"]]
    assert b["action"] == 0 and b["nonmagic_actions"] == 0 and b["attacks"] == 0


def test_raw_rule_intent_rejects_forged_range_and_roll_advantages(monkeypatch):
    room, c, target = build("fighter", 5)
    fixed(monkeypatch, 10)
    room["combat"]["positions"][target["id"]] = dict(x=10, y=6)
    intent = runtime.legacy_intent(
        room,
        c,
        "action.attack",
        dict(
            target_id=target["id"],
            parameters={
                "weapon": "longsword",
                "distance": 0,
                "advantage": "on",
                "cover": 0,
            },
        ),
    )
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "rule", intent=intent)
    assert room == before
    room["combat"]["positions"][target["id"]] = dict(x=2, y=1)
    intent = runtime.legacy_intent(
        room,
        c,
        "action.attack",
        dict(
            target_id=target["id"],
            parameters={"weapon": "longsword", "advantage": "on"},
        ),
    )
    result = command(room, c, "rule", intent=intent)
    assert not result["attack"]["advantage"]


def test_raw_attack_intent_is_idempotent(monkeypatch):
    room, c, target = build("fighter", 5)
    fixed(monkeypatch, 10)
    intent = runtime.legacy_intent(
        room,
        c,
        "action.attack",
        dict(target_id=target["id"], parameters={"weapon": "longsword"}),
    )
    first = runtime.execute(room, intent)
    hp = target["hp"]
    budget = copy.deepcopy(room["combat"]["budgets"][c["id"]])
    second = runtime.execute(room, intent)
    assert (
        second == first
        and target["hp"] == hp
        and room["combat"]["budgets"][c["id"]] == budget
    )


def test_weapon_and_spell_attack_are_different_action_definitions():
    lib = library()
    definition = lib.definitions["action.attack"]
    assert lib.bindings[definition.id]["key"] == "attack"
    assert definition.programs[0].costs == []
    assert definition.programs[0].steps[0].type == "weapon_attack"
    assert lib.definitions["spell.cure_wounds"].kind == "spell"


def test_reaction_attack_does_not_use_or_grant_attack_action_attacks(monkeypatch):
    room, c, target = build("fighter", 11)
    fixed(monkeypatch, 10)
    b = room["combat"]["budgets"][c["id"]]
    b["attacks"] = 2
    before = copy.deepcopy(b)
    dnd.attack(room, c, target, "longsword", 5, reaction=True)
    assert b == before | dict(reaction=0)


def test_unarmed_legacy_and_template_use_monk_die_and_same_budget(monkeypatch):
    room, c, target = build("monk", 5)
    c["dnd"]["armor"] = "none"
    c["dnd"]["shield"] = False
    dnd.refresh(c)
    fixed(monkeypatch, 10)
    before = target["hp"]
    result = command(room, c, "unarmed", target_id=target["id"], choice="damage")
    assert result["definition_id"] == "action.attack" and result["damage"][
        "applied"
    ] == 8 + max(
        dnd.modifier(c["dnd"]["abilities"]["str"]),
        dnd.modifier(c["dnd"]["abilities"]["dex"]),
    )
    result = use_template(room, c, target, attack_kind="unarmed")
    assert result["remaining_attacks"] == 0


def test_grapple_and_shove_enter_attack_template(monkeypatch):
    room, c, target = build("fighter", 5)
    fixed(monkeypatch, 1)
    result = command(room, c, "unarmed", target_id=target["id"], choice="grapple")
    assert (
        result["definition_id"] == "action.attack"
        and "grappled" in target["conditions"]
    )
    assert result["ruling_required"]
    result = use_template(room, c, target, attack_kind="shove")
    assert result["remaining_attacks"] == 0 and "prone" in target["conditions"]


def test_npc_attacks_use_universal_action_without_class_feature_grant(monkeypatch):
    room, c, target = build("fighter", 5)
    fixed(monkeypatch, 10)
    room["combat"]["index"] = room["combat"]["order"].index(target["id"])
    result = command(room, target, "attack", target_id=c["id"], weapon="npc")
    assert result["definition_id"] == "action.attack"


def test_attack_option_stays_enabled_for_remaining_attacks(monkeypatch):
    from app.common_actions import options

    room, c, target = build("fighter", 5)
    fixed(monkeypatch, 10)
    use_template(room, c, target, weapon="longsword")
    assert next(o for o in options(room, c) if o["id"] == "attack")["available"]
    use_template(room, c, target, weapon="longsword")
    assert not next(o for o in options(room, c) if o["id"] == "attack")["available"]


def test_reach_weapon_geometry_and_resolution_agree(monkeypatch):
    room, c, target = build("fighter", 5)
    fixed(monkeypatch, 10)
    c["dnd"]["weapons"].append("glaive")
    c["dnd"]["shield"] = False
    room["combat"]["positions"][target["id"]] = dict(x=3, y=1)
    result = use_template(room, c, target, weapon="glaive")
    assert result["definition_id"] == "action.attack"


def test_no_reaction_override_is_accepted_from_template_parameters():
    room, c, target = build("fighter", 5)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        use_template(room, c, target, weapon="longsword", reaction=True)
    assert room == before


@pytest.mark.parametrize("op", ["attack", "action"])
def test_ai_cannot_bypass_hostile_target_policy_via_action_alias(op):
    from app.rule_attacks import validate_ai_command
    from test_battle_improvements import fallen

    room, c, target = build("fighter", 5)
    friend = fallen(room)
    friend["hp"] = 10
    friend["conditions"] = []
    cmd = dict(op=op, action="attack", target_id=friend["id"])
    with pytest.raises(ValueError, match="同阵营"):
        validate_ai_command(room, c["id"], cmd)
    cmd["target_id"] = target["id"]
    validate_ai_command(room, c["id"], cmd)
