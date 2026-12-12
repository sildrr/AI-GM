"""Shared public artwork metadata for D&D and CoC. Never infer clues from the journal."""
from hashlib import sha256
import json
from typing import Literal

from pydantic import Field

from . import world_clock
from .rule_contract import Contract


class Visual(Contract):
    visual_description: str = Field(default="", max_length=800, description="全队可见的环境布局、材质、光源及关键物件，不含人物或秘密")
    time_of_day: Literal["", "dawn", "morning", "noon", "afternoon", "dusk", "night", "indoor"] = ""
    weather: str = Field(default="", max_length=60, description="可见天气，沿用稳定短词，如 clear、cloudy、rain、fog、snow")
    redraw: bool = Field(default=False, description="仅同一场景发生重大可见变化时强制重绘一次")


GUIDANCE = """
登记场景时一起填写 visual_description（简短描述前中远景、光源、建筑和可见物件，只写全队已知事实，不写人物、未发现的线索、伏兵、暗门或主持资料），time_of_day（按到达时的世界时间选 dawn/morning/noon/afternoon/dusk/night，地下等不受天光影响用 indoor），天气可见时填 weather（如 clear/cloudy/rain/fog/snow，保持用词一致）。
同一地点昼夜或天气明显改变、影响画面时也更新场景，沿用原地点名及布局。首次到达、正常转场、天气时段变化和重访都省略 redraw。仅坍塌、失火等使同一地点画面过时的重大变化才提交一次 redraw=true，并描述变化后的全景。普通交谈、行动、时间微调和描述润色不要重复登记。画面字段不改变游戏时间。"""


def period(room):
    hour = int(world_clock.view(room)["time"][:2])
    return ("night" if hour < 5 else "dawn" if hour < 7 else "morning" if hour < 12
            else "noon" if hour < 13 else "afternoon" if hour < 18 else "dusk" if hour < 20 else "night")


def location_id(location):
    # Structural changes invalidate older lighting/weather variants at this site.
    identity = [location["location"], location["plane"]]
    return sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


def register(room, command, plane):
    name = command.location.strip()
    if not name:
        raise ValueError("需要提供公开地点")
    location = {"location": name, "plane": plane}
    old = room.get("scene_visual", {}) if room.get("story_location") == location else {}
    visual = dict(old)
    for key in ("visual_description", "time_of_day", "weather"):
        if key in command.model_fields_set:
            visual[key] = getattr(command, key).strip()
    if visual.get("weather"):
        visual["weather"] = visual["weather"].casefold()
    if visual.get("time_of_day") == "indoor":
        visual.pop("weather", None)
    if not visual.get("time_of_day") and (visual.get("visual_description") or visual.get("weather")):
        visual["time_of_day"] = period(room)
    visual = {key: value for key, value in visual.items() if value}
    room["story_location"] = location
    if visual:
        room["scene_visual"] = visual
    else:
        room.pop("scene_visual", None)
    if command.redraw:
        versions = room.setdefault("scene_redraws", {})
        key = location_id(location)
        versions[key] = versions.get(key, 0) + 1
    return location


def restore(fresh, original):
    # Imported saves have a different room-scoped image directory.
    if fresh.get("story_location") and original.get("scene_visual"):
        fresh["scene_visual"] = Visual.model_validate(original["scene_visual"]).model_dump(
            exclude={"redraw"}, exclude_defaults=True
        )
