"""Create one new main-app playtest; reruns never reset an existing campaign."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.store import Store
from app.playtest_scenarios import (
    ITEMS_NAME,
    ITEMS_REVISION,
    ITEMS_SCENARIO,
    build_items_playtest,
    export_items_playtest,
    extend_items_playtest,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--data-dir", default=str(Path(__file__).resolve().parents[1] / ".runtime")
    )
    parser.add_argument("--owner")
    parser.add_argument("--profile")
    parser.add_argument("--new-copy", action="store_true")
    parser.add_argument(
        "--extend-existing",
        action="store_true",
        help="只向已有测试追加新验收，不重置进度",
    )
    parser.add_argument(
        "--export",
        default=str(
            Path(__file__).resolve().parents[1] / "docs/examples/items-playtest.json"
        ),
    )
    args = parser.parse_args()
    if args.new_copy and args.extend_existing:
        raise SystemExit("--new-copy与--extend-existing不能同时使用")
    store = Store(Path(args.data_dir) / "game.sqlite3")
    with store.connect() as db:
        owner = (
            args.owner
            or db.execute("select value from metadata where key='owner'").fetchone()[0]
        )
        account = db.execute(
            "select username from accounts where member=?", (owner,)
        ).fetchone()
        if not account:
            raise SystemExit("主持者账号不存在，请先注册或指定--owner")
    rooms = store.all("rooms")
    profiles = {p["id"]: p for p in store.all("profiles")}
    existing = [
        r
        for r in rooms
        if r.get("playtest_scenario") == ITEMS_SCENARIO and r["host"] == owner
    ]
    if existing and args.extend_existing:
        selected = existing[-1]
        with store.connect() as db:
            before = {
                rid: hashlib.sha256(raw.encode()).hexdigest()
                for rid, raw in db.execute(
                    "select id,data from rooms where id != ?", (selected["id"],)
                )
            }
        changed = False
        if selected.get("items_playtest_revision", 1) < ITEMS_REVISION:
            with store.edit(selected["id"]) as live:
                changed = extend_items_playtest(live)
        with store.connect() as db:
            after = {
                rid: hashlib.sha256(raw.encode()).hexdigest()
                for rid, raw in db.execute(
                    "select id,data from rooms where id != ?", (selected["id"],)
                )
            }
            assert before == after
        # Always export an unplayed baseline, never the spent live campaign.
        template = build_items_playtest(owner, selected["dm_profile"])
        output = Path(args.export)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(export_items_playtest(template), ensure_ascii=False, indent=2)
            + "\n"
        )
        print(
            json.dumps(
                dict(
                    extended=changed,
                    campaign=selected["name"],
                    room_id=selected["id"],
                    message=(
                        "已追加验收，现有资源与历史奖励保留"
                        if changed
                        else "验收已存在，未改动进度"
                    ),
                    template=str(output),
                    existing_campaigns_unchanged=len(before),
                ),
                ensure_ascii=False,
            )
        )
        return
    if existing and not args.new_copy:
        print(
            json.dumps(
                dict(
                    created=False,
                    campaign=existing[-1]["name"],
                    room_id=existing[-1]["id"],
                    message="已存在；未重置进度。需要新副本时使用--new-copy或导入初始模板。",
                ),
                ensure_ascii=False,
            )
        )
        return
    candidates = [r["dm_profile"] for r in reversed(rooms) if r["host"] == owner]
    candidates += [p["id"] for p in profiles.values()]
    profile = args.profile or next(
        (
            key
            for key in candidates
            if key in profiles
            and not profiles[key].get("demo")
            and profiles[key].get("tools", True)
        ),
        None,
    )
    if (
        profile not in profiles
        or profiles[profile].get("demo")
        or not profiles[profile].get("tools", True)
    ):
        raise SystemExit("实测战役需要已配置并开启工具调用的真实模型")
    name = ITEMS_NAME + (f" · 副本{len(existing)+1}" if existing else "")
    room = build_items_playtest(owner, profile, name)
    # Preserve every existing row exactly; INSERT must never overwrite a room.
    with store.connect() as db:
        before = {
            rid: hashlib.sha256(raw.encode()).hexdigest()
            for rid, raw in db.execute("select id,data from rooms")
        }
        db.execute(
            "insert into rooms(id,data) values (?,?)",
            (room["id"], json.dumps(room, ensure_ascii=False)),
        )
        after = {
            rid: hashlib.sha256(raw.encode()).hexdigest()
            for rid, raw in db.execute(
                "select id,data from rooms where id != ?", (room["id"],)
            )
        }
        assert before == after
    output = Path(args.export)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(export_items_playtest(room), ensure_ascii=False, indent=2) + "\n"
    )
    print(
        json.dumps(
            dict(
                created=True,
                campaign=room["name"],
                room_id=room["id"],
                owner_username=account[0],
                model=profiles[profile].get("name", profile),
                existing_campaigns_unchanged=len(before),
                template=str(output),
            ),
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
