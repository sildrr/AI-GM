"""Source-owned EK spell choices; spell effects remain shared wizard templates."""

import copy


def eligible(c):
    s = c["dnd"]
    return (s["class_id"] == "fighter" and s.get("subclass") == "eldritch-knight"
            and s["level"] >= 3)


def policy():
    from .rule_runtime import library

    lib = library()
    d = lib.definitions["feature.eldritch_knight_spellcasting"]
    return next(lib.mechanics[k].spellcasting for k in d.mechanic_ids
                if lib.mechanics[k].kind == "eldritch_knight")


def pools(level, spec=None):
    row = (spec or policy()).progression[level - 1]
    return {str(i + 1): dict(max=n, remaining=n) for i, n in enumerate(row.slots) if n}


def sync(c, spec=None):
    """Called on an actual passive grant, never during a read or map preview."""
    if not eligible(c):
        return
    from . import dnd2024 as dnd

    s = c["dnd"]
    old = s["slots"]
    s["slots"] = pools(s["level"], spec)
    for rank, value in s["slots"].items():
        spent = old.get(rank, {}).get("max", 0) - old.get(rank, {}).get("remaining", 0)
        value["remaining"] = max(0, value["max"] - spent)
    s["spellcasting"] = (spec or policy()).ability
    dnd.refresh(c)


def options(level):
    from . import dnd_catalog as cat
    from .rule_runtime import library

    lib = library()
    maximum = max((int(k) for k in pools(level)), default=0)
    out = []
    for entry in cat.spells():
        identifier = lib.alias("cast", entry["id"])
        definition = lib.definitions.get(identifier)
        verified = ("wizard" in definition.classes if definition else False) or (
            entry.get("classes_verified") and "wizard" in entry.get("classes", []))
        if verified and entry["level"] <= maximum:
            out.append(dict(id=entry["id"], name=entry.get("name_zh") or entry["name"],
                            level=entry["level"], execution_ready=bool(
                                definition and lib.status[identifier]["execution_ready"])))
    return out


def selection_state(c):
    if not eligible(c):
        return None
    s = c["dnd"]
    old = s.get("eldritch_spellcasting")
    # Resolve each skipped fighter level separately; replacements cannot be banked.
    level = min(old["level"] + 1, s["level"]) if old else s["level"]
    row = policy().progression[level - 1]
    return dict(level=level, completed=bool(old and old["level"] == s["level"]),
                cantrip_limit=row.cantrips, prepared_limit=row.prepared,
                cantrips=copy.deepcopy(old["cantrips"] if old else []),
                prepared=copy.deepcopy(old["prepared"] if old else []),
                can_replace=bool(old and old["level"] < s["level"]), options=options(level))


def requirements(c):
    if not eligible(c):
        return []
    old = c["dnd"].get("eldritch_spellcasting")
    if old and old["level"] == c["dnd"]["level"]:
        return []
    return [dict(id="eldritch-spellcasting", kind="eldritch_spellcasting", level=c["dnd"]["level"],
                 label="奥法骑士：法师法术选择")]


def check_list(values, count, rank, available):
    if (not isinstance(values, list) or len(values) != count
            or any(not isinstance(k, str) for k in values) or len(set(values)) != len(values)):
        raise ValueError("必须选满对应数量的法术，且不能重复")
    if any(k not in available or (available[k]["level"] == 0) != (rank == 0) for k in values):
        raise ValueError("只能选择当前等级允许的已核验法师法术")


def select_training(room, c, command):
    from . import dnd2024 as dnd
    from .store import emit

    if dnd.active(room) or not eligible(c):
        raise ValueError("只能在战斗外为奥法骑士选择法术")
    state = selection_state(c)
    if state["completed"]:
        raise ValueError("本级法术选择已完成；下次战士升级时才可替换")
    available = {e["id"]: e for e in state["options"]}
    cantrips, prepared = command.get("cantrips"), command.get("spells")
    check_list(cantrips, state["cantrip_limit"], 0, available)
    check_list(prepared, state["prepared_limit"], 1, available)
    s = c["dnd"]
    old = s.get("eldritch_spellcasting")
    if old:
        spec = policy()
        if (len(set(old["cantrips"]) - set(cantrips)) > spec.cantrip_replacements_per_level
                or len(set(old["prepared"]) - set(prepared)) > spec.prepared_replacements_per_level):
            raise ValueError("每次战士升级最多替换一道戏法和一道准备法术")
    owned = set(old["cantrips"] + old["prepared"]) if old else set()
    external = list(dict.fromkeys((old.get("external", []) if old else [])
                                 + [key for key in s["prepared"] if key not in owned]))
    merged = list(dict.fromkeys(external + cantrips + prepared))
    if len(merged) > 50:
        raise ValueError("准备列表已达上限")
    # Validation above is pure; a rejected proposal leaves every resource untouched.
    s["eldritch_spellcasting"] = dict(level=state["level"], cantrips=list(cantrips),
                                    prepared=list(prepared), external=external)
    s["prepared"] = merged
    sync(c)
    emit(room, "rule_choice", c["name"] + f" 完成{state['level']}级奥法骑士法术选择", character_id=c["id"])
    return selection_state(c)


def validate(c):
    value = c["dnd"].get("eldritch_spellcasting")
    if value is None:
        return  # Legacy characters may complete their source-owned choices later.
    if (not eligible(c) or not isinstance(value, dict)
            or set(value) != {"level", "cantrips", "prepared", "external"}
            or type(value.get("level")) is not int or not 3 <= value["level"] <= c["dnd"]["level"]):
        raise ValueError("奥法骑士施法成长记录无效")
    row = policy().progression[value["level"] - 1]
    available = {e["id"]: e for e in options(value["level"])}
    check_list(value["cantrips"], row.cantrips, 0, available)
    check_list(value["prepared"], row.prepared, 1, available)
    from . import dnd_catalog as cat

    external = value["external"]
    if (not isinstance(external, list) or len(external) > 50
            or any(not isinstance(k, str) or k not in {e["id"] for e in cat.spells()} for k in external)
            or len(set(external)) != len(external)):
        raise ValueError("额外来源法术记录无效")
    if not set(value["cantrips"] + value["prepared"] + external) <= set(c["dnd"]["prepared"]):
        raise ValueError("奥法骑士施法记录与准备列表不一致")
