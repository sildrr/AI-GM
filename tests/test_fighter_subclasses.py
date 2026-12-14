"""Joint behavioral coverage for the four fighter subclass feature adapters."""

import copy
import pytest
from app import (
    dnd2024 as dnd,
    rules,
    rule_decisions as decisions,
    rule_runtime as rt,
    tactical,
    inventory,
)
from app.main import character
from app.rule_library import library
from test_class_abilities import build
from test_battle_improvements import command, fallen
from app.battle_master_catalog import MANEUVERS


@pytest.fixture(autouse=True)
def versions(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path / "runtime"))


def setup(sub, level=18, maneuvers=()):
    room, c, e = build(level=level, subclass=sub)
    room["host"] = "host"
    if sub == "battle-master":
        c["dnd"]["battle_master"] = dict(maneuvers=list(maneuvers))
    return room, c, e


def dice(monkeypatch, natural=15, other=4):
    monkeypatch.setattr(
        rules.dice,
        "roll_dice",
        lambda n, s: [natural if s == 20 else min(other, s)] * n,
    )


def settle(room, choices=(), point=None):
    result = None
    for _ in range(60):
        pending = decisions.pending(room)
        if not pending:
            return result
        w = pending["window"]
        offered = w["choices"]
        choice = next((c for c in choices if c in offered), None)
        if choice is None:
            choice = (
                "str"
                if "str" in offered
                else (
                    "superiority"
                    if "superiority" in offered
                    else "later" if "later" in offered else w["decline"]
                )
            )
        assert choice in offered, (w["name"], offered, choice)
        selections = []
        if choice != w["decline"]:
            for p in w["parameters"]:
                if p["kind"] == "point" and point is not None:
                    selections.append(
                        dict(id=p["id"], value=dict(kind="point", position=point))
                    )
                elif p.get("required", True) and p["kind"] == "option":
                    selections.append(
                        dict(
                            id=p["id"], value=dict(kind="option", value=p["options"][0])
                        )
                    )
        result = decisions.answer(
            room,
            w["controller_id"],
            dict(
                window_id=w["id"],
                choice=choice,
                selections=selections,
                expected_revision=room["revision"],
                control_version=w["control_version"],
            ),
        )
    raise AssertionError("decision loop did not terminate")


def strike(room, c, e, **kw):
    return command(room, c, "attack", target_id=e["id"], weapon="longsword", **kw)


def test_all_four_subclass_packs_load_and_sources_are_complete():
    lib = library()
    assert len(lib.definitions) == len(list((lib.root / "rules").rglob("*.rule.json")))
    assert all(v["execution_ready"] for v in lib.status.values())
    assert (
        len(
            [
                d
                for d in lib.definitions
                if d.startswith("feature.maneuver_") and d != "feature.maneuver_options"
            ]
        )
        == 20
    )


@pytest.mark.parametrize("level,threshold", [(3, 19), (15, 18)])
def test_champion_critical_hit_and_declined_immediate_move(
    monkeypatch, level, threshold
):
    room, c, e = setup("champion", level)
    dice(monkeypatch, threshold)
    e["ac"] = 99
    start = copy.deepcopy(room["combat"]["positions"][c["id"]])
    result = strike(room, c, e)
    assert result["waiting_for_rule_decision"]
    result = settle(room)
    assert result["critical"] and result["hit"]
    assert room["combat"]["positions"][c["id"]] == start


def test_champion_critical_move_uses_no_movement_budget(monkeypatch):
    room, c, e = setup("champion", 3)
    dice(monkeypatch, 20)
    movement = room["combat"]["budgets"][c["id"]]["movement"]
    strike(room, c, e)
    w = decisions.pending(room)["window"]
    point = w["parameters"][0]["points"][0]["position"]
    settle(room, ["accept"], point)
    assert room["combat"]["budgets"][c["id"]]["movement"] == movement


def test_champion_start_turn_inspiration_and_rally_are_not_duplicated():
    from app.class_abilities import start_turn

    room, c, e = setup("champion")
    c["hp"] = 20
    c["dnd"]["heroic_inspiration"] = False
    start_turn(room, c)
    hp = c["hp"]
    start_turn(room, c)
    assert hp > 20 and c["hp"] == hp and c["dnd"]["heroic_inspiration"]
    c["hp"] = 0
    c["dnd"].pop("ability_prepared_turn", None)
    start_turn(room, c)
    assert c["hp"] == 0


@pytest.mark.parametrize(
    "level,count,sides",
    [(3, 4, 6), (5, 6, 8), (9, 8, 8), (11, 8, 10), (13, 10, 10), (17, 12, 12)],
)
def test_psi_pool_growth_and_short_long_rest(level, count, sides):
    from app.psionic_powers import specs

    room, c, e = setup("psi-warrior", level)
    rt.sync_resources(room, c)
    assert c["dnd"]["resources"]["psi_energy"] == count
    assert (
        next(
            int(ex.ev(s.dice_sides))
            for s, ex in specs(room, c)
            if s.dice_sides is not None
        )
        == sides
    )
    c["dnd"]["resources"]["psi_energy"] = 0
    room["combat"]["active"] = False
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="short"))
    assert c["dnd"]["resources"]["psi_energy"] == 1
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="long"))
    assert c["dnd"]["resources"]["psi_energy"] == count


def test_psi_strike_only_on_own_turn_and_one_use(monkeypatch):
    room, c, e = setup("psi-warrior", 7)
    dice(monkeypatch)
    result = strike(room, c, e)
    assert result["waiting_for_rule_decision"]
    settle(room, ["accept", "decline"])
    left = c["dnd"]["resources"]["psi_energy"]
    strike(room, c, e)
    settle(room)
    assert c["dnd"]["resources"]["psi_energy"] == left


def test_psi_protection_reduces_non_attack_damage(monkeypatch):
    room, c, e = setup("psi-warrior", 3)
    dice(monkeypatch)
    before = c["hp"]
    result = command(room, c, "damage", amount=10, damage_type="fire")
    assert result["waiting_for_rule_decision"]
    settle(room, ["accept"])
    assert before - c["hp"] < 10 and room["combat"]["budgets"][c["id"]]["reaction"] == 0


def test_psi_leap_resets_short_rest_and_falls_at_end(monkeypatch):
    room, c, e = setup("psi-warrior", 7)
    dice(monkeypatch)
    command(room, c, "feature", feature="psi_powered_leap")
    p = room["combat"]["positions"][c["id"]]
    command(
        room,
        c,
        "feature",
        feature="psi_fly_move",
        parameters=dict(x=p["x"], y=p["y"], height=10),
    )
    assert c["dnd"]["psi_air"]["elevation_ft"] >= 10
    command(room, c, "end_turn")
    settle(room)
    assert not c["dnd"].get("psi_air") and "prone" in c["conditions"]
    room["combat"]["active"] = False
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="short"))
    assert c["dnd"]["resources"]["psi_leap"] == 1


def test_guarded_mind_resists_and_cleanses_at_turn_start(monkeypatch):
    room, c, e = setup("psi-warrior", 10)
    dice(monkeypatch)
    assert dnd.resisted_damage(c, 10, "psychic") == 5
    c["conditions"] = ["charmed", "frightened"]
    rt.dispatch_event  # The actual turn command owns the journal.
    prior = room["combat"]["order"][
        (room["combat"]["order"].index(c["id"]) - 1) % len(room["combat"]["order"])
    ]
    room["combat"]["index"] = room["combat"]["order"].index(prior)
    command(room, dnd.actor(room, prior), "end_turn")
    settle(room, ["accept"])
    assert "charmed" not in c["conditions"] and "frightened" not in c["conditions"]


@pytest.mark.parametrize(
    "key",
    [
        k
        for k, v in MANEUVERS.items()
        if v[2] == "hit"
        and k not in {"sweeping_attack", "disarming_attack", "maneuvering_attack"}
    ],
)
def test_battle_master_hit_maneuvers_spend_one_die(monkeypatch, key):
    room, c, e = setup("battle-master", 10, [key])
    dice(monkeypatch, 15)
    strike(room, c, e)
    settle(room, [key, "superiority", "str", "ft10"])
    assert c["dnd"]["resources"]["superiority"] == 4


def test_precision_prevents_second_maneuver_on_same_attack(monkeypatch):
    room, c, e = setup("battle-master", 10, ["precision_attack", "trip_attack"])
    dice(monkeypatch, 10, 8)
    e["ac"] = 21
    strike(room, c, e)
    result = settle(room, ["accept", "trip_attack"])
    assert result["hit"] and c["dnd"]["resources"]["superiority"] == 4
    assert "prone" not in e["conditions"]


def test_relentless_uses_free_d8_without_refilling_pool(monkeypatch):
    room, c, e = setup("battle-master", 18, ["trip_attack"])
    dice(monkeypatch, 15)
    rt.sync_resources(room, c)
    c["dnd"]["resources"]["superiority"] = 0
    strike(room, c, e)
    settle(room, ["trip_attack", "relentless", "str"])
    assert (
        c["dnd"]["resources"]["superiority"] == 0
        and c["dnd"]["battle_master"]["relentless_turn"]
    )
    result = strike(room, c, e)
    assert not result.get("waiting_for_rule_decision")


def test_maneuver_training_selection_and_retraining():
    from app.battle_maneuvers import select_training

    room, c, e = setup("battle-master", 3)
    room["combat"]["active"] = False
    select_training(
        room,
        c,
        dict(
            maneuvers=["rally", "trip_attack", "precision_attack"],
            skill="history",
            tool="smiths-tools",
        ),
    )
    c["dnd"]["level"] = 7
    select_training(
        room, c, dict(maneuvers=["rally", "trip_attack", "parry", "riposte", "ambush"])
    )
    assert "smiths-tools" in c["dnd"]["tool_proficiencies"]
    with pytest.raises(ValueError):
        select_training(
            room,
            c,
            dict(
                maneuvers=[
                    "rally",
                    "trip_attack",
                    "parry",
                    "riposte",
                    "feinting_attack",
                ]
            ),
        )


def test_evasive_footwork_adds_ac_and_disengages(monkeypatch):
    room, c, e = setup("battle-master", 3, ["evasive_footwork"])
    dice(monkeypatch)
    ac = c["ac"]
    command(room, c, "feature", feature="maneuver_evasive_footwork")
    assert c["ac"] == ac + 4 and any(
        v.get("type") == "disengage" for v in c["dnd"]["effects"]
    )


def test_eldritch_weapon_bond_blocks_disarm_and_summons(monkeypatch):
    from app.eldritch_knight import disarmable
    from test_inventory import give

    room, c, e = setup("eldritch-knight", 3)
    inventory.ensure_room(room)
    room["combat"]["active"] = False
    item = give(room, c, "longsword")
    command(
        room,
        c,
        "feature",
        feature="bond_weapon",
        parameters=dict(item=item["id"], rest="ritual"),
    )
    assert not disarmable(room, c, item["id"]) and room["elapsed_hours"] >= 1
    # Drop the exact item and its persistent bond, then recall it.
    c["dnd"]["inventory"].remove(item)
    c["dnd"]["equipment_slots"].clear()
    inventory.sync(room, c)
    room.setdefault("rule_runtime", {}).setdefault("ground_items", []).append(
        dict(position=dict(x=2, y=1), items=[item])
    )
    room["combat"]["active"] = True
    command(
        room,
        c,
        "feature",
        feature="summon_bonded_weapon",
        parameters=dict(item=item["id"], hand="main_hand"),
    )
    assert c["dnd"]["equipment_slots"]["main_hand"] == item["id"]


def test_war_magic_uses_one_attack_and_preserves_action_surge_restriction(monkeypatch):
    room, c, e = setup("eldritch-knight", 7)
    dice(monkeypatch)
    c["dnd"].update(prepared=["fire-bolt"], spellcasting="int")
    result = command(
        room,
        c,
        "feature",
        feature="war_magic",
        targets=[e["id"]],
        parameters=dict(spell="fire-bolt", slot=0),
    )
    assert not result.get("waiting_for_rule_decision")
    b = room["combat"]["budgets"][c["id"]]
    assert b["action"] == 0 and b["attacks"] == 1
    b.update(attacks=0, nonmagic_actions=1, attack_source_nonmagic=True)
    with pytest.raises(ValueError, match="魔法"):
        command(
            room,
            c,
            "feature",
            feature="war_magic",
            targets=[e["id"]],
            parameters=dict(spell="fire-bolt", slot=0),
        )


def test_improved_war_magic_uses_two_attacks_and_one_spell_slot(monkeypatch):
    room, c, e = setup("eldritch-knight", 18)
    dice(monkeypatch)
    c["dnd"].update(
        prepared=["magic-missile"],
        spellcasting="int",
        slots={"1": dict(max=2, remaining=2)},
    )
    command(
        room,
        c,
        "feature",
        feature="improved_war_magic",
        targets=[e["id"]],
        parameters=dict(spell="magic-missile", slot=1),
    )
    assert (
        room["combat"]["budgets"][c["id"]]["attacks"] == 1
        and c["dnd"]["slots"]["1"]["remaining"] == 1
    )


def test_eldritch_strike_only_affects_own_next_spell_save(monkeypatch):
    from app.eldritch_knight import save_disadvantage

    room, c, e = setup("eldritch-knight", 10)
    dice(monkeypatch)
    strike(room, c, e)
    assert not save_disadvantage(e, "someone-else")
    assert save_disadvantage(e, c["id"]) and not save_disadvantage(e, c["id"])


def test_arcane_charge_can_be_saved_until_after_surge_action(monkeypatch):
    room, c, e = setup("eldritch-knight", 15)
    dice(monkeypatch)
    command(room, c, "feature", feature="action_surge")
    settle(room, ["later"])
    assert c["dnd"]["arcane_charge"]
    strike(room, c, e)
    ex = rt.Execution(
        room, c, library().definitions["feature.arcane_charge"], {}, library()
    )
    from app.eldritch_knight import charge_points

    point = charge_points(ex)[0]["position"]
    from app.rule_entities import world_point

    p = world_point(room, point)
    command(room, c, "feature", feature="arcane_charge", parameters=p)
    assert room["combat"]["positions"][c["id"]] == p and not c["dnd"].get(
        "arcane_charge"
    )


@pytest.mark.parametrize(
    "key,skill",
    [
        ("ambush", "stealth"),
        ("commanding_presence", "persuasion"),
        ("tactical_assessment", "history"),
    ],
)
def test_battle_master_check_maneuvers_add_die_before_roll(monkeypatch, key, skill):
    room, c, e = setup("battle-master", 3, [key])
    dice(monkeypatch, 10)
    result = command(room, c, "check", skill=skill, dc=10)
    assert result["waiting_for_rule_decision"]
    result = settle(room, ["accept"])
    assert result["total"] >= 13 and c["dnd"]["resources"]["superiority"] == 3


def test_battle_master_feint_grants_advantage_and_extra_damage(monkeypatch):
    room, c, e = setup("battle-master", 3, ["feinting_attack"])
    dice(monkeypatch, 12)
    command(room, c, "feature", feature="maneuver_feinting_attack", target_id=e["id"])
    result = strike(room, c, e)
    assert result["attack"]["advantage"] and c["dnd"]["resources"]["superiority"] == 3
    assert not any(v.get("type") == "bm_feint" for v in c["dnd"]["effects"])


def test_battle_master_rally_and_knowledge_reset(monkeypatch):
    room, c, e = setup("battle-master", 7, ["rally"])
    dice(monkeypatch)
    ally = fallen(room, 1, 2)
    ally["hp"] = 20
    ally["conditions"] = []
    command(room, c, "feature", feature="maneuver_rally", target_id=ally["id"])
    assert ally["dnd"]["temp_hp"] == 7
    room["combat"]["budgets"][c["id"]]["bonus"] = 1
    e["dnd"]["resistances"] = ["fire"]
    result = command(room, c, "feature", feature="know_your_enemy", target_id=e["id"])
    assert c["dnd"]["resources"]["know_your_enemy"] == 0
    command(room, c, "feature", feature="reset_know_your_enemy")
    assert (
        c["dnd"]["resources"]["know_your_enemy"] == 1
        and c["dnd"]["resources"]["superiority"] == 3
    )


def test_battle_master_parry_spends_reaction_and_reduces_damage(monkeypatch):
    room, c, e = setup("battle-master", 3, ["parry"])
    dice(monkeypatch, 15)
    room["combat"]["index"] = room["combat"]["order"].index(e["id"])
    e["dnd"]["weapons"] = ["longsword"]
    e["dnd"]["enemy_range"] = [5, 5]
    c["ac"] = 1
    c["dnd"]["armor"] = "none"
    c["dnd"]["shield"] = False
    before = c["hp"]
    command(room, e, "attack", target_id=c["id"], weapon="longsword")
    result = settle(room, ["str"])
    assert (
        c["dnd"]["resources"]["superiority"] == 3
        and room["combat"]["budgets"][c["id"]]["reaction"] == 0
    )
    assert before - c["hp"] < 8


def test_battle_master_riposte_uses_reaction_after_melee_miss(monkeypatch):
    room, c, e = setup("battle-master", 3, ["riposte"])
    dice(monkeypatch, 2)
    room["combat"]["index"] = room["combat"]["order"].index(e["id"])
    e["dnd"]["weapons"] = ["longsword"]
    e["dnd"]["enemy_range"] = [5, 5]
    before = e["hp"]
    command(room, e, "attack", target_id=c["id"], weapon="longsword")
    settle(room, ["accept", "longsword"])
    assert (
        c["dnd"]["resources"]["superiority"] == 3
        and room["combat"]["budgets"][c["id"]]["reaction"] == 0
    )


def test_battle_master_bait_switch_requires_consent_and_moves_both(monkeypatch):
    room, c, e = setup("battle-master", 3, ["bait_and_switch"])
    dice(monkeypatch)
    ally = fallen(room, 1, 2)
    ally["hp"] = 20
    ally["conditions"] = []
    a = copy.deepcopy(room["combat"]["positions"][c["id"]])
    b = copy.deepcopy(room["combat"]["positions"][ally["id"]])
    movement = room["combat"]["budgets"][c["id"]]["movement"]
    command(
        room, c, "feature", feature="maneuver_bait_and_switch", target_id=ally["id"]
    )
    settle(room, ["willing", c["id"]])
    assert (
        room["combat"]["positions"][c["id"]] == b
        and room["combat"]["positions"][ally["id"]] == a
    )
    assert (
        room["combat"]["budgets"][c["id"]]["movement"] == movement - 5
        and c["dnd"]["resources"]["superiority"] == 3
    )


def test_psi_bulwark_cover_ends_when_source_incapacitated(monkeypatch):
    from app.psionic_powers import cover_bonus

    room, c, e = setup("psi-warrior", 15)
    dice(monkeypatch)
    c["dnd"]["abilities"]["int"] = 16
    command(room, c, "feature", feature="bulwark_of_force", targets=[c["id"]])
    from app.rule_context import room_scope

    with room_scope(room):
        assert cover_bonus(c) == 2
        dnd.add_condition(room, c, "incapacitated")
        assert cover_bonus(c) == 0


def test_psi_telekinetic_master_holds_then_releases_on_concentration_loss(monkeypatch):
    room, c, e = setup("psi-warrior", 18)
    dice(monkeypatch, 1)
    p = room["combat"]["positions"][e["id"]]
    command(
        room,
        c,
        "feature",
        feature="telekinetic_master",
        target_id=e["id"],
        parameters=dict(mode="creature", object_interaction="move", x=p["x"], y=p["y"]),
    )
    assert c["dnd"]["concentration"]["psionic"] and "restrained" in e["conditions"]
    room["combat"]["budgets"][c["id"]]["action"] = 1
    with pytest.raises(ValueError, match="之后"):
        command(
            room,
            c,
            "feature",
            feature="telekinetic_control",
            target_id=e["id"],
            parameters=dict(
                mode="creature", object_interaction="move", x=p["x"], y=p["y"]
            ),
        )
    dnd.drop_concentration(room, c)
    assert "restrained" not in e["conditions"] and not e["dnd"].get("psi_air")


def test_psi_movement_refusal_rolls_back_action_and_resource(monkeypatch):
    room, c, e = setup("psi-warrior", 3)
    dice(monkeypatch)
    ally = fallen(room, 1, 2)
    ally["hp"] = 20
    ally["conditions"] = []
    command(
        room,
        c,
        "feature",
        feature="telekinetic_movement",
        target_id=ally["id"],
        parameters=dict(mode="creature", object_interaction="move", x=1, y=2),
    )
    settle(room, ["unwilling"])
    assert room["combat"]["budgets"][c["id"]]["action"] == 1
    assert (
        "psi_movement" not in c["dnd"].get("resources", {})
        or c["dnd"]["resources"]["psi_movement"] == 1
    )


@pytest.mark.parametrize(
    "sub", ["champion", "psi-warrior", "battle-master", "eldritch-knight"]
)
def test_subclass_passives_roundtrip_and_tampering_rejected(sub):
    from app.rule_state_validation import restore

    room, c, e = setup(sub, 18, ["trip_attack"])
    rt.sync_resources(room, c)
    # Public options synchronizes permanent feature records.
    from app.class_abilities import options

    options(room, c)
    from app.rule_passives import sync

    sync(room, c)
    restore(copy.deepcopy(room))
    types = {
        "champion": "martial_training",
        "psi-warrior": "psionic_training",
        "battle-master": "bm_training",
        "eldritch-knight": "ek_training",
    }
    row = next(v for v in c["dnd"]["effects"] if v.get("type") == types[sub])
    row["spec"]["id"] = "forged.policy"
    with pytest.raises((ValueError, KeyError)):
        restore(room)


def test_war_magic_cannot_replace_every_attack_with_cantrips(monkeypatch):
    room, c, e = setup("eldritch-knight", 20)
    dice(monkeypatch)
    c["dnd"].update(prepared=["fire-bolt"], spellcasting="int")
    command(
        room,
        c,
        "feature",
        feature="war_magic",
        targets=[e["id"]],
        parameters=dict(spell="fire-bolt", slot=0),
    )
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="一次"):
        command(
            room,
            c,
            "feature",
            feature="war_magic",
            targets=[e["id"]],
            parameters=dict(spell="fire-bolt", slot=0),
        )
    assert room == before
    strike(room, c, e)
    strike(room, c, e)
    strike(room, c, e)
    # Another ordinary Attack action would grant its own replacement, while Surge does not.
    room["combat"]["budgets"][c["id"]]["action"] = 1
    command(
        room,
        c,
        "feature",
        feature="war_magic",
        targets=[e["id"]],
        parameters=dict(spell="fire-bolt", slot=0),
    )
    assert room["combat"]["budgets"][c["id"]]["attacks"] == 3


def test_war_magic_rejects_unprepared_and_non_wizard_spells_without_spending(
    monkeypatch,
):
    room, c, e = setup("eldritch-knight", 7)
    dice(monkeypatch)
    c["dnd"].update(prepared=["sacred-flame"], spellcasting="int")
    before = copy.deepcopy(room)
    for key in ["sacred-flame", "fire-bolt"]:
        with pytest.raises(ValueError):
            command(
                room,
                c,
                "feature",
                feature="war_magic",
                targets=[e["id"]],
                parameters=dict(spell=key, slot=0),
            )
        assert room == before


def test_bond_third_weapon_requires_explicit_replacement(monkeypatch):
    from test_inventory import give

    room, c, e = setup("eldritch-knight", 3)
    inventory.ensure_room(room)
    room["combat"]["active"] = False
    weapons = [give(room, c, k) for k in ["longsword", "rapier", "shortsword"]]
    for item in weapons[:2]:
        command(
            room,
            c,
            "feature",
            feature="bond_weapon",
            parameters=dict(item=item["id"], rest="ritual"),
        )
    with pytest.raises(ValueError, match="两把"):
        command(
            room,
            c,
            "feature",
            feature="bond_weapon",
            parameters=dict(item=weapons[2]["id"], rest="ritual"),
        )
    command(
        room,
        c,
        "feature",
        feature="bond_weapon",
        parameters=dict(item=weapons[2]["id"], rest="ritual", replace=weapons[0]["id"]),
    )
    assert len(c["dnd"]["eldritch_bonds"]) == 2 and not weapons[0].get("war_bond")
    from app.rule_state_validation import restore

    restore(copy.deepcopy(room))


def test_eldritch_strike_disadvantage_is_applied_by_actual_spell_context(monkeypatch):
    from app.eldritch_knight import spell_scope

    room, c, e = setup("eldritch-knight", 10)
    dice(monkeypatch)
    strike(room, c, e)

    @spell_scope
    def save(room, c):
        return dnd.d20(e, "dex", "save", dc=10, spell=True)

    from app.rule_context import room_scope

    with room_scope(room):
        first = save(room, c)
        second = save(room, c)
    assert first["disadvantage"] and not second["disadvantage"]


def test_battle_master_commander_strike_uses_ally_reaction_not_bonus(monkeypatch):
    room, c, e = setup("battle-master", 5, ["commanders_strike"])
    dice(monkeypatch, 15)
    ally = fallen(room, 2, 2)
    ally["hp"] = 20
    ally["conditions"] = []
    before = e["hp"]
    command(
        room, c, "feature", feature="maneuver_commanders_strike", target_id=ally["id"]
    )
    settle(room, [e["id"], "longsword"])
    assert e["hp"] < before and room["combat"]["budgets"][ally["id"]]["reaction"] == 0
    assert (
        room["combat"]["budgets"][c["id"]]["bonus"] == 1
        and room["combat"]["budgets"][c["id"]]["attacks"] == 1
    )


def test_battle_master_sweep_uses_original_attack_for_second_target(monkeypatch):
    room, c, e = setup("battle-master", 3, ["sweeping_attack"])
    dice(monkeypatch, 15)
    second = room["combat"]["enemies"][1]
    room["combat"]["positions"][second["id"]] = {"x": 2, "y": 2}
    second["ac"] = 1
    before = second["hp"]
    strike(room, c, e)
    settle(room, ["sweeping_attack", second["id"]])
    assert before - second["hp"] == 4 and c["dnd"]["resources"]["superiority"] == 3


def test_battle_master_disarm_drops_real_held_item(monkeypatch):
    from test_inventory import give

    room, c, e = setup("battle-master", 3, ["disarming_attack"])
    inventory.ensure_room(room)
    dice(monkeypatch, 15)
    e["dnd"].update(inventory=[], inventory_version=1, equipment_slots={})
    item = give(room, e, "longsword")
    inventory.equip(room, e, item["id"], "main_hand")
    strike(room, c, e)
    dice(monkeypatch, 1)
    settle(room, ["disarming_attack", "str", item["id"]])
    assert item["id"] not in e["dnd"]["equipment_slots"].values()
    assert any(
        item["id"] == v["id"]
        for g in room["rule_runtime"]["ground_items"]
        for v in g.get("items", [])
    )


def test_maneuvering_move_offers_only_allies_and_uses_their_reaction(monkeypatch):
    room, c, e = setup("battle-master", 3, ["maneuvering_attack"])
    dice(monkeypatch, 15)
    ally = fallen(room, 1, 2)
    ally["hp"] = 20
    ally["conditions"] = []
    strike(room, c, e)
    # Resolve the hit selection, then inspect the controller's ally choice.
    w = decisions.pending(room)["window"]
    decisions.answer(
        room,
        w["controller_id"],
        dict(
            window_id=w["id"],
            choice="maneuvering_attack",
            selections=[],
            expected_revision=room["revision"],
            control_version=w["control_version"],
        ),
    )
    w = decisions.pending(room)["window"]
    assert w["choices"] == [ally["id"], "decline"]
    decisions.answer(
        room,
        w["controller_id"],
        dict(
            window_id=w["id"],
            choice=ally["id"],
            selections=[],
            expected_revision=room["revision"],
            control_version=w["control_version"],
        ),
    )
    w = decisions.pending(room)["window"]
    point = w["parameters"][0]["points"][0]["position"]
    movement = room["combat"]["budgets"][ally["id"]]["movement"]
    settle(room, ["accept"], point)
    assert (
        room["combat"]["budgets"][ally["id"]]["reaction"] == 0
        and room["combat"]["budgets"][ally["id"]]["movement"] == movement
    )


def test_battle_master_lunge_grants_dash_and_links_straight_move_to_next_attack(
    monkeypatch,
):
    room, c, e = setup("battle-master", 3, ["lunging_attack"])
    dice(monkeypatch, 15)
    movement = room["combat"]["budgets"][c["id"]]["movement"]
    command(room, c, "feature", feature="maneuver_lunging_attack")
    assert (
        room["combat"]["budgets"][c["id"]]["movement"]
        == movement + c["dnd"]["effective_speed"]
    )
    command(room, c, "move", to={"x": 2, "y": 2})
    settle(room)
    result = strike(room, c, e)
    settle(room, ["lunging_attack"])
    assert (
        c["dnd"]["resources"]["superiority"] == 3 and result["damage"]["applied"] >= 8
    )


def test_psi_object_movement_and_fixed_object_rejection(monkeypatch):
    from app.psionic_powers import register_object

    room, c, e = setup("psi-warrior", 3)
    dice(monkeypatch)
    data = dict(name="木箱", size=2, fixed=False, x=1, y=2)
    object_id = register_object(room, data)["object_id"]
    command(
        room,
        c,
        "feature",
        feature="telekinetic_movement",
        parameters=dict(
            mode="object", object_interaction="move", object_id=object_id, x=1, y=3
        ),
    )
    obj = room["rule_runtime"]["psi_objects"][0]
    assert obj["position"] == {"x": 1, "y": 3}
    obj["fixed"] = True
    room["combat"]["budgets"][c["id"]]["action"] = 1
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="固定"):
        command(
            room,
            c,
            "feature",
            feature="telekinetic_movement",
            parameters=dict(
                mode="object", object_interaction="move", object_id=object_id, x=1, y=2
            ),
        )
    assert room == before


def test_bonded_weapon_retains_instance_when_transferred_and_recalled(monkeypatch):
    from test_inventory import give

    room, c, e = setup("eldritch-knight", 3)
    inventory.ensure_room(room)
    room["combat"]["active"] = False
    ally = fallen(room, 2, 2)
    ally["hp"] = 20
    ally["conditions"] = []
    inventory.ensure_character(room, ally)
    item = give(room, c, "longsword")
    command(
        room,
        c,
        "feature",
        feature="bond_weapon",
        parameters=dict(item=item["id"], rest="ritual"),
    )
    inventory.command(
        room,
        dict(
            op="transfer_item",
            actor_id=c["id"],
            target_id=ally["id"],
            item_id=item["id"],
            quantity=1,
        ),
    )
    handed = inventory.find(ally, item["id"])
    assert handed["war_bond"] == c["id"]
    c["dnd"]["equipment_slots"].clear()
    inventory.sync(room, c)
    command(
        room,
        c,
        "feature",
        feature="summon_bonded_weapon",
        parameters=dict(item=item["id"], hand="main_hand"),
    )
    assert c["dnd"]["equipment_slots"]["main_hand"] == item["id"] and not any(
        i["id"] == item["id"] for i in inventory.items(ally)
    )


def test_bonded_weapon_merchant_inventory_is_locatable_and_recall_invalidates_quote(
    monkeypatch,
):
    from test_inventory import give

    room, c, e = setup("eldritch-knight", 3)
    inventory.ensure_room(room)
    room["combat"]["active"] = False
    item = give(room, c, "longsword")
    command(
        room,
        c,
        "feature",
        feature="bond_weapon",
        parameters=dict(item=item["id"], rest="ritual"),
    )
    c["dnd"]["inventory"].remove(item)
    c["dnd"]["equipment_slots"].clear()
    inventory.sync(room, c)
    merchant = dict(ref="smith", name="铁匠", items=[], revision=0)
    room["merchants"] = {"smith": merchant}
    inventory.add(room, merchant["items"], item["definition_id"], 1, item)
    command(
        room,
        c,
        "feature",
        feature="summon_bonded_weapon",
        parameters=dict(item=item["id"], hand="main_hand"),
    )
    assert (
        not merchant["items"]
        and merchant["revision"] == 1
        and inventory.find(c, item["id"])["war_bond"] == c["id"]
    )


@pytest.mark.parametrize(
    "level,top,sides", [(3, 4, 8), (7, 5, 8), (10, 5, 10), (15, 6, 10), (18, 6, 12)]
)
def test_battle_master_pool_growth_and_short_rest(level, top, sides):
    from app.battle_maneuvers import specs

    room, c, e = setup("battle-master", level, ["trip_attack"])
    rt.sync_resources(room, c)
    assert c["dnd"]["resources"]["superiority"] == top
    assert (
        max(
            int(ex.ev(s.dice_sides))
            for s, ex in specs(room, c)
            if s.dice_sides is not None
        )
        == sides
    )
    c["dnd"]["resources"]["superiority"] = 0
    room["combat"]["active"] = False
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="short"))
    assert c["dnd"]["resources"]["superiority"] == top


def test_champion_survivor_natural18_death_save_restores_one_hp(monkeypatch):
    room, c, e = setup("champion", 18)
    dice(monkeypatch, 18)
    c["hp"] = 0
    c["conditions"] = ["prone", "unconscious"]
    notations = []
    original = rules.roll

    def traced(notation, **kwargs):
        notations.append(notation)
        return original(notation, **kwargs)

    monkeypatch.setattr(rules, "roll", traced)
    # The map server owns death saves at turn start.
    prior = room["combat"]["order"][
        (room["combat"]["order"].index(c["id"]) - 1) % len(room["combat"]["order"])
    ]
    room["combat"]["index"] = room["combat"]["order"].index(prior)
    command(room, dnd.actor(room, prior), "end_turn")
    settle(room)
    assert c["hp"] == 1 and not c["dnd"]["death"]["dead"]
    assert "d20 adv" in notations


def test_champion_athletics_advantage_and_spell_critical_not_expanded(monkeypatch):
    room, c, e = setup("champion", 3)
    dice(monkeypatch, 19)
    result = command(room, c, "check", skill="athletics", dc=10)
    assert result["advantage"]
    c["dnd"].update(prepared=["fire-bolt"], spellcasting="int")
    result = command(room, c, "cast", spell="fire-bolt", targets=[e["id"]])
    assert not result.get("waiting_for_rule_decision")
    assert not any(v.get("critical") for v in result.get("results", []))


def test_arcane_charge_now_or_later_are_single_use_and_expire(monkeypatch):
    room, c, e = setup("eldritch-knight", 15)
    dice(monkeypatch)
    command(room, c, "feature", feature="action_surge")
    w = decisions.pending(room)["window"]
    point = w["parameters"][0]["points"][0]["position"]
    settle(room, ["now"], point)
    assert not c["dnd"].get("arcane_charge")
    with pytest.raises(ValueError):
        command(room, c, "feature", feature="arcane_charge", parameters=dict(x=1, y=1))
    room["combat"]["serial"] += 1
    c["dnd"].pop("ability_prepared_turn", None)
    rt.sync_resources(room, c)
    c["dnd"]["resources"]["action_surge"] = 1
    command(room, c, "feature", feature="action_surge")
    settle(room, ["later"])
    room["combat"]["serial"] += 1
    with pytest.raises(ValueError, match="本回合"):
        command(room, c, "feature", feature="arcane_charge", parameters=dict(x=1, y=1))


@pytest.mark.parametrize(
    "sub", ["champion", "psi-warrior", "battle-master", "eldritch-knight"]
)
def test_full_export_restores_each_subclass_without_model_calls(sub):
    from app.rule_passives import sync
    from app.restore import restore_bundle
    from app.psionic_powers import register_object

    room, c, e = setup(sub, 18, ["trip_attack"])
    sync(room, c)
    room.update(format="ai-gm-web-0.1", premise="联合验证", round=1)
    if sub == "psi-warrior":
        register_object(room, dict(name="木箱", size=2, fixed=False, x=1, y=2))
    restored = restore_bundle(copy.deepcopy(room), "恢复验证", "new-owner", "fake")
    assert restored["characters"][0]["dnd"]["subclass"] == sub
    if sub == "psi-warrior":
        assert (
            restored["rule_runtime"]["psi_objects"]
            == room["rule_runtime"]["psi_objects"]
        )
