# 战斗棋子

[玩家与伙伴 72 张](pieces-heroes.webp) · [生物与召唤物 60 张](pieces-creatures.webp) · [浏览器实测](pieces-board.webp)

本批棋子由 ImageGen 为项目生成。透明 WebP 位于 `web/src/battle/assets/pieces/`，两种地精沿用原图。

战斗视图按当前状态提供 `miniature_form`，仅供界面显示。变形优先，结束时恢复原棋子。陆、水、空的野兽灵魄和游侠伙伴分别借用狼、鲨鱼和巨鹰。不同构装体、邪魔与龙各共用一种外观。

常规队员按职业与操控方式匹配。真人沿用角色档案的通用立绘设置，未指定时默认男性。已配置的 AI 伙伴按身份和职业显示。职业外观优先于种族，不随装备替换。其他单位按公开中英文名称匹配，无法识别时保留文字棋子。匹配表见 `web/src/battle/miniatures.ts`。
