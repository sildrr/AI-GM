"""Record narrative illusions and project real objects into encounter geometry."""

import math
from typing import Literal

from pydantic import Field

from .rule_contract import Contract

REALITY = "wizard.illusionist.illusory_reality"
MINOR = "minor-illusion"
VISUAL_SPELLS = {"silent-image": 600, "major-image": 600}
SECONDS_PER_ROUND = 6


class Image(Contract):
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["barrier", "bridge", "passage"]


class Placement(Contract):
    ref: str = Field(min_length=1, max_length=100)
    cells: list[dict[str, int]] = Field(min_length=1, max_length=12)


def seconds(room):
    return round(room.get("elapsed_hours", 0) * 3600, 6)


def scene_key(room):
    scene = room.get("story_location") or {}
    return {"location": scene.get("location"), "plane": scene.get("plane")}


def in_scene(room, row):
    return "scene" not in row or row["scene"] == scene_key(room)


def active_images(room):
    now = seconds(room)
    return [
        row
        for row in room.get("story_illusions", {}).values()
        if row["image_until"] > now and in_scene(room, row)
    ]


def available_images(room, actor_id):
    return [
        row
        for row in active_images(room)
        if row["actor_id"] == actor_id and not row.get("real_until")
    ]


def active_entities(room):
    now = seconds(room)
    return [
        {**row, "remaining_seconds": round(row["real_until"] - now, 6)}
        for row in room.get("story_illusions", {}).values()
        if row.get("real_until", 0) > now and in_scene(room, row)
    ]


def choice(room, actor_id, ref):
    row = next(
        (row for row in available_images(room, actor_id) if row["id"] == ref), None
    )
    if row is None:
        raise ValueError("请选择你仍在维持、以法术位施展的物件幻象")
    return row


def end_images(room, actor_id):
    now = seconds(room)
    for row in room.get("story_illusions", {}).values():
        if row["actor_id"] == actor_id:
            row["image_until"] = min(now, row["image_until"])


def rounds_left(remaining_seconds):
    return math.ceil(max(0, remaining_seconds) / SECONDS_PER_ROUND)


def record_image(room, job, image):
    ledger = room.setdefault("story_illusions", {})
    now = seconds(room)
    # A realized object keeps its own duration after concentration ends.
    end_images(room, job["actor_id"])
    for key, row in list(ledger.items()):
        if row["image_until"] <= now and row.get("real_until", 0) <= now:
            del ledger[key]
    id = job["id"]
    ledger[id] = dict(
        id=id,
        actor_id=job["actor_id"],
        spell=job["power_id"],
        rank=job["slot"],
        scene=scene_key(room),
        **image.model_dump(),
        image_until=now + VISUAL_SPELLS[job["power_id"]],
    )
    return {"ref": id, **image.model_dump()}


def realize(room, job):
    row = choice(room, job["actor_id"], job["option"])
    row["real_until"] = seconds(room) + 60
    return {key: row[key] for key in ("id", "name", "kind")} | {"duration_seconds": 60}


def layout(room, raw, *, read_cell, neighbors):
    if not isinstance(raw, list) or len(raw) > 16:
        raise ValueError("场景实体站位无效")
    active = {row["id"]: row for row in active_entities(room)}
    seen, occupied, objects = set(), set(), []
    for item in raw:
        placement = Placement.model_validate(item)
        source = active.get(placement.ref)
        if source is None or placement.ref in seen:
            raise ValueError("场景实体不存在、已经过期或重复")
        seen.add(placement.ref)
        cells = [read_cell(point) for point in placement.cells]
        keys = {(point["x"], point["y"]) for point in cells}
        if len(keys) != len(cells) or keys & occupied:
            raise ValueError("场景实体格不能重复或重叠")
        reachable = {(cells[0]["x"], cells[0]["y"])}
        for _ in cells:
            reachable |= {
                (adj["x"], adj["y"])
                for x, y in tuple(reachable)
                for adj in neighbors({"x": x, "y": y})
                if (adj["x"], adj["y"]) in keys
            }
        if reachable != keys:
            raise ValueError("同一实体的格必须相连")
        occupied |= keys
        objects.append(
            dict(
                id=source["id"],
                name=source["name"],
                kind=source["kind"],
                cells=cells,
                expires_at=source["real_until"],
                is_open=True,
                rounds=rounds_left(source["remaining_seconds"]),
            )
        )
    return objects


def battle_map(room, raw, placements):
    from . import battlefield as grid

    if isinstance(raw, dict) and "scene_entities" in raw:
        raise ValueError("请提交scene_placements引用已有实体")
    terrain = grid.validate(raw)
    objects = layout(
        room,
        placements,
        read_cell=lambda point: grid.point(point, terrain),
        neighbors=lambda point: grid.adjacent(terrain, point),
    )
    if objects:
        terrain["scene_entities"] = objects
        return grid.validate(terrain)
    return terrain


def expire_map(room):
    terrain = room["combat"]["map"]
    entities = terrain.get("scene_entities")
    if not entities:
        return
    now = seconds(room)
    terrain["scene_entities"] = [obj for obj in entities if obj["expires_at"] > now]


def restore(fresh, original):
    from math import isfinite

    raw = original.get("story_illusions", {})
    if not isinstance(raw, dict) or len(raw) > 100:
        raise ValueError("叙事幻象存档无效")
    owners = {c["id"] for c in fresh["characters"]}
    for key, row in raw.items():
        if (
            not isinstance(row, dict)
            or key != row.get("id")
            or row.get("actor_id") not in owners
            or row.get("spell") not in VISUAL_SPELLS
            or type(row.get("rank")) is not int
            or not 1 <= row["rank"] <= 9
            or (
                "scene" in row
                and (
                    not isinstance(row["scene"], dict)
                    or set(row["scene"]) != {"location", "plane"}
                    or any(
                        value is not None and not isinstance(value, str)
                        for value in row["scene"].values()
                    )
                )
            )
            or any(
                type(row.get(field, 0)) not in (int, float)
                or not isfinite(row.get(field, 0))
                for field in ("image_until", "real_until")
            )
        ):
            raise ValueError("叙事幻象存档无效")
        Image.model_validate({"name": row.get("name"), "kind": row.get("kind")})
    if raw:
        fresh["story_illusions"] = raw
