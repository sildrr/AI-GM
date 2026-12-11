"""Project the rules' elapsed clock onto a campaign's day and local time."""

import re

DAY_SECONDS = 24 * 3600
DEFAULT_OFFSET = 8 * 3600
MAX_DAY = 1_000_000


def supported(room):
    return room.get("ruleset") != "freeform"


def elapsed_seconds(room):
    return round(room.get("elapsed_hours", 0) * 3600)


def view(room):
    if not supported(room):
        return None
    whole_days, seconds_today = divmod(elapsed_seconds(room) + room.get("world_clock_offset", DEFAULT_OFFSET), DAY_SECONDS)
    hour, minute = divmod(seconds_today // 60, 60)
    time = f"{hour:02d}:{minute:02d}"
    period = ("凌晨" if hour < 6 else "上午" if hour < 12 else "中午" if hour < 13
              else "下午" if hour < 18 else "晚上")
    day = whole_days + 1
    return dict(day=day, time=time, period=period, label=f"第 {day} 天 {period} {time}")


def calibrate(room, day, time):
    if not supported(room):
        raise ValueError("当前战役没有世界时钟")
    if not 1 <= day <= MAX_DAY or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", time):
        raise ValueError("请填写有效的游戏天数和 24 小时时刻")
    hour, minute = map(int, time.split(":"))
    room["world_clock_offset"] = (day - 1) * DAY_SECONDS + hour * 3600 + minute * 60 - elapsed_seconds(room)
