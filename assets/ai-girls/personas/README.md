# AI 伙伴的日常人格

[crosspet.zh-CN.json](crosspet.zh-CN.json) 收录 Claude、DeepSeek、GPT、Gemini、GLM、Grok、千问、Kimi 和豆包的九套日常聊天人格。使用时取 `shared_prompt` 和所选角色的 `personas.<id>.prompt`，用空行连接。每套提示词包含性格与兴趣、说话习惯、熟人相处、情绪和分歧反应，以及本项目新写的示例台词。

CrossPet 将人格资料写在台词创作说明、个别角色设定和实际台词中。在固定的上游提交中，未找到每个角色各自一份现成的完整聊天系统提示词。本地文件保留上游的人格线索，整理为连续的日常对话提示。角色 ID 对应现有的头像和立绘，另外 6 个系列没有找到 CrossPet 对应资料，使用本项目编写的补充人格。[补充人格](original.zh-CN.json)豆包的日常人格参考 CrossPet，项目现有头像来自独立素材来源。

## 日常伙伴与战役角色

日常聊天中，AI 伙伴以自己的名字和持续人格与玩家相处。进入战役时，这位伙伴成为角色的扮演者。战役角色的名字、职业、动机、关系和记忆属于角色卡。以后可以在进入或退出扮演时明确显示当前身份，让玩家知道一句话来自谁。比如日常由 Kimi 和玩家聊天，开团时显示「Kimi 饰演伊莱恩」，扮演中的第一人称指伊莱恩。

主界面在「添加队友」时可选择 15 位 AI 扮演者，并单独选择角色模型。战役内显示角色名和扮演者，角色卡决定身份、背景与动机。伙伴的日常人格提供语气参考，绑定后会自动加入桌外频道。

在冒险记录右上角打开「桌外聊天」，直接发消息即可。所有有模型的伙伴都会看到新消息，自行决定是否回复。点名会把对应伙伴排在前面。有伙伴先发言时，其他伙伴可以接话，一轮最多补一轮接话。每幕结束或战斗结束后，频道还会随机邀请一位伙伴聊聊刚才的进展，伙伴可以跳过。主持者可以将已配置模型的伙伴加入频道，例如邀请 Claude 加入而无需创建她扮演的战役角色。伙伴以日常人格阅读同一战役的近期公开进展，可以讨论剧情、吐槽和商量行动。桌上 AI 队友和 DM 看到近期桌外讨论，讨论是意见和待定计划，正式行动在战役界面提交。桌外频道的模型上下文只取公开冒险记录、公开背景和队伍身份，保留主持秘密、角色私讯和托管交代各自的权限。频道记录留在当前战役的在线存档。

## 上游原始资料

版本固定为 `50691433a7da3a23fdba9a780f7e94378b377f4a`。每个角色的 `sources` 指向 JSON 中的对应上游文件。

- 台词创作说明含豆包的人格细节、九位基础角色的说话方式，以及四套皮肤的独立口吻。[角色口吻与台词说明](https://github.com/lokicorvus/crosspet/blob/50691433a7da3a23fdba9a780f7e94378b377f4a/docs/prompts/%E5%8F%B0%E8%AF%8D/%E8%B1%86%E5%8C%85-%E7%BB%99Gemini.md#L10-L57)
- Grok 和千问有单独的定稿说明。[Grok 设定](https://github.com/lokicorvus/crosspet/blob/50691433a7da3a23fdba9a780f7e94378b377f4a/docs/prompts/%E8%A7%92%E8%89%B2-Grok/README.md) · [千问设定](https://github.com/lokicorvus/crosspet/blob/50691433a7da3a23fdba9a780f7e94378b377f4a/docs/prompts/%E8%A7%92%E8%89%B2-%E5%8D%83%E9%97%AE/README.md)
- 实际台词补充了角色独处、和熟人相处以及互相调侃时的语气。[双人对话](https://github.com/lokicorvus/crosspet/blob/50691433a7da3a23fdba9a780f7e94378b377f4a/app/web/pair-chat.js) · [多人闲聊](https://github.com/lokicorvus/crosspet/blob/50691433a7da3a23fdba9a780f7e94378b377f4a/app/web/pet-talk.js) · [小本子台词](https://github.com/lokicorvus/crosspet/blob/50691433a7da3a23fdba9a780f7e94378b377f4a/app/web/notebook-lines.js)

## 署名与许可

原作来自 lokicorvus 与 CrossPet 贡献者。每个角色的形象来源按上游授权说明记录在 `design_credit`。这批日常人格提示词是基于上游角色资料的整理与扩写，沿用 CC BY-NC-SA 4.0。[CrossPet 角色授权说明](https://github.com/lokicorvus/crosspet/blob/50691433a7da3a23fdba9a780f7e94378b377f4a/characters/LICENSE.md)
