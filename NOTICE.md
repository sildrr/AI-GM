# 来源与改动

本项目使用 open-tabletop-gm 的部分文件。上游项目：
https://github.com/Bobby-Gray/open-tabletop-gm

Copyright (c) 2026 Neural Initiative LLC
AGPL-3.0-or-later；完整许可见 LICENSE。

2026-11-09：创建独立的 ai-gm-web 应用。新增 FastAPI / SQLite 应用层、模型网关、独立 DM 与角色执行器、控制权交接、事件摘要、React 网页与本地启动器。

vendor/otgm 下的原始规则资料、模板、数据及 dice.py / combat.py 按原样复制，校验清单见 PROVENANCE.json。新增 scripts/__init__.py 用于 Python 包导入。规则代码的校验和状态更新适配放在 app/rules.py，不直接修改原始脚本。

systems 中完整保留上游模块资料和历史辅助脚本；新应用当前实际调用 dice.py / combat.py，并读取 D&D 5e system.md。其他辅助脚本并未全部接入，其旧 CLI 路径和依赖不构成新应用运行依赖。

未迁入旧展示服务、终端 wrapper、OpenCode 会话数据、战役存档和任何用户 API Key。模型配置只在用户主动点击导入时读取。

各规则模块的独立 NOTICE 随原文件保留；上游来源说明及规则内容的署名不因本次改造改变。


2026-11-09：新增 D&D 2024 规则服务、官方 SRD 5.2.1 全文检索和火焰黑曜石主题。SRD 材料的来源、许可和所要求的署名独立保存在 rules/dnd2024/NOTICE.md，原版PDF保持不变。新增代码不改变原始SRD或上游模块的署名。

2026-12-14：公开版加入 D&D 战斗内核、CoC 调查流程、叙事舞台、AI 伙伴及模组索引工具。完整模组库和本地规则书正文未随本版本分发。AI 伙伴形象参考 shuaizenge/ai-girls，来源记录见 assets/ai-girls/manifest.json。人格改编资料单独标注许可。
