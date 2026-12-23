# 余烬桌 · AI GM

在浏览器中和真人、AI 伙伴一起跑团。FastAPI 提供本地服务，SQLite 保存战役，React 和 Vite 构建网页。支持 D&D 2024、CoC 7 版和自由剧本。

![叙事界面预览](docs/story-preview/desktop.webp)

- 叙事桌支持 AI 主持、队友接管、桌外讨论、剧情检定和分支回档。
- D&D 提供六边形战场、角色行动、物品交易、休息与升级。CoC 在叙事中处理调查、秘密线索、SAN 和冲突。
- 可按需要配置文本模型和绘图模型。规则和职业自动结算仍在完善中。

四名 AI 自主跑团的启动、录像与断点续跑见[剧场模式计划及运行手册](docs/剧场模式.md)。

## 本地运行

建议使用 Python 3.12 或更新版本和 Node.js 22.12 或更新版本。macOS 可以运行 `./start.command`。手动安装方式如下。

```sh
git clone https://github.com/sildrr/AI-GM.git
cd AI-GM
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm --prefix web ci
npm --prefix web run build
.venv/bin/python launcher.py
```

访问 http://127.0.0.1:8765 ，注册本地账号，创建战役。首次体验可以不绑定模组，使用自定义开场。使用真实模型前请在模型设置中配置自己的服务。模型可能收到战役内容，调用费用由所选服务决定。

仅在可信局域网中使用 `launcher.py --lan`。更新前端后重新执行构建。请备份本机的 `.runtime/`，其中包含账号、战役和服务配置，切勿公开。

## 资料与素材

- 随附 SRD 5.2.1、结构化规则索引、执行器、战斗素材、职业立绘、伙伴头像与人格。部分第三方原画、规则书正文和模组图文没有打包。缺少原文时，资料面板和依赖正文的规则解析可能不完整。
- 已有本地资料的用户可把自己的完整规则文件放在 `rules/dnd2024/content.json`，重启后优先使用它。可选的伙伴通用原画放在 `assets/ai-girls/portraits/<id>.webp`。
- 模组列表默认留空。可将自行构建的资料库放在 `knowledge/` 下，或用环境变量 `GM_LIBRARY_INDEX` 指向已有的 `search.sqlite3`。图片需保留对应的目录结构。详见[资料库说明](knowledge/README.md)。构建脚本依赖本地源文件，克隆后无需执行。
- [战斗框架](docs/战斗框架.md)和 [docs](docs/) 中的阶段性设计记录供开发参考。部分集成测试需要本地资料。

## 许可和署名

项目代码采用 [AGPL-3.0-or-later](LICENSE)。上游项目和改动见 [NOTICE](NOTICE.md)。第三方资料与素材保留各自许可，请分别查看 [SRD 署名](rules/dnd2024/NOTICE.md)、[角色素材来源](assets/ai-girls/UPSTREAM-NOTICE.md)和[伙伴人格许可](assets/ai-girls/personas/README.md)。
