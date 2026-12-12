# 玩家通用职业立绘

[查看 24 张总览](player-portraits.webp)。每个职业左侧为男性款，右侧为女性款。透明底 WebP 以腰部作为下沿，适合放在叙事文字框后。服饰和道具表现职业特征，外观可作为角色选图时的通用素材。

| 职业 | 男性款 | 女性款 |
| --- | --- | --- |
| 野蛮人 | [查看](../../web/src/assets/story/players/barbarian-male.webp) | [查看](../../web/src/assets/story/players/barbarian-female.webp) |
| 战士 | [查看](../../web/src/assets/story/players/fighter-male.webp) | [查看](../../web/src/assets/story/players/fighter-female.webp) |
| 圣武士 | [查看](../../web/src/assets/story/players/paladin-male.webp) | [查看](../../web/src/assets/story/players/paladin-female.webp) |
| 游侠 | [查看](../../web/src/assets/story/players/ranger-male.webp) | [查看](../../web/src/assets/story/players/ranger-female.webp) |
| 德鲁伊 | [查看](../../web/src/assets/story/players/druid-male.webp) | [查看](../../web/src/assets/story/players/druid-female.webp) |
| 武僧 | [查看](../../web/src/assets/story/players/monk-male.webp) | [查看](../../web/src/assets/story/players/monk-female.webp) |
| 法师 | [查看](../../web/src/assets/story/players/wizard-male.webp) | [查看](../../web/src/assets/story/players/wizard-female.webp) |
| 术士 | [查看](../../web/src/assets/story/players/sorcerer-male.webp) | [查看](../../web/src/assets/story/players/sorcerer-female.webp) |
| 魔契师 | [查看](../../web/src/assets/story/players/warlock-male.webp) | [查看](../../web/src/assets/story/players/warlock-female.webp) |
| 牧师 | [查看](../../web/src/assets/story/players/cleric-male.webp) | [查看](../../web/src/assets/story/players/cleric-female.webp) |
| 吟游诗人 | [查看](../../web/src/assets/story/players/bard-male.webp) | [查看](../../web/src/assets/story/players/bard-female.webp) |
| 游荡者 | [查看](../../web/src/assets/story/players/rogue-male.webp) | [查看](../../web/src/assets/story/players/rogue-female.webp) |

素材由 ImageGen 为本地叙事预览制作。人类面孔和服装为这套通用素材设计，延续 [AI 队友职业立绘](companion-portraits.webp) 的笔触、构图和暖色轮廓光。

## 通用 NPC

[查看 6 张 NPC 立绘](story-npcs.webp)。D&D 最终叙述中，DM 可在独立对白行前加 `[[npc:guard|城门卫兵]]`。服务端移除标记，并把行号、立绘 ID 和公开称呼写入同一条叙事事件的 `npc_lines`。前端用上一段、下一段切换。没有匹配立绘时按普通旁白处理。可用 ID 和外观以 `app/story_npcs.py` 的 ROLES 为准。
