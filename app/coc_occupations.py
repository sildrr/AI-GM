"""Editable CoC 7 quick-build starting points for the investigation table."""

ATTRIBUTE_ORDER = ("str", "con", "siz", "dex", "app", "int", "pow", "edu")
CAREER_VALUES = (70, 60, 60, 50, 50, 50, 40, 40, 40)

OCCUPATIONS = (
    ("antiquarian", "古董商", (40, 50, 50, 50, 60, 70, 60, 80),
     ("appraise", "history", "persuade", "library", "art-craft", "other-language", "spot", "occult", "credit"),
     "习惯先看物件的来历和磨损，谈价从容，对那些查不到出处的东西格外谨慎。"),
    ("author", "作家", (40, 50, 50, 60, 50, 80, 60, 70),
     ("literature", "library", "own-language", "history", "psychology", "occult", "other-language", "listen", "credit"),
     "随身带着记录本，爱记人物说话的方式，遇到自相矛盾的故事会追问细节。"),
    ("doctor", "医生", (40, 60, 50, 50, 50, 70, 60, 80),
     ("medicine", "first-aid", "biology", "pharmacy", "psychology", "other-language", "spot", "science", "credit"),
     "习惯先照料伤者，再冷静问清症状和时间。遇到解释不了的病例也会留下记录。"),
    ("journalist", "记者", (50, 50, 40, 60, 50, 80, 60, 70),
     ("persuade", "spot", "own-language", "library", "photography", "history", "psychology", "locksmith", "credit"),
     "善于让受访者继续说下去，喜欢核对时间和地点。承诺保护消息来源时会说到做到。"),
    ("police", "警察", (70, 60, 60, 80, 40, 50, 50, 50),
     ("spot", "handgun", "listen", "law", "psychology", "intimidate", "brawl", "drive", "credit"),
     "进门先观察出入口和在场的人。询问简短直接，习惯把现场和证物逐项记下来。"),
    ("detective", "私家侦探", (50, 60, 50, 70, 40, 80, 50, 60),
     ("spot", "psychology", "locksmith", "fast-talk", "law", "photography", "disguise", "library", "credit"),
     "耐心察看旁人忽略的细节，愿意绕路打听，但不在证人面前轻易说出推测。"),
    ("professor", "教授", (40, 50, 50, 50, 60, 70, 60, 80),
     ("library", "own-language", "history", "archaeology", "other-language", "psychology", "science", "persuade", "credit"),
     "喜欢用年代、出处和相互独立的证据解释问题。遇到不懂的现象会把假设和事实分开记。"),
    ("student", "学生", (50, 60, 50, 70, 50, 80, 60, 40),
     ("library", "listen", "spot", "own-language", "history", "science", "charm", "other-language", "credit"),
     "对新鲜事有劲头，擅长找人请教。被严厉盘问时容易说得太快。"),
    ("athlete", "运动员", (80, 70, 60, 60, 50, 50, 50, 40),
     ("jump", "climb", "swim", "dodge", "brawl", "first-aid", "spot", "charm", "credit"),
     "习惯先估量路线、落点和体力。队友遇险会先找能把人拉回来的位置。"),
    ("driver", "司机", (50, 70, 60, 80, 40, 50, 50, 60),
     ("drive", "mechanical", "navigate", "spot", "listen", "first-aid", "track", "fast-talk", "credit"),
     "对引擎声和路况敏感，到陌生地方会先找掉头之处。说话直白，愿意和当地人聊路。"),
    ("actor", "演员", (40, 50, 50, 60, 80, 60, 50, 70),
     ("acting", "charm", "disguise", "psychology", "own-language", "fast-talk", "listen", "persuade", "credit"),
     "能很快学会别人的语调和姿态，擅长读懂沉默。紧张时反而会把话说得更讲究。"),
    ("lawyer", "律师", (40, 50, 50, 50, 60, 70, 60, 80),
     ("law", "persuade", "own-language", "library", "psychology", "fast-talk", "history", "accounting", "credit"),
     "习惯追问谁亲眼见过什么，善于在对话里抓到矛盾。对口头承诺会找机会留下凭证。"),
)


def occupation_presets():
    return [
        dict(id=key, name=name, attributes=dict(zip(ATTRIBUTE_ORDER, attributes, strict=True)),
             skills=dict(zip(skills, CAREER_VALUES, strict=True)), luck=50, persona=persona)
        for key, name, attributes, skills, persona in OCCUPATIONS
    ]
