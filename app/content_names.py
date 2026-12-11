"""Chinese display names for SRD subclass features whose source text is English-only.

Only the display ``name`` is replaced; ``english_name`` stays the original so rule
matching (which keys off the English name) is unaffected.
"""

FEATURE_NAMES = {
    # 狂战士道途
    "feature:path-of-the-berserker-3-frenzy": "狂乱",
    "feature:path-of-the-berserker-6-mindless-rage": "无心狂暴",
    "feature:path-of-the-berserker-10-retaliation": "报复",
    "feature:path-of-the-berserker-14-intimidating-presence": "威吓气场",
    # 逸闻学院
    "feature:college-of-lore-3-bonus-proficiencies": "额外熟练",
    "feature:college-of-lore-3-cutting-words": "语出伤人",
    "feature:college-of-lore-6-magical-discoveries": "魔法发现",
    "feature:college-of-lore-14-peerless-skill": "无双技艺",
    # 生命领域
    "feature:life-domain-3-disciple-of-life": "生命门徒",
    "feature:life-domain-3-life-domain-spells": "生命领域法术",
    "feature:life-domain-3-preserve-life": "保全生命",
    "feature:life-domain-6-blessed-healer": "受福医者",
    "feature:life-domain-17-supreme-healing": "至高治疗",
    # 大地结社
    "feature:circle-of-the-land-3-circle-of-the-land-spells": "大地结社法术",
    "feature:circle-of-the-land-3-land-s-aid": "大地之助",
    "feature:circle-of-the-land-6-natural-recovery": "自然回复",
    "feature:circle-of-the-land-10-nature-s-ward": "自然守护",
    "feature:circle-of-the-land-14-nature-s-sanctuary": "自然圣所",
    # 勇士
    "feature:champion-3-improved-critical": "精通重击",
    "feature:champion-3-remarkable-athlete": "卓越运动员",
    "feature:champion-7-additional-fighting-style": "额外战斗风格",
    "feature:champion-10-heroic-warrior": "英勇战士",
    "feature:champion-15-superior-critical": "极致重击",
    "feature:champion-18-survivor": "生存者",
    # 散打宗师
    "feature:warrior-of-the-open-hand-3-open-hand-technique": "散打技法",
    "feature:warrior-of-the-open-hand-6-wholeness-of-body": "身心合一",
    "feature:warrior-of-the-open-hand-11-fleet-step": "疾步",
    "feature:warrior-of-the-open-hand-17-quivering-palm": "震颤掌",
    # 奉献之誓
    "feature:oath-of-devotion-3-oath-of-devotion-spells": "奉献之誓法术",
    "feature:oath-of-devotion-3-sacred-weapon": "神圣武器",
    "feature:oath-of-devotion-7-aura-of-devotion": "奉献灵光",
    "feature:oath-of-devotion-15-smite-of-protection": "守护斩",
    "feature:oath-of-devotion-20-holy-nimbus": "神圣光环",
    # 猎人
    "feature:hunter-3-hunter-s-lore": "猎人学识",
    "feature:hunter-3-hunter-s-prey": "猎人猎物",
    "feature:hunter-7-defensive-tactics": "防御战术",
    "feature:hunter-11-superior-hunter-s-prey": "高等猎人猎物",
    "feature:hunter-15-superior-hunter-s-defense": "高等猎人防御",
    # 盗贼（子职）
    "feature:thief-3-fast-hands": "快手",
    "feature:thief-3-second-story-work": "飞檐走壁",
    "feature:thief-9-supreme-sneak": "至高潜行",
    "feature:thief-13-use-magic-device": "使用魔法装置",
    "feature:thief-17-thief-s-reflexes": "盗贼反射",
    # 龙族术法
    "feature:draconic-sorcery-3-draconic-resilience": "龙族韧性",
    "feature:draconic-sorcery-3-draconic-spells": "龙族法术",
    "feature:draconic-sorcery-6-elemental-affinity": "元素亲和",
    "feature:draconic-sorcery-14-dragon-wings": "龙翼",
    "feature:draconic-sorcery-18-dragon-companion": "龙族伙伴",
    # 邪魔宗主
    "feature:fiend-patron-3-dark-one-s-blessing": "黑暗赐福",
    "feature:fiend-patron-3-fiend-spells": "邪魔法术",
    "feature:fiend-patron-6-dark-one-s-own-luck": "黑暗之运",
    "feature:fiend-patron-10-fiendish-resilience": "邪魔韧性",
    "feature:fiend-patron-14-hurl-through-hell": "掷入地狱",
    # 塑能师
    "feature:evoker-3-evocation-savant": "塑能学者",
    "feature:evoker-3-potent-cantrip": "强效戏法",
    "feature:evoker-6-sculpt-spells": "塑形法术",
    "feature:evoker-10-empowered-evocation": "强效塑能",
    "feature:evoker-14-overchannel": "超限导能",
}
