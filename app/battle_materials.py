"""Visual hints shared by the encounter tool and the board renderer."""
import json
from pathlib import Path

CATALOG = json.loads((Path(__file__).resolve().parents[1] / "shared/battle-materials.json").read_text(encoding="utf8"))


def schema(group):
    choices = CATALOG[group]
    labels = [f"{key}={value['name'] if group == 'themes' else value}" for key, value in choices.items()]
    return dict(type="string", enum=list(choices), description="、".join(labels))


def normalize(row, field, group):
    # An invalid art hint must not discard an otherwise valid encounter.
    if field in row:
        value = row[field]
        key = value.strip().lower() if isinstance(value, str) else ""
        if key in CATALOG[group]:
            row[field] = key
        else:
            row.pop(field)


GUIDANCE = """
创建战场时按当前公开环境选择 map.theme。区域默认沿用主题地面，有明显差异时指定 map.regions[].material。障碍外观用 map.obstacles[].material。例如林间小径用 forest，土路区域用 dirt_road，木栅栏用 palisade。室内用 interior，地毯区域用 carpet。只用工具列出的值。材质仅改变外观，不能代替高度、通行、遮挡、光照或门窗状态。不要为纯装饰新增阻挡，保留真实的区域边界和通行路线。"""
