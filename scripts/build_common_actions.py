"""Reviewed SRD action entry points, with explicit parameters and costs."""

import argparse, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import dnd_catalog as cat
from app.rule_paths import relative_path

ROOT = Path(__file__).resolve().parents[1] / "rules/dnd2024/executor/live/rules"


def option(id, label, options, required=True):
    return dict(id=id, kind="option", label=label, options=options, required=required)


def text(id, label, required=True):
    return dict(id=id, kind="text", label=label, required=required)


def target(required=True):
    return dict(
        id="target",
        kind="actor",
        label="目标生物",
        minimum=1,
        maximum=1,
        required=required,
    )


def number(id, label, maximum):
    return dict(
        id=id, kind="integer", label=label, minimum=0, maximum=maximum, required=False
    )


def documents():
    params = {
        "attack": [
            target(),
            option(
                "attack_kind",
                "攻击方式",
                ["weapon", "light_extra", "unarmed", "grapple", "shove"],
                False,
            ),
            text("weapon", "手持武器", False),
            option("hand", "持握位置", ["main_hand", "off_hand"], False),
            option("attack_mode", "武器用法", ["auto", "melee", "ranged"], False),
            option(
                "unarmed_damage", "徒手伤害选择", ["auto", "native", "style"], False
            ),
            option("mastery", "武器精通", ["off", "on"], False),
            option("mastery_choice", "战术主宰替换", ["push", "sap", "slow"], False),
            option("push_distance", "推离距离（尺）", ["ft10", "ft5", "none"], False),
            option("versatile", "双手持握", ["off", "on"], False),
            number("distance", "距离（无地图）", 100000),
            number("cover", "掩护（无地图）", 5),
            option("advantage", "优势（无地图）", ["off", "on"], False),
            option("disadvantage", "劣势（无地图）", ["off", "on"], False),
        ],
        "dodge": [],
        "disengage": [],
        "hide": [],
        "help": [
            option("mode", "协助方式", ["attack", "check"]),
            target(),
            option("skill", "协助的技能", list(cat.SKILLS), False),
            text("request", "协助方式说明", False),
        ],
        "search": [
            option(
                "skill", "搜索技能", ["perception", "insight", "medicine", "survival"]
            ),
            text("request", "想寻找或辨识什么"),
            target(False),
        ],
        "study": [
            option(
                "skill",
                "研究技能",
                ["arcana", "history", "investigation", "nature", "religion"],
            ),
            text("request", "研究对象与问题"),
            target(False),
        ],
        "influence": [
            target(),
            option(
                "skill",
                "交涉技能",
                [
                    "persuasion",
                    "deception",
                    "intimidation",
                    "performance",
                    "animal-handling",
                ],
            ),
            text("request", "向对方提出的请求"),
        ],
        "utilize": [
            option("mode", "运用方式", ["door_open", "door_close", "item", "scene"]),
            text("object_id", "目标物件", False),
            target(False),
            text("request", "物件交互说明", False),
        ],
        "ready": [
            target(),
            option("trigger", "触发时机", ["move", "attack", "damage"]),
            option("response", "预备响应", ["attack", "move", "spell"]),
            text("weapon", "手持武器", False),
            text("spell", "预备法术", False),
            number("slot", "法术位环阶", 9),
            number("x", "目标格X", 31),
            number("y", "目标格Y", 31),
            text("spell_parameters", "法术选项", False),
        ],
    }
    from app.common_actions import LABELS

    descriptions = {
        "attack": "使用手持武器或徒手攻击；额外攻击次数可分次使用，并可在攻击之间移动。",
        "dodge": "直到下回合开始，能看见的攻击者对你攻击具有劣势，你的敏捷豁免具有优势；失能或速度为0时失效。",
        "disengage": "本回合剩余移动不引发借机攻击。",
        "help": "干扰5英尺内的敌人，或以自己熟练的技能协助队友，使下一次相应检定获得优势。",
        "hide": "在足够遮蔽且不被敌人看见时进行DC15隐匿检定，成功后躲藏。",
        "search": "选择搜索技能并说明要寻找什么；察觉可以发现躲藏者。",
        "study": "选择知识技能并说明问题，依据场景难度进行智力检定。",
        "influence": "说明沟通方式和请求，由DM判断对方意愿；犹豫时进行相应交涉检定。",
        "utilize": "操作门、使用背包物品，或说明其他物件交互。具体物品按其自身使用成本结算。",
        "ready": "指定观察目标和触发条件，预备一次攻击、移动或法术，触发后可使用反应执行。",
    }
    result = {}
    for key, parameters in params.items():
        doc = dict(
            source_entry="action:" + key,
            definition=dict(
                id="action." + key,
                kind="action",
                name=LABELS[key],
                tags=["common_action"],
                parameters=parameters,
                triggers=[dict(id="use", event="activate")],
                programs=[
                    dict(
                        id="resolve",
                        trigger="use",
                        target=(
                            dict(
                                entity="creature",
                                parameter="target",
                                relation="other",
                                life_states=["alive", "zero_hp"],
                            )
                            if key == "attack"
                            else dict(entity="self")
                        ),
                        costs=(
                            []
                            if key in {"attack", "ready", "utilize"}
                            else [
                                dict(
                                    id="action",
                                    kind="action",
                                    amount=dict(type="constant", value=1),
                                )
                            ]
                        ),
                        steps=[
                            dict(
                                **(
                                    dict(id="strike", type="weapon_attack")
                                    if key == "attack"
                                    else dict(
                                        id="resolve_action",
                                        type="common_action",
                                        operation=key,
                                    )
                                )
                            )
                        ],
                    )
                ],
            ),
            binding=dict(
                op="action",
                key=key,
                combat_only=key != "attack",
                description=descriptions[key],
            ),
        )
        result[relative_path(doc)] = doc
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name, doc in documents().items():
        path = ROOT / name
        value = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
        if args.check:
            if not path.exists() or path.read_text() != value:
                raise SystemExit("Outdated action: " + name)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value)
    print(json.dumps(dict(definitions=len(documents()), check=args.check)))
