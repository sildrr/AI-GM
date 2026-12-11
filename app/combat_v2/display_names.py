"""Chinese names for browser controls whose values are combat rule keys."""

import re

from app import dnd_catalog

from .fighter import HEROIC

ACTION_NAMES = {
    "core.pick_up_weapon": "捡起武器",
    "cleric.divine_spark": "神圣火花",
    "cleric.turn_undead": "驱散亡灵",
    "paladin.divine_sense": "神圣感知",
    "paladin.ancients.elder_champion": "上古斗士",
    "paladin.devotion.holy_nimbus": "至圣光轮",
    "paladin.glory.living_legend": "现世传说",
    "paladin.vengeance.avenging_angel": "复仇天使",
    "paladin.restore_capstone": "恢复誓言终阶特性",
    "paladin.dismiss_feature": "结束誓言特性",
    "monk.bonus_unarmed_strike": "附赠徒手打击",
    "monk.flurry_of_blows": "疾风连击",
    "monk.patient_defense": "坚忍防御",
    "monk.step_of_the_wind": "疾风步",
    "monk.step_of_the_wind.jump": "疾风步 · 跳跃",
    "monk.unarmed.grapple.escape": "挣脱擒抱",
    "ranger.natures_veil": "自然面纱",
    "sorcerer.restore_subclass_feature": "恢复术法子职特性",
    "warlock.restore_patron_feature": "恢复宗主特性",
    "rogue.soulknife.psychic_blade": "心灵刃",
    "rogue.soulknife.psychic_blade.thrown": "投掷心灵刃",
    "weapon.mastery.cleave.target": "劈砍 · 选择追加攻击目标",
    "spell.shield.magic_missile": "护盾术 · 抵挡魔法飞弹",
    "druid.stars.switch": "闪耀星座 · 切换星座",
    "fighter.battle_master.hit_maneuver": "选择命中时使用的战技",
    "bard.inspiration.die": "吟游激励 · 使用激励骰",
}
DECISION_NAMES = {
    "barbarian.primal_knowledge": "原初学识",
    "barbarian.persistent_rage": "持久狂暴",
    "barbarian.brutal_strike.pursue": "凶蛮打击 · 追击",
    "barbarian.relentless_rage": "坚韧狂暴",
    "barbarian.rage.ram": "狂暴 · 冲撞",
    "barbarian.world_tree.branches": "世界树枝 · 选择传送位置",
    "barbarian.world_tree.battering_roots": "根击千钧",
    "barbarian.world_tree.life_giving_force": "世界树活力 · 选择盟友",
    "barbarian.berserker.retaliation": "报复",
    "barbarian.zealot.fanatical_focus": "专心炽志",
    "barbarian.zealot.divine_fury": "神性之怒",
    "barbarian.zealot.rage_of_the_gods.revivification": "神之狂暴 · 复苏",
    "bard.lore.peerless_skill": "无双技艺",
    "bard.lore.cutting_words": "语出伤人",
    "bard.countercharm": "反迷惑",
    "bard.valor.combat_inspiration.defense": "战斗激励 · 提升护甲等级",
    "bard.valor.combat_inspiration.offense": "战斗激励 · 追加伤害",
    "bard.glamour.beguiling_magic": "惑心魔法",
    "bard.dance.agile_strikes": "灵巧打击",
    "bard.dance.inspiring_movement": "鼓舞之移",
    "bard.dance.tandem_footwork": "协同舞步",
    "bard.dance.leading_evasion": "引导闪避",
    "cleric.divine_strike": "神圣打击",
    "cleric.potent_spellcasting": "强效施法 · 给予临时生命值",
    "cleric.light.warding_flare": "守御闪光",
    "cleric.light.warding_flare.temp_hp": "守御闪光 · 给予临时生命值",
    "cleric.trickery.invoke_duplicity.heal": "召现分身 · 治疗",
    "fighter.tactical_mind": "战术思维",
    "fighter.indomitable": "不屈",
    "fighter.battle_master.relentless": "坚韧 · 使用免费战技骰",
    "fighter.psi_warrior.guarded_mind": "意念守护",
    "fighter.psi_warrior.protective_field": "庇护力场",
    "fighter.psi_warrior.psionic_strike": "灵能打击",
    "fighter.psi_warrior.telekinetic_thrust": "念力突刺",
    "fighting-style.protection": "守护",
    "fighting-style.interception": "拦截",
    "monk.uncanny_metabolism": "运转周天",
    "monk.slow_fall": "轻身坠",
    "monk.disciplined_survivor": "圆融自在",
    "monk.stunning_strike": "震慑拳",
    "monk.deflect_attacks": "拨挡攻击",
    "monk.deflect_attacks.redirect": "拨挡攻击 · 反击",
    "monk.self_restoration": "返本还元",
    "monk.mercy.hand_of_harm": "夺命之手",
    "monk.elements.epitome": "四象神通",
    "monk.elements.elemental_strike": "元素打击 · 移动目标",
    "monk.open_hand.technique": "散打技法",
    "monk.shadow.darkness.move": "移动黑暗区域",
    "paladin.aura_of_protection": "守护灵光",
    "paladin.glory.living_legend.hit": "现世传说 · 改为命中",
    "paladin.glory.living_legend.save": "现世传说 · 重掷豁免",
    "paladin.vengeance.relentless_avenger": "坚韧复仇",
    "paladin.vengeance.relentless_avenger.move": "坚韧复仇 · 移动",
    "paladin.vengeance.vow_of_enmity.transfer": "仇敌誓言 · 转移",
    "paladin.ancients.undying_sentinel": "不朽哨卫",
    "paladin.glory.inspiring_smite": "鼓舞斩",
    "paladin.glory.inspiring_smite.allocate": "鼓舞斩 · 分配临时生命值",
    "ranger.beast_master.share_spells": "法术共享",
    "ranger.gloom_stalker.shadowy_dodge": "如影随形",
    "ranger.gloom_stalker.dreadful_strike": "恐怖打击",
    "ranger.gloom_stalker.stalkers_flurry": "追猎如风",
    "ranger.fey_wanderer.beguiling_twist": "妖思魅缕",
    "ranger.hunter.superior_hunters_defense": "高等猎人防御",
    "ranger.hunter.superior_hunters_prey": "高等猎人猎物",
    "ranger.hunter.horde_breaker": "破群者",
    "rogue.uncanny_dodge": "直觉闪避",
    "rogue.stroke_of_luck": "幸运一击",
    "rogue.cunning_strike.withdraw": "诡诈打击 · 撤离",
    "rogue.soulknife.homing_strikes": "寻的攻击",
    "rogue.soulknife.psi_bolstered_knack": "灵振诀窍",
    "rogue.soulknife.rend_mind": "撕裂心智",
    "rogue.arcane_trickster.versatile_trickster": "万能诡术",
    "rogue.arcane_trickster.spell_thief": "法术窃贼",
    "sorcerer.wild.tamed_surge": "驯服浪涌",
    "sorcerer.wild.surge": "狂野魔法浪涌",
    "sorcerer.wild.surge.choose-roll": "狂野魔法浪涌 · 选择掷骰结果",
    "sorcerer.wild.surge.teleport-target": "狂野魔法浪涌 · 选择传送位置",
    "sorcerer.wild.tides_of_chaos": "混沌之潮",
    "sorcerer.wild.bend_luck": "扭曲幸运",
    "sorcerer.clockwork.restore_balance": "归复平衡",
    "warlock.invocation.lifedrinker.heal": "饮命者 · 花费生命骰治疗",
    "warlock.fiend.dark_ones_own_luck": "黑暗之运",
    "warlock.celestial.searing_vengeance": "灼光复仇",
    "warlock.celestial.searing_vengeance.stand": "灼光复仇 · 起身",
    "warlock.celestial.searing_vengeance.target": "灼光复仇 · 选择伤害目标",
    "warlock.archfey.beguiling_defenses.retaliate": "斗转星移 · 反击",
    "wizard.abjurer.projected_ward": "投射守御",
}

ACTION_SUFFIXES = {
    "attack": "攻击", "attack-object": "攻击物件", "attack-section": "攻击墙段",
    "beam": "再次发射光束", "bolt": "再次召来闪电", "breath": "吐息",
    "change": "改变形态", "command": "发出指令", "control": "再次操控",
    "dash": "疾走", "detonate": "引爆", "direct": "指引移动",
    "disengage": "撤离", "dismiss": "解除", "drain": "汲取生命", "drop": "放下",
    "end": "结束", "escape": "挣脱", "exhale": "吐息", "extend": "延长",
    "heal": "治疗", "healing-touch": "治愈之触", "hide": "躲藏", "hurl": "投掷火焰",
    "jump": "跳跃", "look": "再次凝视", "move": "移动", "page": "写下守护者姓名",
    "pass": "递交", "pickup": "拾取", "recall": "召回", "release": "释放",
    "reset": "恢复使用次数", "restore": "恢复使用次数", "revert": "恢复原形",
    "search": "搜索", "step": "传送", "strike": "打击", "swim": "游泳",
    "throw": "投掷", "touch": "触碰", "transfer": "转移", "use": "使用",
    "venomous-spew": "喷吐毒液", "wake": "唤醒", "zap": "再次电击",
    "create_slot": "创造法术位", "convert_slot": "转换法术位", "spell_slot": "恢复法术位",
}
DAMAGE_NAMES = {
    "acid": "强酸", "bludgeoning": "钝击", "cold": "寒冷", "fire": "火焰",
    "force": "力场", "lightning": "闪电", "necrotic": "黯蚀", "piercing": "穿刺",
    "poison": "毒素", "psychic": "心灵", "radiant": "光耀", "slashing": "挥砍",
    "thunder": "雷鸣",
}
METAMAGIC_NAMES = {
    "careful": "谨慎", "distant": "远程", "empowered": "强效", "extended": "延时",
    "heightened": "升阶", "quickened": "瞬发", "seeking": "追踪", "subtle": "隐秘",
    "transmuted": "转化", "twinned": "孪生",
}
CHOICE_NAMES = {
    "add": "增加掷骰结果", "subtract": "减少掷骰结果",
    "addle": "扰乱", "push": "推离", "pull": "拉近", "topple": "击倒",
    "damage": "追加伤害", "heal": "治疗", "sear": "灼烧",
    "archer": "射手座", "chalice": "圣杯座", "dragon": "巨龙座",
    "advantage": "获得优势", "disadvantage": "使其具有劣势",
    "weal": "吉兆：加上 1d6", "woe": "凶兆：减去 1d6",
    "free": "使用免费次数", "pact": "使用契约法术位", "focus": "消耗专注点",
    "fear": "施加恐慌", "refresh": "获得临时生命值", "taunt": "嘲讽",
    "disappear": "隐形", "dread-from": "对出发点附近的目标造成心灵伤害",
    "dread-to": "对落点附近的目标造成心灵伤害",
    "paladin.paladins_smite": "使用圣武士印记的免费次数",
    **DAMAGE_NAMES,
    **dnd_catalog.ABILITIES,
    **dnd_catalog.CONDITION_NAMES,
}
ROLL_PURPOSES = {
    "attack": "攻击掷骰", "damage": "伤害掷骰", "healing": "治疗掷骰",
    "concentration": "专注豁免", "initiative": "先攻", "death-save": "濒死豁免",
    "reroll-miss": "攻击掷骰", "charisma-check": "魅力检定",
}
INTERACTIONS = {
    "open": "打开", "close": "关闭", "activate": "启动", "deactivate": "停用",
    "unlock": "解锁", "lock": "锁上", "pull": "拉动", "push": "推动",
    "press": "按下", "turn": "转动", "lift": "抬起", "lower": "放下",
    "extinguish": "熄灭", "light": "点燃", "break": "破坏", "use": "使用",
}


def interaction_name(key, index=None):
    return INTERACTIONS.get(key) or (
        key if re.search(r"[\u3400-\u9fff]", key)
        else f"交互选项 {index + 1}" if index is not None else "操作物件"
    )


def roll_name(purpose):
    kind, _, key = (purpose or "").partition(":")
    if kind == "save":
        return f"{dnd_catalog.ABILITIES.get(key, '')}豁免"
    if kind == "check":
        skill = dnd_catalog.SKILLS.get(key)
        return f"{skill[1] if skill else dnd_catalog.ABILITIES.get(key, '')}检定"
    return ROLL_PURPOSES.get(purpose)


def decision_description(window, name):
    option = window.option or ""
    rule = window.rule_id
    if rule == HEROIC:
        return f"本次掷出 {option} 点。要消耗英雄激励重掷吗？" if option else "要消耗英雄激励重掷吗？"
    if rule == "rogue.arcane_trickster.spell_thief" and option:
        return f"对方施放了{name(option)}。"
    if rule == "feat.savage-attacker.choose":
        return "请选择保留哪一组武器伤害骰。"
    if rule in {"feat.piercer", "metamagic.empowered"}:
        return "请选择要重掷的伤害骰。"
    if option.isdecimal():
        if rule == "rogue.soulknife.psychic_teleportation":
            return f"最远可传送 {option} 尺。"
        if window.purpose in {"incoming-hit", "reduce-damage"}:
            return f"即将受到 {option} 点伤害。"
        if rule == "feat.boon-of-fortitude":
            return f"可额外恢复 {option} 点生命值。"
        return f"{roll_name(window.purpose) or '当前掷骰'}结果为 {option}。"
    if option in CHOICE_NAMES:
        return f"{roll_name(window.purpose) or '效果'}：{CHOICE_NAMES[option]}。"
    if window.purpose and window.purpose.startswith(("save:", "check:")):
        return f"当前结算：{roll_name(window.purpose)}。"
    return None


def decision_choice(window, value, name):
    rule = window.rule_id
    option = window.option or ""
    if rule == "wizard.diviner.portent" and re.fullmatch(r"\d+:\d+", value):
        index, result = value.split(":")
        return f"先兆骰 {int(index) + 1}（{result} 点）"
    if rule == "feat.savage-attacker.choose" and value in {"first", "second"}:
        first, second = (option.split(",") + ["", ""])[:2]
        group, amount = ("第一组", first) if value == "first" else ("第二组", second)
        return f"{group}（{amount} 点）" if amount else group
    if value.isdecimal():
        if rule in {"feat.piercer", "metamagic.empowered"}:
            results = option.split(",")
            index = int(value)
            points = results[index] if index < len(results) else ""
            return f"第 {index + 1} 颗骰子（{points} 点）" if points else f"第 {index + 1} 颗骰子"
        if rule == "warlock.invocation.repelling-blast":
            return f"推离 {value} 尺"
        if window.purpose == "reduce-damage":
            return f"消耗 {value} 点术法点"
        if window.purpose == "temp-hp":
            return f"分配 {value} 点临时生命值"
        if window.purpose == "choose-surge-row":
            return f"狂野魔法浪涌 {value}–{int(value) + 3}"
        if window.purpose == "choose-roll":
            return f"浪涌结果 {value}"
        if window.purpose in {"received-damage", "weapon-attack", "after-melee-hit"}:
            return f"{value} 环法术位"
        return f"{value} 点"
    if re.fullmatch(r"-?\d+,-?\d+", value):
        return f"地图格（{value}）"
    if (rank := value.removeprefix("slot:")).isdecimal():
        return f"{rank} 环法术位"
    if value.startswith("wizard.signature_spells:"):
        return "使用招牌法术的免费次数"
    return CHOICE_NAMES.get(value) or name(value)
