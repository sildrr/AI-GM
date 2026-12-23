"""Offline staging fixture, never alters a campaign or calls a model."""

from copy import deepcopy
from pathlib import Path
import json
from app import battlefield, theater
from app.combat_v2.interface import stair_edges
from .replay import render

HERE = Path(__file__).parent


def frames():
    terrain = battlefield.validate(json.loads((HERE / "treehouse.json").read_text()))
    terrain["stair_edges"] = stair_edges(terrain)
    cast = dict(deepseek="fighter", claude="cleric", gemini="wizard", gpt="rogue")
    party = [
        dict(id=k, companion_id=k, name=theater.PLAYERS[k]["name"], sheet=dict(class_id=v), hp=32, max_hp=32)
        for k, v in cast.items()
    ]
    units = {}

    def unit(key, name, x, y):
        units[key] = dict(
            id=key,
            name=name,
            location=dict(x=x, y=y),
            side="party" if key in cast else "enemy",
            hp=32,
            max_hp=32,
        )

    for c, (x, y) in zip(party, [(2, 5), (1, 7), (4, 7), (1, 2)]):
        unit(c["id"], c["name"], x, y)
    unit("mage", "诺克", 12, 1)
    unit("ape", "猿猴守卫", 7, 2)
    unit("ram", "白羊", 3, 1)
    units["ram"]["side"] = "party"
    unit("dragon", "床龙", 10, 3)
    state = dict(
        id="showcase",
        terrain=terrain,
        creatures=units,
        objects={},
        zones={},
        cells=[],
        round=1,
        order=list(units),
        turn_index=0,
    )
    rows = []

    def capture(actor, events, story=None):
        rev = len(rows) + 1
        rows.append(
            dict(
                version=1,
                sample=True,
                scene=1,
                party=party,
                revision=rev,
                cast={k: k for k in cast},
                events=(
                    [dict(kind="narration", actor="DM", text=story)] if story else []
                ),
                battle=dict(
                    active=True,
                    state=deepcopy(state),
                    actor=actor,
                    revision=rev,
                    events=events,
                ),
            )
        )

    capture(None, [], "演出样例 · 树屋平台与林下小径。")
    moves = []
    for x, y in [(2, 4), (2, 3), (3, 3)]:
        hero = units["deepseek"]
        step = dict(x=x, y=y)
        moves.append(
            dict(
                kind="move",
                actor="deepseek",
                actor_id="deepseek",
                origin=hero["location"],
                location=step,
                cost=5,
            )
        )
        hero["location"] = step
    capture("deepseek", moves)
    units["ape"]["hp"] = 14
    capture(
        "gemini",
        [
            dict(
                kind="area",
                actor_id="gemini",
                cells=[dict(x=i, y=2) for i in range(6, 9)],
            ),
            dict(kind="save", actor_id="gemini", target="ape", total=9, success=False),
            dict(
                kind="damage",
                actor_id="gemini",
                target="ape",
                amount=18,
                damage_type="fire",
            ),
        ],
    )
    units["mage"]["name"] = "变形失控的肉团"
    capture("mage", [], "演出样例 · 魔法失控，诺克化成了肉团。")
    return rows


if __name__ == "__main__":
    target = HERE.parents[1] / ".runtime/treehouse.html"
    target.parent.mkdir(exist_ok=True)
    target.write_text(render(frames()), encoding="utf8")
    print(target)
