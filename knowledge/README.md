# 本地GM资料库

运行 `python -m scripts.build_knowledge` 重建 `search.sqlite3` 和 `manifest.json`。PDF提取需安装 `scripts/requirements-adventures.txt`；运行时检索不需要这些依赖，不联网、不调用模型。资料原件在项目同级 `Data/`，原有四部冒险在 `adventures/`。

构建器同时索引多人冒险的 PDF 图文页、可单独提取的插图、Markdown 中的图片及 HTML 模组下载的原图。首次补齐 Markdown 引用可加 `--fetch-visuals`，下载内容保存在 `visual-sources/`，后续离线重建会复用它。缺失引用列在本地 `manifest.json`。

绑定模组后，DM 或 KP 可用 `lookup_adventure_image` 按关键词或 PDF 物理页码（从 1 开始）搜索，再用结果的 `image_id` 打开。模型设置中的「模组图片输入」可覆盖自动识别，也可在本地模型配置用 `vision = true` 或 `vision = false`。图片仅在主持的模型请求中发送，战役检查点以图片 ID 记录。

接口和模组绑定说明见 `adventures/README.zh-CN.md` 的“当前项目接入”。此索引仅供本地GM使用，包含剧情秘密和未校订翻译。它不是可随项目许可证再分发的开放资料包，不自动改写为2024怪物属性或计算规则。原作者与翻译署名保留在源文件中。
