import json

from fastapi.testclient import TestClient

from app import models, rules
from app.combat_v2.druid_traits import WILD_SHAPE
from app.main import create_app
from app.playtest_scenarios import build_table_playtest, export_playtest
from app.story_powers import DECISION
from test_accounts import register
from test_main_battle_flow import wait_room
from test_table_play import table, view


def test_sample_import_opens_with_narrative_and_runs_party_recovery(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as host, TestClient(app) as guest:
        register(host, "scenariohost")
        register(guest, "scenarioguest")
        sample = build_table_playtest("template", "demo")
        response = host.post(
            "/api/restore",
            json={
                "name": sample["name"],
                "bundle": export_playtest(sample),
                "dm_profile": "demo",
            },
        )
        assert response.is_success, response.text
        initial = response.json()
        rid = initial["id"]
        assert any(
            e["kind"] == "narration" and "灰马" in e["text"] for e in initial["events"]
        )
        druid, wizard, _ = initial["characters"]
        assert druid["hp"] == 9 and druid["table"]["slots"]["1"]["remaining"] == 2
        assert {"message", "speak-with-animals"} <= {
            x["id"] for x in druid["table"]["spells"] if x["scope"] == "story"
        }
        assert "detect-magic" not in druid["dnd"]["prepared"]
        invitation = host.post(f"/api/rooms/{rid}/invites/{wizard['id']}").json()[
            "code"
        ]
        assert guest.post("/api/join", json={"code": invitation}).is_success
        for index in range(2):
            assert table(host, rid, "rest", f"short-{index}", kind="short").is_success
            pending = view(guest, rid)["table_rest"]["vote"]
            assert pending and not pending["ready"]
            assert table(
                guest,
                rid,
                "rest/vote",
                f"vote-{index}",
                rest_id=pending["id"],
                accept=True,
            ).is_success
            after = view(host, rid)["characters"][0]
            assert after["dnd"]["resources"][WILD_SHAPE] == 2 + index
            if index == 0:
                window = after["table"]["preparation"]
                assert "detect-magic" in {x["id"] for x in window["choices"]}
                assert table(
                    host,
                    rid,
                    "prepare",
                    "detect-magic-prep",
                    actor_id=druid["id"],
                    rest_id=window["rest_id"],
                    spells=["detect-magic"],
                ).is_success
                assert table(
                    host,
                    rid,
                    "recover-slots",
                    "recovery",
                    actor_id=druid["id"],
                    rest_id=window["rest_id"],
                    ranks=[2],
                ).is_success
        assert table(host, rid, "rest", "short-over", kind="short").status_code == 409
        assert table(host, rid, "rest", "long", kind="long").is_success
        pending = view(guest, rid)["table_rest"]["vote"]
        assert table(
            guest, rid, "rest/vote", "long-yes", rest_id=pending["id"], accept=True
        ).is_success
        final = view(host, rid)
        actor = final["characters"][0]
        assert final["table_rest"]["short_left"] == 2 and actor["hp"] == actor["max_hp"]
        assert actor["table"]["slots"]["2"] == {"max": 3, "remaining": 3}


def test_sample_horse_cue_drives_a_server_roll_and_one_slot_spend(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)

    async def complete(profile, messages, tools=None):
        if tools:
            assert "DC 12 的感知（驯兽）检定" in messages[-1]["content"]
            return dict(
                tool_calls=[
                    dict(
                        id="horse",
                        function=dict(
                            name=DECISION,
                            arguments=json.dumps(
                                {
                                    "allowed": True,
                                    "reason": "可交谈，需先安抚灰马",
                                    "checks": [
                                        {
                                            "kind": "check",
                                            "skill": "animal-handling",
                                            "ability": "wis",
                                            "dc": 12,
                                        }
                                    ],
                                }
                            ),
                        ),
                    )
                ]
            )
        result = json.loads(messages[-1]["content"].split("\n本次剧情效果：", 1)[1])[
            "result"
        ]
        assert result["checks"][0]["success"]
        assert "slot" not in result
        return dict(content="灰马记得那人带着铜扣皮包，从后门进了柳林。")

    monkeypatch.setattr(models, "complete", complete)
    monkeypatch.setattr(
        rules, "roll", lambda notation: dict(notation=notation, rolls=[15], total=15)
    )
    app.state.store.put("profiles", dict(id="fake", model="test", tools=True))
    with TestClient(app) as host:
        account = register(host, "scenariohost")
        sample = build_table_playtest(account["id"], "fake")
        app.state.store.put("rooms", sample)
        actor = sample["characters"][0]
        response = table(
            host,
            sample["id"],
            "story-power",
            "horse",
            actor_id=actor["id"],
            version=0,
            kind="spell",
            power_id="speak-with-animals",
            slot=1,
            description="我安抚灰马，再问它伊诺去了哪里。",
        )
        assert response.is_success, response.text
        settled = wait_room(
            app, sample["id"], lambda r: not r["busy"] and "story_power" not in r
        )
        assert settled["characters"][0]["dnd"]["slots"]["1"]["remaining"] == 1
        assert any(
            e["kind"] == "dice" and e["result"]["dc"] == 12 for e in settled["events"]
        )
        assert "铜扣皮包" in settled["events"][-1]["text"]
