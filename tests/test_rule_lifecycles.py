"""Synthetic mechanism fixtures only: no new official content or real model calls."""

import copy, json, shutil
import pytest
from app import (
    dnd2024 as dnd,
    tactical,
    rules,
    rule_runtime as runtime,
    rule_entities as entities,
    rule_decisions as decisions,
    battlefield as grid,
)
from app.rule_library import Library, ROOT, pinned
from test_battle_improvements import setup, command
from test_rule_runtime import intent


def const(value):
    return dict(type="constant", value=value)


def ref(path):
    return dict(type="reference", path=path)


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path / "runtime"))
    room, c = setup()
    room["host"] = "host"
    root = tmp_path / "rules"
    shutil.copytree(ROOT, root)
    card = dict(
        id="test.beast",
        name="机制测试生物",
        source_entry="feature:fighter-1-second-wind",
        hp=15,
        ac=13,
        abilities=dict(str=16, dex=14, con=12, int=2, wis=12, cha=6),
        speed=40,
        size=2,
        attacks=[
            dict(
                id="claw", name="爪击", bonus=4, damage="1d6+2", damage_type="slashing"
            )
        ],
    )
    (root / "catalogue.json").write_text(json.dumps({"test.beast": card}))

    def install(definition, mechanics=(), context=()):
        definition = dict(
            kind="feature", class_id="fighter", minimum_class_level=1, **definition
        )
        mechanics = list(mechanics)
        if any(m["kind"] in {"summoned_entities", "transformation"} for m in mechanics):
            from app.rule_library import source_provenance

            mechanics.append(
                dict(
                    id="test.catalogue",
                    kind="external_statblocks",
                    applies_to=[definition["id"]],
                    entries=[
                        dict(
                            id="test.beast",
                            kind="statblock",
                            sources=source_provenance("feature:fighter-1-second-wind")[
                                "sources"
                            ],
                            content_id="test.beast",
                            resolution="catalogue_verified",
                        )
                    ],
                )
            )
        definition["mechanic_ids"] = [m["id"] for m in mechanics]
        name = definition["id"]
        (root / "rules/custom.rule.json").write_text(
            json.dumps(
                dict(
                    source_entry="feature:fighter-1-second-wind",
                    definition=definition,
                    mechanics=mechanics,
                    binding=dict(
                        op=(
                            "event"
                            if definition["triggers"][0]["event"] != "activate"
                            else "feature"
                        ),
                        key="test",
                    ),
                )
            )
        )
        common = json.loads((root / "common.json").read_text())
        known_context = {row["path"]["path"] for row in common["context"]}
        common["context"] += [
            row for row in context if row["path"]["path"] not in known_context
        ]
        (root / "common.json").write_text(json.dumps(common))
        lib = Library(root)
        assert lib.status[name]["execution_ready"], lib.status[name]
        monkeypatch.setattr(runtime, "default_library", lambda: lib)
        return lib

    return room, c, install


def definition(steps, parameters=(), target=None, costs=(), trigger=None):
    return dict(
        id="test.mechanism",
        name="机制测试",
        parameters=list(parameters),
        triggers=[trigger or dict(id="use", event="activate")],
        programs=[
            dict(
                id="main",
                trigger="use",
                target=target or dict(entity="self"),
                costs=list(costs),
                steps=steps,
            )
        ],
    )


def summon_spec(**change):
    return (
        dict(
            id="test.summon",
            kind="summoned_entities",
            applies_to=["test.mechanism"],
            catalogue_ids=["test.beast"],
            maximum_count=const(1),
            placement_range_ft=const(30),
            control=dict(
                controller="owner",
                initiative="owner_turn_after",
                command_cost="none",
                uncommanded="dodge",
            ),
            duration=dict(kind="seconds", amount=const(60)),
            on_replaced="dismiss_previous",
            on_owner_incapacitated="dismiss",
            at_zero_hp="disappear",
        )
        | change
    )


def form_spec(**change):
    return (
        dict(
            id="test.form",
            kind="transformation",
            applies_to=["test.mechanism"],
            catalogue_ids=["test.beast"],
            retain=[
                "identity",
                "mental_abilities",
                "hp",
                "features",
                "skills",
                "saves",
                "concentration",
                "proficiency",
            ],
            replace=["physical_abilities", "size", "movement", "ac", "attacks"],
            hp_model="temporary_buffer",
            temporary_hp=const(5),
            overflow="not_applicable",
            end_on_buffer_depleted=False,
            equipment="merge",
            proficiency_merge="higher_own_or_form",
            speech="retain",
            casting="prohibited",
            end_when=["duration", "incapacitated", "dead", "dismissed"],
            duration=dict(kind="seconds", amount=const(60)),
        )
        | change
    )


def use(room, c, selections=()):
    return command(
        room,
        c,
        "rule",
        intent=intent(room, c, "test.mechanism", selections=list(selections)),
    )


def position(room, x=2, y=2):
    p = dict(x=x, y=y)
    center = grid.center(p)
    return dict(
        id="point",
        value=dict(
            kind="point",
            position=dict(
                plane_id="material",
                map_id=room["combat"]["encounter_id"],
                x_ft=center["x"],
                y_ft=center["y"],
                z_ft=grid.elevation(room["combat"]["map"], p),
            ),
        ),
    )


def test_summon_is_real_allied_unit_with_legal_turn_and_attack(fixture, monkeypatch):
    room, c, install = fixture
    install(
        definition(
            [
                dict(
                    id="spawn",
                    type="spawn_entity",
                    spec_id="test.summon",
                    template_id="test.beast",
                    point_parameter="point",
                )
            ],
            parameters=[dict(id="point", kind="point", label="落点")],
        ),
        [summon_spec()],
    )
    result = use(room, c, [position(room)])
    summon = entities.entities(room)[0]
    assert dnd.actor(room, summon["id"]) is summon
    assert tactical.team(room, summon["id"]) == "party"
    assert (
        room["combat"]["order"].index(summon["id"])
        == room["combat"]["order"].index(c["id"]) + 1
    )
    assert summon["ac"] == 13 and summon["hp"] == 15
    assert tactical.held_weapons(room, summon) == ["claw"]
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, summon, "end_turn")
    assert room == before
    room["combat"]["index"] = room["combat"]["order"].index(summon["id"])
    enemy = room["combat"]["enemies"][0]
    room["combat"]["positions"][enemy["id"]] = dict(x=3, y=2)
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda n, s: [10 if s == 20 else 3] * n
    )
    hit = command(room, summon, "attack", target_id=enemy["id"], weapon="claw")
    assert hit["attack"]["bonus"] == 4
    assert enemy["hp"] < enemy["max_hp"]


def test_summon_cleanup_preserves_external_items_and_cursor(fixture):
    room, c, install = fixture
    install(
        definition(
            [
                dict(
                    id="spawn",
                    type="spawn_entity",
                    spec_id="test.summon",
                    template_id="test.beast",
                    point_parameter="point",
                )
            ],
            parameters=[dict(id="point", kind="point", label="落点")],
        ),
        [summon_spec()],
    )
    use(room, c, [position(room)])
    summon = entities.entities(room)[0]
    summon["summon"]["external_items"] = [dict(id="external", name="别人给的物品")]
    current = tactical.current(room)
    room["elapsed_hours"] = 1
    runtime.expire(room)
    assert not entities.entities(room) and tactical.current(room) == current
    assert room["rule_runtime"]["ground_items"][0]["items"][0]["id"] == "external"
    assert summon["id"] not in room["combat"]["positions"]


def test_summon_collision_rolls_back_everything(fixture):
    room, c, install = fixture
    install(
        definition(
            [
                dict(
                    id="spawn",
                    type="spawn_entity",
                    spec_id="test.summon",
                    template_id="test.beast",
                    point_parameter="point",
                )
            ],
            parameters=[dict(id="point", kind="point", label="落点")],
        ),
        [summon_spec()],
    )
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="占据"):
        use(room, c, [position(room, 1, 1)])
    assert room == before


def test_form_overlay_does_not_restore_spent_hp_or_resources(fixture):
    room, c, install = fixture
    old = copy.deepcopy(c)
    install(
        definition(
            [
                dict(
                    id="form",
                    type="transform",
                    spec_id="test.form",
                    template_id="test.beast",
                )
            ]
        ),
        [form_spec()],
    )
    use(room, c)
    assert (
        c["dnd"]["abilities"]["str"] == 16
        and c["ac"] == 13
        and c["dnd"]["effective_speed"] == 40
    )
    assert c["dnd"]["abilities"]["int"] == old["dnd"]["abilities"]["int"]
    assert c["dnd"]["temp_hp"] == 5
    assert tactical.held_weapons(room, c) == ["claw"]
    with pytest.raises(ValueError, match="形态"):
        entities.check_cast(c)
    dnd.damage(room, c, 7, "force")
    assert c["hp"] == old["hp"] - 2
    assert c["dnd"].get("rule_form")  # temp HP exhaustion alone does not end it
    entities.end_form(room, c)
    assert c["dnd"]["abilities"] == old["dnd"]["abilities"] and c["hp"] == old["hp"] - 2
    assert c["dnd"]["weapons"] == old["dnd"]["weapons"]


def test_replacement_hp_pool_applies_overflow_once(fixture):
    room, c, install = fixture
    spec = form_spec(hp_model="replacement_pool", overflow="apply_to_original")
    spec.pop("temporary_hp")
    install(
        definition(
            [
                dict(
                    id="form",
                    type="transform",
                    spec_id="test.form",
                    template_id="test.beast",
                )
            ]
        ),
        [spec],
    )
    before = c["hp"]
    use(room, c)
    assert c["hp"] == 15
    dnd.damage(room, c, 17, "force")
    assert not c["dnd"].get("rule_form") and c["hp"] == before - 2
    assert not c["dnd"]["death"]["dead"]


def test_optional_reaction_replays_known_roll_without_reroll_or_double_cost(
    fixture, monkeypatch
):
    room, c, install = fixture
    lib = install(
        definition(
            [
                dict(
                    id="replace",
                    type="replace_roll",
                    roll_reference=ref("event.roll.handle"),
                    replacement=const(20),
                    use="new",
                )
            ],
            costs=[dict(id="reaction", kind="reaction", amount=const(1))],
            trigger=dict(
                id="use",
                event="save_failed",
                phase="after",
                optional=True,
                window="reaction",
                information="after_result",
            ),
        )
    )
    calls = []
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda n, s: calls.append(s) or [2] * n
    )
    result = command(room, c, "check", ability="wis", kind="save", dc=15)
    assert result["waiting_for_rule_decision"] and calls == [20]
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 1
    assert pinned(lib.digest).digest == lib.digest
    window = decisions.public(room, "host")[0]
    with pytest.raises(ValueError, match="待决"):
        command(room, c, "end_turn")
    monkeypatch.setattr(rules.dice, "roll_dice", lambda *_: pytest.fail("rerolled"))
    result = decisions.answer(
        room,
        "host",
        dict(
            window_id=window["id"],
            expected_revision=room["revision"],
            control_version=c.get("control_version", 0),
            choice="accept",
        ),
    )
    assert result["success"] and room["combat"]["budgets"][c["id"]]["reaction"] == 0
    assert not decisions.pending(room)


def test_window_decline_and_control_handoff_revalidate(fixture, monkeypatch):
    room, c, install = fixture
    install(
        definition(
            [
                dict(
                    id="replace",
                    type="replace_roll",
                    roll_reference=ref("event.roll.handle"),
                    replacement=const(20),
                    use="new",
                )
            ],
            costs=[dict(id="reaction", kind="reaction", amount=const(1))],
            trigger=dict(
                id="use",
                event="save_failed",
                phase="after",
                optional=True,
                window="reaction",
            ),
        )
    )
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [2] * n)
    command(room, c, "check", ability="wis", kind="save", dc=15)
    w = decisions.public(room, "host")[0]
    c["owner"] = "new-owner"
    c["control_version"] = 1
    assert not decisions.public(room, "host")[0]["can_answer"]
    with pytest.raises(PermissionError):
        decisions.answer(
            room,
            "host",
            dict(
                window_id=w["id"],
                expected_revision=room["revision"],
                control_version=0,
                choice="accept",
            ),
        )
    result = decisions.answer(
        room,
        "new-owner",
        dict(
            window_id=w["id"],
            expected_revision=room["revision"],
            control_version=1,
            choice="decline",
        ),
    )
    assert not result["success"] and room["combat"]["budgets"][c["id"]]["reaction"] == 1


def test_concentration_ends_just_the_linked_summons(fixture):
    room, c, install = fixture
    install(
        definition(
            [
                dict(
                    id="spawn",
                    type="spawn_entity",
                    spec_id="test.summon",
                    template_id="test.beast",
                    point_parameter="point",
                )
            ],
            parameters=[dict(id="point", kind="point", label="落点")],
        ),
        [
            summon_spec(
                duration=dict(kind="seconds", amount=const(60), concentration=True)
            )
        ],
    )
    use(room, c, [position(room)])
    assert entities.entities(room) and c["dnd"]["concentration"]
    dnd.drop_concentration(room, c)
    assert not entities.entities(room)


def test_spawn_range_is_revalidated_and_never_spends_on_error(fixture):
    room, c, install = fixture
    install(
        definition(
            [
                dict(
                    id="spawn",
                    type="spawn_entity",
                    spec_id="test.summon",
                    template_id="test.beast",
                    point_parameter="point",
                )
            ],
            parameters=[dict(id="point", kind="point", label="落点")],
            costs=[dict(id="action", kind="action", amount=const(1))],
        ),
        [summon_spec(placement_range_ft=const(5))],
    )
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="范围"):
        use(room, c, [position(room, 5, 3)])
    assert room == before


def test_equipment_choice_resumes_after_disk_roundtrip(fixture):
    room, c, install = fixture
    install(
        definition(
            [
                dict(
                    id="form",
                    type="transform",
                    spec_id="test.form",
                    template_id="test.beast",
                )
            ]
        ),
        [form_spec(equipment="merge_drop_or_wear_choice")],
    )
    original = copy.deepcopy(c["dnd"]["abilities"])
    assert use(room, c)["waiting_for_rule_decision"]
    assert c["dnd"]["abilities"] == original and not c["dnd"].get("rule_form")
    # Equivalent to reloading the SQLite JSON in a new process; pin comes from disk.
    saved = json.loads(json.dumps(room))
    w = decisions.public(saved, "host")[0]
    result = decisions.answer(
        saved,
        "host",
        dict(
            window_id=w["id"],
            expected_revision=saved["revision"],
            control_version=0,
            choice="merge",
        ),
    )
    assert not decisions.pending(saved)
    assert saved["characters"][0]["dnd"]["rule_form"]["equipment"] == "merge"


def test_import_retains_live_entities_and_form_without_executable_pending(fixture):
    from app.restore import restore_bundle

    room, c, install = fixture
    install(
        definition(
            [
                dict(
                    id="spawn",
                    type="spawn_entity",
                    spec_id="test.summon",
                    template_id="test.beast",
                    point_parameter="point",
                )
            ],
            parameters=[dict(id="point", kind="point", label="落点")],
        ),
        [summon_spec()],
    )
    use(room, c, [position(room)])
    room.update(format="ai-gm-web-0.1", premise="机制存档", round=1)
    restored = restore_bundle(room, "新副本", "new-host", "demo")
    unit = entities.entities(restored)[0]
    assert unit["id"] in restored["combat"]["order"]
    assert unit["owner"] == "new-host"
    assert dnd.actor(restored, unit["id"])["name"] == "机制测试生物"


def test_declared_optional_ability_cost_is_only_committed_when_accepted(fixture):
    room, c, install = fixture
    install(
        definition(
            [dict(id="hp", type="temporary_hp", subject="actor", amount=const(3))],
            costs=[dict(id="bonus", kind="bonus", amount=const(1))],
            trigger=dict(
                id="use", event="activate", optional=True, window="controller_choice"
            ),
        )
    )
    assert use(room, c)["waiting_for_rule_decision"]
    assert room["combat"]["budgets"][c["id"]]["bonus"] == 1
    w = decisions.public(room, "host")[0]
    decisions.answer(
        room,
        "host",
        dict(
            window_id=w["id"],
            expected_revision=room["revision"],
            control_version=0,
            choice="decline",
        ),
    )
    assert c["dnd"]["temp_hp"] == 0 and room["combat"]["budgets"][c["id"]]["bonus"] == 1


def test_public_view_never_leaks_pending_command_or_saved_rolls(fixture, monkeypatch):
    from app.store import public_room

    room, c, install = fixture
    room.update(members=["host", "observer"], gm_notes="", read={}, recaps={})
    install(
        definition(
            [
                dict(
                    id="replace",
                    type="replace_roll",
                    roll_reference=ref("event.roll.handle"),
                    replacement=const(20),
                    use="new",
                )
            ],
            trigger=dict(
                id="use",
                event="check_declared",
                phase="before",
                optional=True,
                window="interrupt",
                information="before_roll",
            ),
        )
    )
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda *_: pytest.fail("roll before decision")
    )
    command(room, c, "check", kind="save", ability="wis", dc=15)
    own = public_room(room, "host")
    other = public_room(room, "observer")
    assert "rule_runtime" not in own and "rule_runtime" not in other
    assert own["rule_windows"][0]["visible"] == {}
    assert not other["rule_windows"][0]["can_answer"]
    assert "choices" not in other["rule_windows"][0]


def test_two_controllers_answer_in_sequence_without_duplicate_roll(
    fixture, monkeypatch
):
    from app.main import character

    room, c, install = fixture
    other = character("第二控制者", "战士", "other", "demo", "human")
    dnd.initialize(other)
    room["characters"].append(other)
    room["combat"]["order"].append(other["id"])
    room["combat"]["positions"][other["id"]] = dict(x=3, y=3)
    room["combat"]["budgets"][other["id"]] = dnd.budget(other)
    install(
        definition(
            [
                dict(
                    id="replace",
                    type="replace_roll",
                    roll_reference=ref("event.roll.handle"),
                    replacement=const(20),
                    use="new",
                )
            ],
            trigger=dict(
                id="use",
                event="save_failed",
                phase="after",
                subject="any",
                optional=True,
                window="reaction",
            ),
        )
    )
    calls = []
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda n, s: calls.append(s) or [2] * n
    )
    command(room, c, "check", kind="save", ability="wis", dc=15)
    answered = []
    while decisions.pending(room):
        assert len(answered) < 3
        w = decisions.pending(room)["window"]
        holder = dnd.actor(room, w["actor_id"])
        answered.append(holder["id"])
        decisions.answer(
            room,
            holder["owner"],
            dict(
                window_id=w["id"],
                expected_revision=room["revision"],
                control_version=holder.get("control_version", 0),
                choice="decline",
            ),
        )
    assert len(set(answered)) == 2 and calls == [20]


def test_expiring_current_summon_does_not_skip_the_next_actor(fixture):
    room, c, install = fixture
    install(
        definition(
            [
                dict(
                    id="spawn",
                    type="spawn_entity",
                    spec_id="test.summon",
                    template_id="test.beast",
                    point_parameter="point",
                )
            ],
            parameters=[dict(id="point", kind="point", label="落点")],
        ),
        [
            summon_spec(
                duration=dict(kind="rounds", amount=const(1), tick="owner_turn_end")
            )
        ],
    )
    use(room, c, [position(room)])
    summon = entities.entities(room)[0]
    # A duration owned by the summoner expires on that owner's end, not this unit.
    room["combat"]["serial"] += 1
    before = tactical.current(room)
    runtime.on_turn(room, "turn_end", c["id"])
    assert not entities.entities(room) and tactical.current(room) == before


def test_explicit_window_resumes_only_selected_program_and_decline_is_free(fixture):
    room, c, install = fixture
    doc = definition(
        [
            dict(
                id="offer",
                type="open_window",
                spec_id="test.window",
                event_reference=ref("event.id"),
            )
        ]
    )
    doc["programs"].append(
        dict(
            id="resume",
            trigger="use",
            target=dict(entity="self"),
            costs=[dict(id="reaction", kind="reaction", amount=const(1))],
            steps=[
                dict(
                    id="choice",
                    type="branch",
                    condition=ref("event.window.accepted"),
                    then=[
                        dict(
                            id="temp",
                            type="temporary_hp",
                            subject="actor",
                            amount=const(4),
                        )
                    ],
                    otherwise=[dict(id="no", type="complete", outcome="declined")],
                )
            ],
        )
    )
    mechanic = dict(
        id="test.window",
        kind="decision_windows",
        applies_to=["test.mechanism"],
        authority="owner",
        information="before_roll",
        ordering="priority_then_active_controller",
        resolution="last_in_first_out",
        choices=["use", "decline"],
        decline="decline",
        resume_program="resume",
    )
    context = [
        dict(path=ref("event.id"), value_type="event_id", visibility="public"),
        dict(
            path=ref("event.window.accepted"), value_type="boolean", visibility="owner"
        ),
    ]
    install(doc, [mechanic], context)
    assert use(room, c)["waiting_for_rule_decision"]
    assert c["dnd"]["temp_hp"] == 0
    w = decisions.public(room, "host")[0]
    decisions.answer(
        room,
        "host",
        dict(
            window_id=w["id"],
            expected_revision=room["revision"],
            control_version=0,
            choice="decline",
        ),
    )
    assert (
        c["dnd"]["temp_hp"] == 0 and room["combat"]["budgets"][c["id"]]["reaction"] == 1
    )


def test_http_window_permissions_idempotency_and_full_command_resumption(
    fixture, tmp_path, monkeypatch
):
    from fastapi.testclient import TestClient
    from app.main import create_app

    room, c, install = fixture
    install(
        definition(
            [
                dict(
                    id="replace",
                    type="replace_roll",
                    roll_reference=ref("event.roll.handle"),
                    replacement=const(6),
                    use="new",
                )
            ],
            costs=[dict(id="reaction", kind="reaction", amount=const(1))],
            trigger=dict(
                id="use",
                event="roll_declared",
                phase="before",
                optional=True,
                window="reaction",
            ),
        )
    )
    app = create_app(tmp_path / "app", battle_lab=True)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda _: None)
    with TestClient(app) as host, TestClient(app) as observer:
        host.post(
            "/api/auth/register",
            json=dict(username="lifecycle-host", password="strong-password"),
        )
        observer.post(
            "/api/auth/register",
            json=dict(username="lifecycle-other", password="strong-password"),
        )
        member = host.get("/api/bootstrap").json()["member_id"]
        other = observer.get("/api/bootstrap").json()["member_id"]
        room = host.post("/api/rooms", json=dict(name="窗口端到端测试")).json()
        rid = room["id"]
        path = "/api/rooms/" + rid
        with app.state.store.edit(rid) as live:
            c = live["characters"][0]
            c["role"] = "战士"
            c.pop("dnd")
            dnd.initialize(c)
            c["hp"] = 1
            live["members"].append(other)
        assert host.post(path + "/battle/example").status_code == 200
        with app.state.store.edit(rid) as live:
            cid = live["characters"][0]["id"]
            live["combat"]["index"] = live["combat"]["order"].index(cid)
        live = app.state.store.get("rooms", rid)
        c = live["characters"][0]
        payload = dict(
            request_id="initial-rule-001",
            command=dict(
                op="rule",
                actor_id=cid,
                turn_id=tactical.turn_id(live),
                intent=intent(live, c),
            ),
        )
        response = host.post(path + "/dnd/command", json=payload)
        assert response.status_code == 200, response.text
        assert response.json()["waiting_for_rule_decision"]
        assert host.post(path + "/dnd/command", json=payload).status_code == 200
        assert (
            host.post(
                path + "/inventory/command",
                json=dict(
                    request_id="blocked-operation",
                    command=dict(op="split_item", actor_id=cid),
                ),
            ).status_code
            == 409
        )
        view = host.get(path + "/battle/view").json()
        w = view["rule_windows"][0]
        assert view["characters"][0]["hp"] == 1 and "rule_runtime" not in view
        answer = dict(
            request_id="answer-window-001",
            window_id=w["id"],
            expected_revision=view["revision"],
            control_version=w["control_version"],
            choice="accept",
        )
        assert observer.post(path + "/rules/decision", json=answer).status_code == 403
        result = host.post(path + "/rules/decision", json=answer)
        assert result.status_code == 200, result.text
        assert host.post(path + "/rules/decision", json=answer).json() == result.json()
        assert host.post(path + "/dnd/command", json=payload).json() == result.json()
        final = app.state.store.get("rooms", rid)
        assert not decisions.pending(final)
        assert final["characters"][0]["hp"] == 7
        assert (
            final["combat"]["budgets"][cid]["bonus"] == 0
            and final["combat"]["budgets"][cid]["reaction"] == 0
        )
        assert final["characters"][0]["dnd"]["resources"]["second_wind"] == 1


def test_ai_window_uses_structured_model_choice_without_advancing_human(
    fixture, tmp_path, monkeypatch
):
    import asyncio
    from app.store import Store
    from app.battle_director import BattleDirector
    from app import models

    room, c, install = fixture
    c["mode"] = "ai"
    c["profile_id"] = "fake"
    install(
        definition(
            [dict(id="temp", type="temporary_hp", subject="actor", amount=const(4))],
            trigger=dict(
                id="use", event="activate", optional=True, window="controller_choice"
            ),
        )
    )
    use(room, c)
    store = Store(tmp_path / "ai.sqlite3")
    store.put("rooms", room)
    store.put("profiles", dict(id="fake", model="synthetic", demo=False))

    async def complete(profile, messages, tools):
        assert tools[0]["function"]["name"] == "choose_rule"
        return dict(
            tool_calls=[
                dict(
                    function=dict(
                        name="choose_rule",
                        arguments=json.dumps(dict(choice="accept", selections=[])),
                    )
                )
            ]
        )

    monkeypatch.setattr(models, "complete", complete)
    assert asyncio.run(BattleDirector(store).ai_rule_decision(room["id"], room))
    final = store.get("rooms", room["id"])
    assert (
        not decisions.pending(final) and final["characters"][0]["dnd"]["temp_hp"] == 4
    )
    assert not final["busy"]
