"""Fixed opening cast. All choices go through the same validators as the table."""

from app import (
    battle_maneuvers,
    character_rules as rules,
    character_training,
    dnd2024 as dnd,
)
from app import feat_choices, inventory, knowledge, rule_passives, theater
from app.store import emit, now, uid
from scripts.narrative_playtest import ROSTER

CAST = {
    "deepseek": ("fighter", "battle-master", "str"),
    "claude": ("cleric", "life-domain", "wis"),
    "gemini": ("wizard", "evoker", "int"),
    "gpt": ("rogue", "thief", "dex"),
}
MODULE = "wild-sheep-chase"
PREFER = """fireball counterspell spirit-guardians healing-word dispel-magic protector
stealth perception investigation insight fire-bolt mage-hand light ray-of-frost minor-illusion
magic-missile shield mage-armor burning-hands detect-magic sleep misty-step scorching-ray web
mirror-image fly haste bless guiding-bolt cure-wounds sanctuary aid lesser-restoration
spiritual-weapon revivify prayer-of-healing hold-person silence command""".split()


def pick(options, count, priority):
    return sorted(
        options, key=lambda x: priority.index(x) if x in priority else len(priority)
    )[:count]


def train(room, c):
    cls, subclass, ability = CAST[c["companion_id"]]
    for _ in range(40):
        pending = rules.requirements(c)
        if not pending:
            rules.validate(c)
            return
        req = pending[0]
        key = req["id"]
        cmd = dict(choice_id=key)
        if key == "background-magic-initiate":
            choices = (
                "cleric wis guidance sacred-flame healing-word"
                if cls == "cleric"
                else "wizard int prestidigitation shocking-grasp feather-fall"
            )
            feat_choices.reselect(room, c, dict(**cmd, feat_choices=choices.split()))
        elif key == "subclass":
            rules.select(room, c, dict(**cmd, entry_id="subclass:" + subclass))
        elif key == "fighting-style":
            rules.select(room, c, dict(**cmd, entry_id="feat:defense"))
        elif key.startswith("feat-"):
            stats = c["dnd"]["abilities"]
            fav = [ability, "con", "dex", "wis", "str", "int", "cha"]
            boosts = {}
            for _ in range(2):
                stat = next(x for x in fav if stats[x] + boosts.get(x, 0) < 20)
                boosts[stat] = boosts.get(stat, 0) + 1
            rules.select(
                room,
                c,
                dict(
                    **cmd,
                    entry_id="feat:ability-score-improvement",
                    ability_boosts=boosts,
                ),
            )
        elif key == "weapon-masteries":
            info = rules.mastery_training(c)
            choices = pick(
                [w["id"] for w in info["options"]],
                info["limit"],
                info["selected"] + ["rapier", "longbow", "javelin", "dagger"],
            )
            rules.select_masteries(room, c, dict(masteries=choices))
        elif key == "battle-master-training":
            info = battle_maneuvers.selection_state(c)
            choices = pick(
                battle_maneuvers.MANEUVERS,
                info["limit"],
                info["known"] + ["precision_attack", "trip_attack", "riposte"],
            )
            battle_maneuvers.select_training(
                room,
                c,
                dict(
                    maneuvers=choices,
                    skill=(
                        info["student_skills"][0]["id"] if not info["student"] else None
                    ),
                    tool=next(iter(battle_maneuvers.TOOLS)),
                ),
            )
        elif key == "executor:feature.scholar":
            rule_passives.select(
                room,
                c,
                dict(
                    definition_id="feature.scholar",
                    selections=[
                        dict(id="skill", value=dict(kind="option", value="arcana"))
                    ],
                ),
            )
        elif req["kind"] == "class_training":
            choices = []
            for group in req["groups"]:
                choices.extend(
                    pick(
                        [v for v in group["options"] if v not in choices],
                        group["count"],
                        PREFER,
                    )
                )
            character_training.select(room, c, dict(**cmd, choices=choices))
        else:
            raise ValueError(f"需要主持选择成长项目 {key}")
    raise ValueError("角色训练未收敛")


def create(profiles, *, player_table=True, module=MODULE):
    adventure = knowledge.selection(module)
    level = max(knowledge.START_LEVELS.get(module, [1]))
    room = dict(
        id=uid(),
        theater=True,
        player_table=player_table,
        name="剧场 · " + adventure["title"],
        premise="",
        gm_notes=(
            "四人自主冒险。按模组实际进展主持，允许失败或撤退，角色有分歧时给出选择空间。"
            "重要对话尽量让 NPC 直接说话。不要替玩家发言。最终结局落定后在末尾单独写【全剧终】。"
        ),
        host="theater",
        members=["theater"],
        invites={},
        read={},
        recaps={},
        requests={},
        revision=0,
        created_at=now(),
        dm_profile=profiles["dm"],
        busy=False,
        error="",
        activity="",
        paused=False,
        run_id=None,
        characters=[],
        events=[],
        round=1,
        initiative=[],
        elapsed_hours=0,
        ruleset=dnd.RULESET,
        rules_version="5.2.1",
        adventure=adventure,
        party_setup=True,
        party_confirmed=False,
        character_creation_ids=[],
        starting_level=level,
    )
    for key, (name, role, persona) in zip(CAST, ROSTER):
        if player_table:
            name = theater.PLAYERS[key]["name"]
            persona = ""
        c = dict(
            id=uid(),
            name=name,
            role=role,
            persona=persona,
            hp=12,
            max_hp=12,
            ac=13,
            conditions=[],
            dex_mod=2,
            handoff="",
            owner=None,
            mode="ai",
            companion_id=key,
            profile_id=profiles[key],
            control_version=0,
        )
        dnd.initialize(c, starting_level=level)
        room["characters"].append(c)
        room["character_creation_ids"].append(c["id"])
    inventory.ensure_room(room)
    for c in room["characters"]:
        dnd.execute(
            room,
            dict(op="configure", actor_id=c["id"], class_id=CAST[c["companion_id"]][0]),
        )
        train(room, c)
        rules.finish_creation(room, c)
    inventory.validate(room)
    room["party_confirmed"] = True
    emit(room, "system", "四位冒险者已确认角色卡。")
    return room
