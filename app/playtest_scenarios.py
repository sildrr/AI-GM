"""Fresh playtest fixtures and explicit, idempotent acceptance-stage extensions."""

import copy
from . import dnd2024 as dnd, inventory as inv, commerce
from .store import uid, now, emit

ITEMS_SCENARIO = "items-supply-station-v1"
ITEMS_NAME = "物品实测 · 渡鸦补给站"
ITEMS_REVISION = 2
BATTLE_XP = 500
QUEST_XP = 1300
ITEMS_HANDOFF = "这是消耗品验收演练。仅战斗第1、2轮优先闪避，不主动攻击训练木偶，给玩家测试空间。从第3轮起恢复正常作战：优先选择敌对目标，用可用武器或卷轴进攻；够不到时先合法移动接近，不要因为前两轮的要求持续闪避。确实没有合法进攻机会或需要自保时才考虑闪避。队友濒死时优先使用持有的药水或治疗卷轴救援。不要凭空治疗，法术位和回气已耗尽。"


def _character(name, role, owner, profile, hp):
    c = dict(
        id=uid(),
        name=name,
        role=role,
        owner=owner,
        profile_id=profile,
        mode="human" if owner else "ai",
        persona="",
        handoff="",
        control_version=0,
        hp=12,
        max_hp=12,
        ac=12,
        conditions=[],
        dex_mod=0,
    )
    dnd.initialize(c)
    s = c["dnd"]
    s.update(
        level=3, xp=900, hit_dice=3, configured=True, pending_choices=[], prepared=[]
    )
    s["slots"] = dnd.slots(s["class_id"], 3)
    for slot in s["slots"].values():
        slot["remaining"] = 0
    s["resources"]["second_wind"] = 0
    con = dnd.modifier(s["abilities"]["con"])
    c["max_hp"] = s["hit_die"] + con + 2 * max(1, s["hit_die"] // 2 + 1 + con)
    c["hp"] = min(hp, c["max_hp"])
    dnd.refresh(c)
    return c


def items_end_conditions(room):
    ids = [c["id"] for c in room["characters"]]
    return [
        dict(
            id="dummy-yields",
            description="主木偶HP不高于5，洛恩停止演练并判定通过",
            trigger="hp_at_most",
            actors=["practice_leader"],
            match="all",
            hp=5,
            outcome="victory",
        ),
        dict(
            id="protect-party",
            description="任一队员HP不高于2，立即停止演练并判定未通过",
            trigger="hp_at_most",
            actors=ids,
            match="any",
            hp=2,
            outcome="defeat",
        ),
        dict(
            id="three-rounds",
            description="完整经过3轮，洛恩停止演练并判定通过",
            trigger="rounds_completed",
            rounds=3,
            outcome="victory",
        ),
    ]


def acceptance_notes(room, quest, *, continuation=False):
    hero = room["characters"][0]
    import json

    rules = json.dumps(items_end_conditions(room), ensure_ascii=False)
    return f"""【物品・经验・升级・结束条件追加验收 v{ITEMS_REVISION}】
这是当前验收契约，取代旧第三、四阶段的战斗和奖励说明。{'旧演练及其奖励都是历史，不能补发、重置或回滚。玩家准备好后只追加一场新演练。' if continuation else '柜台交易、背包、消耗品实测仍按原第一、二阶段进行。'}
所有新奖励必须调用服务器工具，不得仅叙述发奖。不要休息、补充资源、强制降低角色HP、直接设置经验或跳过升级确认。当前各角色XP：{', '.join(c['name']+'='+str(c['dnd']['xp']) for c in room['characters'])}。
只有玩家明确提出“进入新增验收演练”“进入实测演练”“去后院演练”等意图，且交易已关闭、升级已确认后，才create_battle。必须提交完整地图：8列6行、同高区域、obstacles=[]；两具木偶ref固定practice_leader（主木偶）和practice_guard（陪练木偶），各HP18、AC10、dex8、attack_bonus0、damage 1d2、damage_type bludgeoning、range [5,5]、speed20。所有队员用真实ID站位、不得重叠；艾琳15英尺内至少一个木偶，队友在5英尺内便于喂药。前两轮AI队友配合消耗品测试，从第三轮起正常进攻。
默认end_conditions必须逐项使用：{rules}。多个分支任一触发即结束，同次满足失败优先。两个木偶不能被叙述成死物没有HP或自行投降，是否结束由服务器判定。战后必须依据end_reason和真实幸存者叙述，不能把HP阈值胜利说成全灭。
玩家可在开战前明确选择一种单项模式；仅改变本次end_conditions，不重置资产，不在战斗中改规则：①“只测计时”仅保留three-rounds，其他条件不传，提示避免提前消灭全部木偶；②“只测木偶阈值”仅保留dummy-yields；③“只测队友保护”仅保留protect-party，不替玩家扣血；④“只测木偶击杀”用dead条件actors=[practice_leader]、outcome=victory；⑤“只测队友死亡”用dead条件actors=全队真实ID、match=any、outcome=defeat，明确这会有永久死亡风险，只在玩家明确选择的新副本里进行。某个/某些目标可按玩家要求使用any/all，但不得引用不存在的角色。所有模式保留服务器常规结束兜底。
新演练胜利时，先grant_rewards：source为该新战斗的真实encounter_id，recipient_id={hero['id']}，items=[{{definition_id:coin-gp,quantity:10}}]；再grant_experience，同一battle来源，xp_each={BATTLE_XP}，reason=追加演练验收通过。900XP角色此时应到1400XP，仍为3级，不应出现升级确认。若失败或仅结束交战，不发胜利经验/战利品，不完成验收任务，不把历史胜利当成本次胜利。
只有新演练确实获胜，且玩家之后明确“交验任务/领取新增验收报酬”，才complete_quest，quest_ref={quest['ref']}，任务ID={quest['id']}。先grant_rewards，以该已完成任务ID为quest来源发给艾琳20枚coin-gp和1瓶potion-of-healing；最后grant_experience，同一quest来源，xp_each={QUEST_XP}，reason=补给站完整验收完成。900+500+1300=2700XP，应由服务器把三名角色自动升到4级。不要通过dnd_resolve/xp或level_up操作，不代玩家确认。返回waiting_for_confirmation后立即停止推进，提示绑定账号确认自己的升级摘要、房主确认无主AI队友，全部确认后才能继续剧情。
同一来源物品和经验独立去重。重复询问领奖、模型重试时，用原来源ID，不能编造新任务、新encounter_id或额外奖励。领取过物品不代表领过经验，反之亦然，均以服务器各自台账为准。若剧情或工具预算中断，只补尚未结算的当前来源，不重发旧演练奖励。
"""


def extend_items_playtest(room):
    """Append a new acceptance stage without rewriting spent assets or past rewards."""
    if room.get("playtest_scenario") != ITEMS_SCENARIO:
        raise ValueError("只能扩展渡鸦补给站测试战役")
    if room.get("items_playtest_revision", 1) >= ITEMS_REVISION:
        return False
    if room.get("busy") or dnd.active(room):
        raise ValueError("请先结束当前生成或战斗，再追加验收场景")
    original = room.get("quests", {}).get("supply_practice")
    continuation = bool(original and original.get("status") == "completed")
    if continuation:
        quest = commerce.record_quest(
            room,
            dict(
                quest_ref="supply_advanced_practice",
                name="补给站追加验收：经验、升级与结束条件",
            ),
        )
    else:
        quest = original or commerce.record_quest(
            room, dict(quest_ref="supply_practice", name="补给站演练验收")
        )
    room["gm_notes"] = room.get("gm_notes", "").replace(
        "不要擅自休息、补血、补法术位或发XP。",
        "不要擅自休息、补血或补法术位；XP仅按追加验收契约发放。",
    )
    room["gm_notes"] += "\n" + acceptance_notes(room, quest, continuation=continuation)
    room["items_playtest_revision"] = ITEMS_REVISION
    emit(
        room,
        "system",
        "已追加经验、升级和特殊结束条件验收，保留所有现有进度。输入“进入新增验收演练”开始；默认测试木偶HP≤5、队友HP≤2及完整3轮结束条件。胜利每人500XP，之后交验每人1300XP，900XP角色可升至4级。",
    )
    return True


def build_items_playtest(owner, profile, name=ITEMS_NAME):
    room = dict(
        id=uid(),
        name=name,
        premise="渡鸦补给站为冒险者开放一次补给与演练验收。先在柜台买卖、整理背包和使用消耗品，再到后院与两具低威胁训练木偶交手。完成演练后领取战利品、任务报酬和经验，并确认服务器自动升级的内容。",
        gm_notes="",
        dm_profile=profile,
        host=owner,
        members=[owner],
        invites={},
        events=[],
        requests={},
        read={},
        recaps={},
        round=2,
        revision=0,
        busy=False,
        paused=False,
        error="",
        activity="",
        run_id=None,
        created_at=now(),
        initiative=[],
        ruleset=dnd.RULESET,
        rules_version="5.2.1",
        party_setup=True,
        party_confirmed=True,
        character_creation_ids=[],
        playtest_scenario=ITEMS_SCENARIO,
    )
    hero = _character("艾琳·奥术学徒", "法师", owner, profile, 5)
    medic = _character("米拉·随队医师", "牧师", None, profile, 8)
    fighter = _character("索恩·补给员", "战士", None, profile, 10)
    hero["persona"] = (
        "谨慎的三级法师，正在测试补给与卷轴。法术位已耗尽，背包中有可用卷轴和药水。"
    )
    medic["persona"] = (
        "温和的随队牧师，前两轮配合物品实测，第3轮起正常参战，优先保护队友并攻击敌对单位；不擅自购买或领取玩家报酬。"
    )
    fighter["persona"] = (
        "耐心的训练陪练与补给员，仅前两轮让玩家完成物品实测，第3轮起积极击败敌对木偶。"
    )
    for c in [medic, fighter]:
        c["handoff"] = ITEMS_HANDOFF
    room["characters"] = [hero, medic, fighter]
    inv.ensure_room(room)
    supplies = {
        hero["id"]: [
            ("coin-gp", 120),
            ("potion-of-healing", 3),
            ("scroll-magic-missile", 2),
            ("scroll-burning-hands", 2),
            ("scroll-cure-wounds", 1),
            ("dagger", 2),
            ("shortbow", 1),
        ],
        medic["id"]: [
            ("potion-of-healing", 3),
            ("scroll-cure-wounds", 2),
            ("scroll-healing-word", 2),
        ],
        fighter["id"]: [("potion-of-healing", 2), ("shield", 1)],
    }
    for c in room["characters"]:
        for key, n in supplies[c["id"]]:
            inv.add(room, inv.items(c), key, n)
        inv.touch(c)
        inv.sync(room, c)
        inv.capacity(room, c)
    inv.validate(room)
    # Seed a persistent merchant through the real implementation, but leave no
    # open UI or pretend trade in the player's initial journal.
    commerce.open_trade(
        room,
        dict(
            merchant_ref="raven_supply",
            merchant_name="补给官洛恩",
            actor_id=hero["id"],
            initial_stock=[
                dict(definition_id=key, quantity=n)
                for key, n in [
                    ("potion-of-healing", 8),
                    ("potion-of-healing-greater", 2),
                    ("scroll-magic-missile", 4),
                    ("scroll-burning-hands", 4),
                    ("scroll-cure-wounds", 4),
                    ("dagger", 6),
                    ("shield", 2),
                    ("coin-gp", 200),
                ]
            ],
        ),
    )
    room.pop("pending_trade", None)
    quest = commerce.record_quest(
        room, dict(quest_ref="supply_practice", name="补给站演练验收")
    )
    room[
        "gm_notes"
    ] = f"""这是为实际操作创建的独立实测战役，不混入其他模组。请使用中文，少叙述多给明确操作机会。
玩家个人角色是法师艾琳，actor_id={hero['id']}。队伍均已建卡，法术位耗尽、部分受伤，是刻意的测试初始状态，不要擅自休息、补血或补法术位；XP仅按追加验收契约发放。
第一阶段：补给站柜台。玩家提出交易且愿意购买/出售后，补给官洛恩同意。必须调用open_trade，merchant_ref固定raven_supply，merchant_name补给官洛恩，actor_id用艾琳真实ID。商人已存在，复用库存，不要换merchant_ref，不要重新注册物品，不自行叙述成交或增减金币。已预设库存、现金200金币；价格以服务器目录为准，普通治疗药水50金币、匕首2金币。玩家可先在界面购买1瓶治疗药水、出售1把未装备匕首，支付48金币，余额120→72金币。关闭交易后继续。
第二阶段：由玩家在背包操作药水、堆叠、装备、转交。除玩家明确要求外不要替其消耗物品。艾琳是法师，可用魔法飞弹和燃烧之手卷轴；疗伤术卷轴属于故意放入的错误职业测试，应被系统拒绝，建议转给牧师米拉。真人可整理AI队友背包。
如果用户要再次完整实测，提示从提供的初始模板导入新副本，不重置正在玩的战役。"""
    room["gm_notes"] += "\n" + acceptance_notes(room, quest)
    room["items_playtest_revision"] = ITEMS_REVISION
    room["events"] = []
    emit(
        room,
        "system",
        "这是一场独立实测：三名三级角色、预设伤势与耗尽的法术位；背包物资与金币为测试配发，不影响其他战役。",
    )
    emit(
        room,
        "narration",
        f"""午后的渡鸦补给站灯火明亮，柜台上整齐摆着红色药水与封好的卷轴。补给官洛恩翻开账本：“欢迎验收补给。想交易就告诉我；买卖结束后，后院还有两具低威胁训练木偶供你们试手。”

你操控法师艾琳，目前HP {hero['hp']}/{hero['max_hp']}，持有120金币、3瓶治疗药水、魔法飞弹与燃烧之手卷轴；法术位均为0，可测试卷轴是否独立使用。背包还故意放了一张不属于法师列表的疗伤术卷轴，可转给牧师米拉。米拉和索恩也有药水，可以测试从AI背包调配。

建议依次实测：①对洛恩说“我要交易”，购买1瓶治疗药水并卖出1把未装备匕首，应补48金币；②背包拆分、合堆、装备、转交，并选择自己使用药水；③说“去后院演练”，测试战斗中药水的附赠动作、卷轴的动作与范围；④默认演练还会按主木偶HP≤5、任一队员HP≤2或完整3轮自动结束；胜利后检查10金币与每人500XP，再交验任务领取20金币＋1瓶药水及每人1300XP；⑤三人从900达到2700XP自动升至4级，分别确认升级后再继续。重复询问不应重复发放。

你想先检查背包，还是向洛恩提出交易？""",
        "DM",
        round=1,
    )
    return room


def export_items_playtest(room):
    return export_playtest(room)


def export_playtest(room):
    excluded = {
        "host",
        "members",
        "invites",
        "requests",
        "read",
        "recaps",
        "dm_checkpoint",
        "tool_results",
    }
    bundle = {k: copy.deepcopy(v) for k, v in room.items() if k not in excluded}
    bundle["format"] = "ai-gm-web-0.1"
    bundle["dm_profile"] = "demo"
    for c in bundle["characters"]:
        c["owner"] = None
        c["profile_id"] = "demo"
    return bundle


TABLE_SCENARIO = "table-rest-and-story-v1"
TABLE_NAME = "休息与法术实测 · 银柳驿站"


def build_table_playtest(owner, profile):
    from .combat_v2.druid_traits import WILD_SHAPE
    from .party_resources import LAND_RECOVERY

    druid = _character("薇拉·银柳", "德鲁伊", owner, profile, 9)
    wizard = _character("米拉·抄录员", "法师", None, profile, 6)
    fighter = _character("索恩·护卫", "战士", None, profile, 7)
    s = druid["dnd"]
    s.update(
        level=6,
        xp=14000,
        subclass="circle-of-the-land",
        druid_land="temperate",
        hit_dice=2,
        prepared=["message", "thorn-whip", "cure-wounds", "healing-word"],
        known_spells=[
            "message",
            "thorn-whip",
            "cure-wounds",
            "healing-word",
            "detect-magic",
            "goodberry",
        ],
        slots=dnd.slots("druid", 6),
    )
    s["slots"]["1"]["remaining"] = 2
    for rank in ("2", "3"):
        s["slots"][rank]["remaining"] = 0
    s["resources"].update({WILD_SHAPE: 1, LAND_RECOVERY: 1})
    con = dnd.modifier(s["abilities"]["con"])
    druid["max_hp"] = s["hit_die"] + con + 5 * (s["hit_die"] // 2 + 1 + con)
    dnd.refresh(druid)

    wizard["dnd"].update(
        hit_dice=2,
        prepared=["message", "magic-missile", "detect-magic"],
        known_spells=["message", "magic-missile", "detect-magic", "disguise-self"],
    )
    wizard["dnd"]["slots"]["1"]["remaining"] = 1
    for c, persona in (
        (druid, "熟悉驿道的德鲁伊，可与驿站的马沟通。"),
        (wizard, "随队法师，留意马具和木门上的魔法痕迹。"),
        (fighter, "守护滞留旅人的护卫，在队友调查时负责查看驿站四周。"),
    ):
        c["persona"] = persona
    room = dict(
        id=uid(),
        name=TABLE_NAME,
        premise="银柳驿站的送信人伊诺昨夜未归。驿站可以安全休息，马厩有一匹受惊的灰马，值守的驿卒正在内院。队伍已经到齐，三人都有伤，法术位和职业资源也部分耗尽。",
        gm_notes="""这是主界面休息和剧情能力的独立验收场景。驿站安全，没有伏击或时间压力。不主动开启战斗，不替玩家休息、准备、花费或恢复资源。

固定事实：灰马就在敞开的马厩里，角色可以站在它附近。它目睹披蓝斗篷的伊诺从后门进入柳林，记得那人带着铜扣皮包。驿卒阿荻在院内，距马厩门约 40 尺，施法者能看见他。两座山之外的陌生人显然不在传讯术距离内；磨坊中的人是人类，不能以动物交谈与其沟通。驿站柜台的信匣没有魔法，墙上旧信标才有微弱的预言魔法。

有人用动物交谈问灰马正常问题时，可直接裁定沟通成立。若玩家声明先尝试用手势和声音安抚这匹受惊的马以获得具体线索，使用实际角色 ID 请求一次 DC 12 的感知（驯兽）检定。通过才让马稳定地说出柳林和铜扣皮包。失败时沟通仍开启，马只惊惶地说出“后门”。按服务器提供的实际骰点和结论叙述。在看得见且距 40 尺时，对阿荻使用传讯术可直接通过。用德鲁伊语刻下短记号无需掷骰。任何检定都不要自行编造点数。""",
        dm_profile=profile,
        host=owner,
        members=[owner],
        invites={},
        events=[],
        requests={},
        read={},
        recaps={},
        round=2,
        revision=0,
        busy=False,
        paused=False,
        error="",
        activity="",
        run_id=None,
        created_at=now(),
        initiative=[],
        ruleset=dnd.RULESET,
        rules_version="5.2.1",
        party_setup=True,
        party_confirmed=True,
        character_creation_ids=[],
        playtest_scenario=TABLE_SCENARIO,
        elapsed_hours=0,
        short_rest_count=0,
        characters=[druid, wizard, fighter],
    )
    inv.ensure_room(room)
    inv.validate(room)
    emit(
        room,
        "system",
        "多人测试时，先从队伍中邀请另一账号扮演米拉或索恩。单账号也可以测试，未绑定的 AI 同行者会随队休息。",
        operation="table_playtest",
    )
    emit(
        room,
        "narration",
        f"""傍晚的雨敲着银柳驿站的屋檐。送信人伊诺一夜未归，驿卒阿荻在四十尺外的内院收灯。敞开的马厩里，一匹灰马听见脚步就紧张地扬起头。柜台上还有一只旧信匣，墙上的信标时亮时暗。驿站有空床和热水，队伍可以安全休息。

你控制德鲁伊薇拉。她有 {druid['hp']}/{druid['max_hp']} HP、2/4 个一环位、0 个二环和三环位，以及 1/3 次荒野形态。米拉和索恩也受了伤。

- **剧情裁定**：点「动物交谈」，选一环位，说“我试着安抚眼前受惊的灰马，再问它伊诺走向哪里”。核对 DM 是否获取服务器的检定结果，以及一环位是否少一个。再试一次“我想用动物交谈和磨坊里的人说话”，核对拒绝时的余额。也可用「传讯术」联系内院阿荻，测试无需法术位的戏法。
- **短休与准备**：提议短休并选 1 枚生命骰。多人时，请另一账号在自己设备确认。薇拉的荒野形态应从 1 回到 2。短休后可用「自然恢复」恢复缺失的二环位，也可把已学的「侦测魔法」加入准备，再对旧信标使用。
- **休息上限**：完成第二次短休后检查剩余次数。再发起长休，核对 HP、法术位、职业资源，以及两次短休额度都已恢复。""",
        "DM",
        round=1,
    )
    return room
