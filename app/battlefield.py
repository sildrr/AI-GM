"""Fixed odd-row hex board, independent straight obstacles, authoritative geometry."""

import copy
import heapq
import math

from . import battle_materials

CELL = 5
RADIUS = CELL / math.sqrt(3)
ROW_STEP = CELL * math.sqrt(3) / 2
EPS = 1e-6
DIRECTIONS = ((1, 0), (1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1))


def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label}须为{low}—{high}整数")
    return value


def number(value, low, high, label):
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise ValueError(f"{label}须为{low:g}—{high:g}的有限数值")
    return value


def point(value, terrain):
    if not isinstance(value, dict):
        raise ValueError("需要六边形格坐标{x,y}")
    return dict(
        x=integer(value.get("x"), 0, terrain["width"] - 1, "列x"),
        y=integer(value.get("y"), 0, terrain["height"] - 1, "行y"),
    )


def center(p):
    return dict(
        x=CELL / 2 + CELL * (p["x"] + (p["y"] & 1) / 2), y=RADIUS + ROW_STEP * p["y"]
    )


def extent(terrain):
    return dict(
        width=CELL * terrain["width"] + CELL / 2,
        height=2 * RADIUS + ROW_STEP * (terrain["height"] - 1),
    )


def axial(p):
    return p["x"] - (p["y"] - (p["y"] & 1)) // 2, p["y"]


def offset(q, r):
    return dict(x=q + (r - (r & 1)) // 2, y=r)


def hex_steps(a, b):
    q, r = axial(a)
    Q, R = axial(b)
    return max(abs(q - Q), abs(r - R), abs(q + r - Q - R))


def neighbors(p):
    q, r = axial(p)
    return [offset(q + dq, r + dr) for dq, dr in DIRECTIONS]


def adjacent(terrain, p):
    return [
        n
        for n in neighbors(p)
        if 0 <= n["x"] < terrain["width"] and 0 <= n["y"] < terrain["height"]
    ]


def polygon(p):
    c = center(p)
    return [
        dict(
            x=c["x"] + RADIUS * math.cos(math.radians(-90 + i * 60)),
            y=c["y"] + RADIUS * math.sin(math.radians(-90 + i * 60)),
        )
        for i in range(6)
    ]


def region(terrain, p):
    return next(
        r
        for r in terrain["regions"]
        if any(y == p["y"] and x <= p["x"] < x + n for y, x, n in r["runs"])
    )


def elevation(terrain, p):
    return region(terrain, p)["elevation_ft"]


def validate(raw):
    if not isinstance(raw, dict):
        raise ValueError("战斗需要六边形map对象")
    if "grid_type" in raw:
        raise ValueError("地图固定使用六边形，无需grid_type字段")
    if "boundaries" in raw:
        raise ValueError("旧方格边界已移除，请使用独立obstacles和高度transitions")
    terrain = copy.deepcopy(raw)
    battle_materials.normalize(terrain, "theme", "themes")
    if terrain.get("illumination", "bright") not in ("bright", "dim", "darkness"):
        raise ValueError("地图光照须为bright、dim或darkness")
    if terrain.get("wind", "calm") not in ("calm", "strong"):
        raise ValueError("地图风力须为calm或strong")
    width = integer(terrain.get("width"), 4, 32, "地图列数")
    height = integer(terrain.get("height"), 4, 32, "地图行数")
    if "light_sources" in terrain:
        sources = terrain["light_sources"]
        if not isinstance(sources, list) or len(sources) > 16:
            raise ValueError("最多16个环境光源")
        lights = []
        for source in sources:
            if not isinstance(source, dict):
                raise ValueError("光源须填写格坐标、明亮半径和微光外沿半径")
            location = point(source.get("position"), terrain)
            bright = number(source.get("bright_ft"), 0, 200, "明亮半径")
            dim = number(source.get("dim_ft"), bright, 200, "微光外沿半径")
            if dim == 0:
                raise ValueError("光源半径必须大于0")
            lights.append(dict(position=location, bright_ft=bright, dim_ft=dim))
        terrain["light_sources"] = lights
    if terrain.get("cell_size_ft", CELL) != CELL:
        raise ValueError("相邻六边形格心固定相距5英尺")
    terrain["cell_size_ft"] = CELL
    regions = terrain.get("regions")
    if not isinstance(regions, list) or not 1 <= len(regions) <= 32:
        raise ValueError("需要1—32个地形区域")
    ids = {}
    cells = {}
    for r in regions:
        if (
            not isinstance(r, dict)
            or not isinstance(r.get("id"), str)
            or not 1 <= len(r["id"]) <= 40
            or r["id"] in ids
        ):
            raise ValueError("区域ID无效或重复")
        battle_materials.normalize(r, "material", "floors")
        if "rect" in r:
            raise ValueError("区域使用runs:[行,起始列,格数]，不再使用rect")
        runs = r.get("runs")
        if not isinstance(runs, list) or not 1 <= len(runs) <= 1024:
            raise ValueError("每个区域需要runs行段")
        r["elevation_ft"] = number(r.get("elevation_ft", 0), -50, 100, "区域高度")
        r["name"] = str(r.get("name", r["id"]))[:60]
        for run in runs:
            if not isinstance(run, list) or len(run) != 3:
                raise ValueError("runs条目须为[行y,起始列x,格数]")
            y, x, n = run
            integer(y, 0, height - 1, "行段y")
            integer(x, 0, width - 1, "行段x")
            integer(n, 1, width, "行段格数")
            if x + n > width:
                raise ValueError("区域行段超出地图")
            for col in range(x, x + n):
                if (col, y) in cells:
                    raise ValueError("区域重叠")
                cells[(col, y)] = r["id"]
        ids[r["id"]] = r
    if len(cells) != width * height:
        raise ValueError("区域必须完整覆盖所有六边形格")
    transitions = terrain.get("transitions", [])
    if not isinstance(transitions, list) or len(transitions) > 128:
        raise ValueError("高度过渡定义无效")
    pairs = set()
    for link in transitions:
        pair = link.get("regions") if isinstance(link, dict) else None
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or any(not isinstance(k, str) or k not in ids for k in pair)
            or pair[0] == pair[1]
            or link.get("kind") != "stairs"
        ):
            raise ValueError("高度过渡必须引用两个不同区域并声明kind:stairs")
        key = tuple(sorted(pair))
        if key in pairs:
            raise ValueError("高度过渡重复")
        shared = any(
            cells[(p["x"], p["y"])] == pair[1]
            for (x, y), rid in cells.items()
            if rid == pair[0]
            for p in adjacent(terrain, dict(x=x, y=y))
        )
        if not shared:
            raise ValueError("楼梯区域之间必须有相邻六边形")
        pairs.add(key)
    terrain["transitions"] = transitions
    if "obstacles" not in terrain:
        raise ValueError("六边形地图需要obstacles列表，没有障碍时传空列表")
    obstacles = terrain["obstacles"]
    if not isinstance(obstacles, list) or len(obstacles) > 128:
        raise ValueError("最多128个独立障碍线段")
    span = extent(terrain)
    seen = set()
    for wall in obstacles:
        if (
            not isinstance(wall, dict)
            or not isinstance(wall.get("id"), str)
            or not 1 <= len(wall["id"]) <= 60
            or wall["id"] in seen
        ):
            raise ValueError("障碍ID无效或重复")
        battle_materials.normalize(wall, "material", "walls")
        seen.add(wall["id"])
        kind = wall.get("kind", "wall")
        if kind not in ("wall", "window", "door"):
            raise ValueError("障碍kind仅支持wall/window/door")
        wall["kind"] = kind
        wall["name"] = str(
            wall.get("name", dict(wall="围墙", window="窗／栅栏", door="门")[kind])
        )[:60]
        for key in ("from", "to"):
            if not isinstance(wall.get(key), dict):
                raise ValueError("障碍端点需要英尺坐标{x,y}")
            wall[key] = dict(
                x=number(wall[key].get("x"), 0, span["width"], "障碍x英尺"),
                y=number(wall[key].get("y"), 0, span["height"], "障碍y英尺"),
            )
        if (
            math.hypot(
                wall["from"]["x"] - wall["to"]["x"], wall["from"]["y"] - wall["to"]["y"]
            )
            < EPS
        ):
            raise ValueError("障碍线段不能退化为一个点")
        wall["height_ft"] = number(wall.get("height_ft", 10), 0.1, 200, "障碍高度")
        wall["base_elevation_ft"] = number(
            wall.get("base_elevation_ft", 0), -50, 150, "障碍底部高度"
        )
        for key, default in [
            ("blocks_movement", True),
            ("blocks_vision", kind != "window"),
            ("is_open", False),
            ("locked", False),
        ]:
            wall[key] = wall.get(key, default)
            if type(wall[key]) is not bool:
                raise ValueError("障碍开关和阻挡属性必须为布尔值")
        if (wall["is_open"] or wall["locked"]) and kind != "door":
            raise ValueError("只有门可以设置开关或锁定")
        if wall["is_open"] and wall["locked"]:
            raise ValueError("已锁定的门不能同时处于打开状态")
    raw_voids = terrain.get("blocked_ground", [])
    if not isinstance(raw_voids, list) or len(raw_voids) > width * height:
        raise ValueError("不可通行地格无效")
    if raw_voids:
        voids = [point(item, terrain) for item in raw_voids]
        if len({(item["x"], item["y"]) for item in voids}) != len(voids):
            raise ValueError("不可通行地格重复")
        terrain["blocked_ground"] = voids
    scene = terrain.get("scene_entities", [])
    if not isinstance(scene, list) or len(scene) > 16:
        raise ValueError("战场实体无效")
    for obj in scene:
        if (
            not isinstance(obj, dict) or not isinstance(obj.get("id"), str) or obj["id"] in seen
            or obj.get("kind") not in {"barrier", "bridge", "passage"}
            or type(obj.get("is_open")) is not bool
            or not isinstance(obj.get("name"), str) or len(obj["name"]) > 60
            or not isinstance(obj.get("cells"), list) or not 1 <= len(obj["cells"]) <= 12
            or type(obj.get("expires_at")) not in (int, float) or not math.isfinite(obj["expires_at"])
            or type(obj.get("rounds")) is not int or not 1 <= obj["rounds"] <= 10
        ):
            raise ValueError("战场实体无效")
        seen.add(obj["id"])
        obj["cells"] = [point(item, terrain) for item in obj["cells"]]
    return terrain


def cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def intersection(a, b, c, d):
    """Return the inclusive interval on AB intersecting CD; touching caps block."""
    r = (b["x"] - a["x"], b["y"] - a["y"])
    s = (d["x"] - c["x"], d["y"] - c["y"])
    v = (c["x"] - a["x"], c["y"] - a["y"])
    den = cross(r, s)
    length = r[0] * r[0] + r[1] * r[1]
    if length < EPS * EPS:
        return None
    if abs(den) < EPS:
        if abs(cross(v, r)) > EPS:
            return None
        ts = [
            ((p["x"] - a["x"]) * r[0] + (p["y"] - a["y"]) * r[1]) / length
            for p in (c, d)
        ]
        lo = max(0, min(ts))
        hi = min(1, max(ts))
        return (lo, hi) if lo <= hi + EPS else None
    t = cross(v, s) / den
    u = cross(v, r) / den
    return (
        (max(0, min(1, t)),) * 2
        if -EPS <= t <= 1 + EPS and -EPS <= u <= 1 + EPS
        else None
    )


def effective(wall, kind):
    return wall["blocks_" + kind] and not (wall["kind"] == "door" and wall["is_open"])


def obstacle_blocks(terrain, a, b, za, zb, kind):
    for wall in terrain["obstacles"]:
        if not effective(wall, kind):
            continue
        hit = intersection(a, b, wall["from"], wall["to"])
        if hit is None:
            continue
        heights = [za + (zb - za) * t for t in hit]
        low, high = min(heights), max(heights) + (5 if kind == "movement" else 0)
        bottom = wall["base_elevation_ft"]
        top = bottom + wall["height_ft"]
        if low <= top + EPS and high >= bottom - EPS:
            return True
    return False


def segment_distance(p, a, b):
    dx, dy = b["x"] - a["x"], b["y"] - a["y"]
    den = dx * dx + dy * dy
    t = (
        max(0, min(1, ((p["x"] - a["x"]) * dx + (p["y"] - a["y"]) * dy) / den))
        if den
        else 0
    )
    return math.hypot(p["x"] - a["x"] - t * dx, p["y"] - a["y"] - t * dy)


def scene_objects(terrain, p):
    return [obj for obj in terrain.get("scene_entities", []) if p in obj["cells"]]


def scene_barrier(obj):
    return obj["kind"] == "barrier" or (obj["kind"] == "passage" and not obj["is_open"])


def standable(terrain, p, *, occupying=False):
    objects = scene_objects(terrain, p)
    if any(scene_barrier(obj) for obj in objects):
        return False
    if not occupying and p in terrain.get("blocked_ground", []) and not any(
        obj["kind"] in {"bridge", "passage"} and obj["is_open"] for obj in objects
    ):
        return False
    c = center(p)
    z = elevation(terrain, p)
    return not any(
        effective(w, "movement")
        and segment_distance(c, w["from"], w["to"]) <= EPS
        and z <= w["base_elevation_ft"] + w["height_ft"] + EPS
        and z + 5 >= w["base_elevation_ft"] - EPS
        for w in terrain["obstacles"]
    )


def interaction_distance(terrain, p, wall):
    horizontal = segment_distance(center(p), wall["from"], wall["to"])
    z = elevation(terrain, p)
    vertical = max(
        wall["base_elevation_ft"] - z,
        z - (wall["base_elevation_ft"] + wall["height_ft"]),
        0,
    )
    return math.hypot(horizontal, vertical)


def edge(terrain, a, b, kind):
    if kind == "vision":
        return visible(terrain, a, b)
    if hex_steps(a, b) != 1 or not standable(terrain, b):
        return False
    ra, rb = region(terrain, a), region(terrain, b)
    if abs(ra["elevation_ft"] - rb["elevation_ft"]) > EPS and not any(
        set(t["regions"]) == {ra["id"], rb["id"]} for t in terrain["transitions"]
    ):
        return False
    return not obstacle_blocks(
        terrain,
        center(a),
        center(b),
        ra["elevation_ft"],
        rb["elevation_ft"],
        "movement",
    )


def distance(terrain, a, b):
    A, B = center(a), center(b)
    return round(
        math.sqrt(
            (A["x"] - B["x"]) ** 2
            + (A["y"] - B["y"]) ** 2
            + (elevation(terrain, a) - elevation(terrain, b)) ** 2
        ),
        6,
    )


def rounded_cell(q, r):
    x, y, z = q, -q - r, r
    X, Y, Z = math.floor(x + 0.5), math.floor(y + 0.5), math.floor(z + 0.5)
    dx, dy, dz = abs(X - x), abs(Y - y), abs(Z - z)
    if dx > dy and dx > dz:
        X = -Y - Z
    elif dy > dz:
        Y = -X - Z
    else:
        Z = -X - Y
    return offset(X, Z)


def clip_hex(a, b, cell):
    """Clip a straight world segment against a convex hex, retaining edge touches."""
    vertices = polygon(cell)
    lo, hi = 0.0, 1.0
    v = (b["x"] - a["x"], b["y"] - a["y"])
    for p, q in zip(vertices, vertices[1:] + vertices[:1]):
        e = (q["x"] - p["x"], q["y"] - p["y"])
        f = cross(e, (a["x"] - p["x"], a["y"] - p["y"]))
        df = cross(e, v)
        if abs(df) < EPS:
            if f < -EPS:
                return None
        elif df > 0:
            lo = max(lo, -f / df)
        else:
            hi = min(hi, -f / df)
        if lo > hi + EPS:
            return None
    return max(0, lo), min(1, hi)


def trace_cells(terrain, a, b):
    q, r = axial(a)
    Q, R = axial(b)
    n = max(1, 2 * hex_steps(a, b))
    candidates = set()
    for i in range(n + 1):
        c = rounded_cell(q + (Q - q) * i / n, r + (R - r) * i / n)
        for p in [c, *neighbors(c)]:
            if 0 <= p["x"] < terrain["width"] and 0 <= p["y"] < terrain["height"]:
                candidates.add((p["x"], p["y"]))
    A, B = center(a), center(b)
    out = []
    for x, y in candidates:
        p = dict(x=x, y=y)
        span = clip_hex(A, B, p)
        if span is not None:
            out.append((span[0], span[1], p))
    return sorted(out, key=lambda v: (v[0], v[1], v[2]["y"], v[2]["x"]))


def ground_blocks_sight(terrain, a, b, za, zb, *, include_endpoints=False):
    """A straight sight ray is blocked when it enters the solid ground of a hex."""
    if a == b or len({r["elevation_ft"] for r in terrain["regions"]}) == 1:
        return False
    for lo, hi, p in trace_cells(terrain, a, b):
        if not include_endpoints and p in (a, b):
            continue
        ray_height = min(za + (zb - za) * lo, za + (zb - za) * hi)
        if elevation(terrain, p) >= ray_height - EPS:
            return True
    return False


def visible(terrain, a, b):
    A, B = center(a), center(b)
    za, zb = elevation(terrain, a) + 5, elevation(terrain, b) + 5
    if a != b and obstacle_blocks(terrain, A, B, za, zb, "vision"):
        return False
    if any(scene_barrier(obj) for obj in terrain.get("scene_entities", [])):
        for _, _, p in trace_cells(terrain, a, b):
            if p not in (a, b) and any(scene_barrier(obj) for obj in scene_objects(terrain, p)):
                return False
    return not ground_blocks_sight(terrain, a, b, za, zb)


def step_cost(terrain, a, b):
    return CELL + abs(elevation(terrain, a) - elevation(terrain, b))


def path(terrain, start, goal, occupied=(), *, room=None, actor_id=None):
    start, goal = point(start, terrain), point(goal, terrain)
    source = (start["x"], start["y"])
    dest = (goal["x"], goal["y"])
    blocked = set(occupied) - {source}
    if dest in blocked:
        raise ValueError("目标格已被单位占据")
    if not standable(terrain, goal):
        raise ValueError("目标格被障碍物占据")
    queue = [(0, source)]
    costs = {source: 0}
    parents = {}
    while queue:
        cost, cell = heapq.heappop(queue)
        if cost != costs[cell]:
            continue
        if cell == dest:
            cells = []
            while cell != source:
                cells.append(dict(x=cell[0], y=cell[1]))
                cell = parents[cell]
            return list(reversed(cells)), cost
        a = dict(x=cell[0], y=cell[1])
        for b in adjacent(terrain, a):
            nxt = (b["x"], b["y"])
            if nxt in blocked or not edge(terrain, a, b, "movement"):
                continue
            from .rule_world import movement_cost

            factor = movement_cost(room, a, b, actor_id) if room else 1
            if not math.isfinite(factor):
                continue
            nc = cost + step_cost(terrain, a, b) * factor
            if nc < costs.get(nxt, math.inf):
                costs[nxt] = nc
                parents[nxt] = cell
                heapq.heappush(queue, (nc, nxt))
    raise ValueError("目标不可达：路径被障碍、高差或单位阻断")


def occupied(room, exclude=None):
    from . import dnd2024 as dnd

    blockers = {
        c["id"]
        for c in dnd.actors(room)
        if c["hp"] > 0 and not c["dnd"]["death"]["dead"]
    }
    return {
        (p["x"], p["y"])
        for key, p in room["combat"]["positions"].items()
        if key != exclude and key in blockers
    }


def reachable(room, actor_id):
    from . import dnd2024 as dnd

    combat = room["combat"]
    terrain = combat["map"]
    start = combat["positions"][actor_id]
    movement = combat["budgets"][actor_id]["movement"]
    multiplier = 2 if "prone" in dnd.actor(room, actor_id)["conditions"] else 1
    blocked = occupied(room, actor_id)
    endpoints = {
        (p["x"], p["y"]) for key, p in combat["positions"].items() if key != actor_id
    }
    queue = [(0, start["x"], start["y"])]
    costs = {(start["x"], start["y"]): 0}
    out = []
    while queue:
        cost, x, y = heapq.heappop(queue)
        if cost != costs[(x, y)]:
            continue
        if (x, y) not in endpoints:
            out.append(dict(x=x, y=y, cost=cost))
        a = dict(x=x, y=y)
        for b in adjacent(terrain, a):
            X, Y = b["x"], b["y"]
            if (X, Y) in blocked or not edge(terrain, a, b, "movement"):
                continue
            from .rule_world import movement_cost

            factor = movement_cost(room, a, b, actor_id)
            if not math.isfinite(factor):
                continue
            nc = cost + step_cost(terrain, a, b) * multiplier * factor
            if nc <= movement and nc < costs.get((X, Y), math.inf):
                costs[(X, Y)] = nc
                heapq.heappush(queue, (nc, X, Y))
    return out
