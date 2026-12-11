# 叙事主界面预览

[本机预览](http://127.0.0.1:8768/preview) 会进入独立的离线样板「渡鸦旅店的来信」。初始画面是艾琳的发言，点底部左箭头可查看同场景的 DM 旁白。战役导航、冒险记录、队伍与主持从顶部进入。休息与角色能力在行动输入下方。

[角色发言](desktop.webp) · [DM 旁白](dm.webp) · [390×844 手机模拟](mobile.webp)

样板旅店背景和艾琳的立绘由 ImageGen 为这次预览制作。真实战役由房主页面触发 `local-gpt-image` 的后台任务。缓存按战役、公开地点与位面生成键，换幕、切换说话人或其他玩家打开页面时共用结果。新场景的第一张图就绪前仍可阅读、行动和推进剧情。本地生成服务没有返回图像时，保留低调的纯色背景。联调配置仅读取主目录现有的 `local-gpt-image` 条目，存档、登录和图像缓存用独立目录。

D&D 沿用 DM 的 `scene` 变化，CoC 用 KP 的 `set_scene` 登记公开地点。缺少地点记录的旧战役以战役名称作为临时背景键。没有专属美术的角色显示现有头像或职业图标。

## AI 队友职业立绘

[全职业立绘总览](companion-classes.md)收录四组共 48 张。下表保留[首批八张](companion-portraits.webp)，方便对照画风。

| AI 伙伴 | 立绘 |
| --- | --- |
| Claude | [牧师](../../web/src/assets/story/companions/claude-cleric.webp) · [吟游诗人](../../web/src/assets/story/companions/claude-bard.webp) |
| DeepSeek | [战士](../../web/src/assets/story/companions/deepseek-fighter.webp) · [游侠](../../web/src/assets/story/companions/deepseek-ranger.webp) |
| Gemini | [术士](../../web/src/assets/story/companions/gemini-sorcerer.webp) · [游荡者](../../web/src/assets/story/companions/gemini-rogue.webp) |
| GPT | [法师](../../web/src/assets/story/companions/gpt-wizard.webp) · [圣武士](../../web/src/assets/story/companions/gpt-paladin.webp) |

职业服装与道具由 ImageGen 重绘，角色外形参考本地 `ai-gm-web/assets/ai-girls/portraits/` 的对应原立绘。原形象署名 ZipZipPipe。DeepSeek 的原型署名上善无形，二次设计署名 ZipZipPipe，职业衍生立绘保留 CC BY-NC-SA 4.0。其余形象的逐项许可状态见本地 `ai-gm-web/assets/ai-girls/UPSTREAM-NOTICE.md`。[上游形象](https://www.pixiv.net/artworks/148186519) · [DeepSeek 许可](https://creativecommons.org/licenses/by-nc-sa/4.0/deed.zh-hans)
