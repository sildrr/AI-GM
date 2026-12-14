# 冒险资料库：获取与检索试验

整理日期：2026-11-10。以下原有四部冒险索引和 Wiki 导航的说明保留作获取记录；当前接入状态以本节为准。

## 当前项目接入

新资料库位于 `knowledge/search.sqlite3`：三本核心规则书、四部新模组和原有四部冒险，共11个集合、7548个检索块、268个图片/PDF资源。原 `adventures/search.sqlite3` 保留不变。原始资料集中在项目同级的 `Data/`，重建不联网：

```sh
/tmp/ai-gm-adventure-tools/bin/python -m scripts.build_knowledge
```

构建环境需要 `scripts/requirements-adventures.txt` 中的 PyMuPDF；运行时仅使用 SQLite。可用 `--data-root` 指定下载目录、`--output` 指定索引目录。运行时支持 `GM_LIBRARY_INDEX` 和 `GM_LIBRARY_DATA` 覆盖索引和原文件目录。

所有资料接口都要求指定战役的房主身份：

- `GET /api/rooms/{rid}/library`：集合目录与完整性说明。
- `GET /api/rooms/{rid}/library/search?q=关键词&collection_id=curse-of-strahd`：原文检索，省略集合则搜索全部资料。
- `GET /api/rooms/{rid}/library/documents/{id}`：读取原文块及来源定位。
- `GET /api/rooms/{rid}/library/assets?collection_id=curse-of-strahd`：列出地图、卡牌等资源。
- `GET /api/rooms/{rid}/library/assets/{id}`：读取本地图片或PDF。
- `PUT /api/rooms/{rid}/adventure`：绑定模组，请求体如 `{"collection_id":"lost-mine-of-phandelver"}`；传 `null` 可解除。可用 `opening_document` 指定模组内部原文块作为开场参考。

新增模组ID：`lost-mine-of-phandelver`、`sunless-citadel`、`curse-of-strahd`、`ghosts-of-saltmarsh`（整本盐沼合集，含第二章盐沼诡秘）。规则集合ID：`players-handbook-2024`、`dungeon-masters-guide-2024`、`monster-manual-2025`。原四部冒险ID保持原样。

绑定后，真实DM模型通过 `lookup_library` 查询所选模组及核心规则书，获取开场原文和前100条章节导航；玩家AI上下文不含这些资料。房主可以检索全部集合，但DM工具限于当前模组及核心规则书。“新建战役”和房主的“战役设置”提供全部八部冒险的选择框，包括威尔顿之狼、追逐野羊、死亡之屋和冰封之疾；列表跟随后端目录更新，自定义冒险仍可按原流程使用。选择真实DM模型并开启工具调用后即可测试。已有战役切换模组保留角色和历史，完整测试建议新建战役。离线演示模型不能按剧本主持，会明确提示配置真实模型。

本次为资料检索与模组绑定接入，不是自动生成完整战役状态：没有自动创建怪物、地图拓扑、遭遇或发现记录。资料按2014模组、2024/2025核心书分别标记，不覆盖SRD 5.2.1的确定性计算。部分怪物源记录使用 `_copy` 引用其它数据，索引明确标记为未解析，不能当作完整属性块；图片保持视觉参考，未声称已识别机关或空间关系。三份Markdown仍有重复文字与翻译问题，尚未逐条校订。原四部冒险的地图尚保留在其原始文件中，未全部接入新资源接口。

## 已获取的原文

| ID | 名称 | 原始资料 | 全文检索块 | 索引条目 |
| --- | --- | --- | ---: | ---: |
| `wolves-of-welton` | 威尔顿之狼 | 作者页面提供的14页PDF | 30 | 15 |
| `wild-sheep-chase` | 追逐野羊 | 作者提供的v2版6页PDF | 20 | 8 |
| `death-house` | 死亡之屋 | Wizards官方12页独立PDF | 36 | 47 |
| `frozen-sick` | 冰封之疾 | D&D Beyond官方完整冒险文章，116个有正文的章节片段 | 121 | 37 |

合计：4部原文、207个全文检索块、107个索引条目。其中45个是人工整理的中文导航摘要，62个是按原文编号生成的地点索引（死亡之屋38个、冰封之疾C1—C6及S1—S18共24个）。中文名称是本地检索别名，不宣称官方译名，也没有逐字翻译全文。

《失落的凡戴尔矿坑》《暗无天日的堡垒》《盐沼的阴险秘密》和完整《施特拉德的诅咒》目前只有目录元数据，**未取得全文，也未进入全文索引**。矿坑旧版免费领取活动页面显示活动已结束；另外三部所需完整书籍也未取得。暗无天日的堡垒收录于 *Tales from the Yawning Portal*，盐沼的阴险秘密收录于 *Ghosts of Saltmarsh*。完整来源与状态见 [catalog.json](catalog.json)。

## 本地检索

只需Python标准库和带FTS5的SQLite，不需要模型、API Key、网络或运行游戏服务：

```sh
python3 scripts/search_adventures.py '说话的狼' --adventure wolves-of-welton
python3 scripts/search_adventures.py '床龙' --adventure wild-sheep-chase
python3 scripts/search_adventures.py '20号房间' --adventure death-house
python3 scripts/search_adventures.py '解药' --adventure frozen-sick
python3 scripts/search_adventures.py 'Ferol Sal' --adventure frozen-sick
python3 scripts/search_adventures.py 'C6' --adventure frozen-sick
```

结果返回JSON，包含`id`、冒险ID、类型、摘要/原文片段，以及`source_refs`。中文别名先匹配导航索引，再扩展对应英文名称检索原文；英文支持SQLite FTS5关键词检索。`--limit`允许1—50条。不支持向量语义搜索、全文中文翻译或任意中文问句理解。

例如“说话的狼”指向`wolves-of-welton:talking-wolves`，证据定位为PDF第4页；“解药”指向`frozen-sick:antidote`，证据定位为官方网页`#DrownedCurativeLaboratoryTreasure`。**页码指下载PDF的物理页序，从1开始，不是合集书籍的页码。**

## 资料层次与格式

```text
adventures/
  catalog.json                8部候选冒险、取得状态、来源与权利说明
  search.sqlite3              可重建的全文/中英文导航索引，检索时只读打开
  <adventure-id>/
    source.pdf / source.html  原文原样保存
    download.json             实际下载URL、重定向URL、日期、大小与SHA-256
    manifest.json             数据版本、来源、数量、提取方式与运行边界
    segments.json             每页/章节原文及定位信息
    text.md                   可直接阅读的原文提取稿
    chunks.jsonl              小块原文，适合后续检索增强上下文
    entities.json             人工维护的导航条目和自动编号地点条目
    index.json                条目加上已验证的原文证据和来源定位
    assets.json               PDF图形所在页或网页图片的资源记录
    images/                   Frozen Sick的两张地图和一张插图
    image-downloads.json      网页图片的下载记录与SHA-256（仅Frozen Sick）
```

`chunks.jsonl`每行是独立JSON对象：

```json
{
  "id": "wolves-of-welton:page-004:002",
  "adventure_id": "wolves-of-welton",
  "source_id": "wolves-of-welton:source",
  "segment_id": "page-004",
  "title": "PDF page 4",
  "heading_path": ["PDF page 4"],
  "locator": {"kind": "pdf_page", "page": 4},
  "start": 1600,
  "end": 3400,
  "text": "示意：原文片段……",
  "kind": "source_text",
  "language": "en",
  "audience": "gm_only",
  "low_text": false
}
```

上述偏移值仅演示字段。实际`start`/`end`是对应segment的`normalized_text`字符偏移；每块最多1800字符，邻块重叠200字符，所有提取文本均被覆盖。PDF不跨页拼接；网页不跨章节拼接。网页定位使用`html_anchor`，包含原文锚点与可打开的URL，重复的Treasure/Development章节保留各自父级标题。

`index.json`条目包含稳定ID、`type`（location/npc/faction/scene/clue/secret/item/encounter/outcome）、中英文名称、别名、中文导航摘要、原文证据，以及`links`关系。关系用于导航，**不代表自动触发脚本或完整地图邻接图**。`trigger_zh`存在时也是供主持者核对的文字说明。`review`区分人工导航摘要与自动编号地点索引。

所有记录均标为`gm_only`：这只是资料元数据，**还没有接入运行时权限系统**。其中混有原文秘密、未发现线索、怪物资料和结局条件，不能将整份索引、原始HTML或检索结果直接发送给玩家/AI队友。未来的导入和上下文构建需要实现发现状态与可见范围校验。

## 地图与资料完整性的边界

- 保留三份原版PDF中的地图；威尔顿PDF第12—13页和死亡之屋第8页主要是地图，已做图像抽查并标为低文本视觉资源，不声称地图已转成文字。
- 冰封之疾的蛙鸣洞穴图、萨尔斯宝库图与航海插图已另行下载并记录校验值。
- PDF按双栏文本块提取，保留原始PDF作为裁定依据。复杂浮动文本、属性表、段落顺序仍可能需要人工核对；尤其威尔顿第9页部分段落版面顺序特殊。没有OCR、逐页完整人工校对或地图拓扑识别。
- 原文中引用的《怪物图鉴》、其他书籍章节或外部条目并不因此全部下载。取得冒险全文不等于取得其所有外链、怪物数据和规则依赖。
- 原版为2014版5e内容；没有改写为2024数值。疾病、变形魔杖、定制怪物、恐怖效果和升级条件均需后续适配/主持裁定。
- 下载的HTML是证据原件，不是可直接放入前端渲染的安全HTML。当前未通过API或静态目录暴露这些文件。

## 重建与核验

提取工具与应用依赖分离，建议使用独立虚拟环境。检索不需要安装这些提取依赖：

```sh
python3 -m venv /tmp/ai-gm-adventure-tools
/tmp/ai-gm-adventure-tools/bin/python -m pip install -r scripts/requirements-adventures.txt
python3 scripts/fetch_adventure_sources.py
/tmp/ai-gm-adventure-tools/bin/python scripts/build_adventure_index.py
.venv/bin/python -m pytest -q tests/test_adventure_index.py
```

获取脚本只访问明确登记的公开原文，不使用账号、登录Cookie或模型；已有原文会校验而不覆盖。若上游内容改变则拒绝静默替换。网页图片的当前下载记录保存在本地，重建脚本核对图片校验值；获取脚本本身只获取主PDF/HTML，不自动补取图片。

构建会核对原文SHA-256、条目证据和关系目标，再生成独立SQLite索引。5项离线测试覆盖来源与偏移覆盖、引用和关系完整性、中英文及按模组过滤检索、未获取模组不入全文库、地图资源记录。构建与测试不需要访问`.runtime/game.sqlite3`。

## 来源与使用范围

这些公开下载文件仍由原作者/出版方保有版权。**免费获取不等于开放授权，现有项目的AGPL和SRD的CC BY 4.0也不覆盖这些冒险原文、插图、地图或衍生摘要。** 此目录是本地资料整理试验，不是已获许可的公共剧本发行包。对外发布、分发译文或将其预置到应用前，需要分别确认权利；原版版权与署名完整保留在源文件中。

来源入口：

- [The Wolves of Welton，Winghorn Press](https://winghornpress.com/adventures/wolves-of-welton/)
- [The Wild Sheep Chase，Winghorn Press](https://winghornpress.com/adventures/a-wild-sheep-chase/)
- [Death House，Wizards官方PDF](https://media.wizards.com/2016/downloads/DND/Curse%20of%20Strahd%20Introductory%20Adventure.pdf)
- [Frozen Sick，D&D Beyond](https://www.dndbeyond.com/sources/dnd/wa/frozen-sick)

后续优先以《威尔顿之狼》设计导入契约：先明确DM资料与玩家已发现信息的分离、当前场景、NPC知识、线索和结局状态，再决定如何写入现有战役。当前没有执行这一步。

## 灰机Wiki中文来源补充（2026-11-10）

用户提供的7份HTML已在工作区根目录找到，均为书籍**目录页**，不是所链接章节的全文。目录正文、原文件、SHA-256、页面修订ID和章节链接已经提取，登记于 [wiki-sources.json](wiki-sources.json)；已有主检索库的4部冒险、207个全文块、107个索引条目保持原样。目录材料单独放入`adventures/wiki/`，不混作冒险全文。

| 目录 | 修订ID | 不重复的目标页链接 |
| --- | --- | ---: |
| 凡戴尔的失落矿坑 | 413543 | 31 |
| 哈欠传送门故事集：暗无天日 | 413553 | 73 |
| 盐沼幽魂 | 413620 | 322 |
| 施特拉德的诅咒 | 413605 | 477 |
| 怪物图鉴（2025） | 913975 | 286 |
| 地下城主指南2024 | 913973 | 165 |
| 玩家手册（2024） | 913979 | 202 |

共1556个导航目标（按书籍分别去重），其中236个在保存HTML中是红色未建链接，默认检索排除；其余1320个仅表示有目录链接，**不代表正文已取得或在线状态已验证**。保存页中已经找到所需盐沼篇章的实际链接：`盐沼幽魂/第二章：盐沼诡秘`。原始书籍与中文翻译来源保持区分，不自动替换现有2024规则数值。

### 当前可用操作

```sh
python3 scripts/search_wiki_references.py '克拉摩窝点' --collection lost-mine-of-phandelver
python3 scripts/search_wiki_references.py '盐沼诡秘' --collection ghosts-of-saltmarsh
python3 scripts/search_wiki_references.py '枭熊' --collection monster-manual-2025
python3 scripts/search_wiki_references.py '精通词条' --collection players-handbook-2024
```

这些命令搜索**导航标题和路径**，返回原始目标链接、来源文件、目录修订ID及`content_acquired: false`；不返回未获取的怪物属性、剧情细节或规则正文。`--include-missing`可以查看保存页中的未建链接。程序不发起网络请求。

`adventures/wiki/navigation.jsonl`是导航索引；`summary.json`记录数量；`pending-pages.json`列出1320个待补正文的候选目标，并优先排列矿坑、无光城堡、盐沼相关篇章、施特拉德和规则参考，其余盐沼冒险置后。原始HTML存于`<collection-id>/<source-sha256>/source.html`，同目录的`pages.json`保存目录片段和链接，`chunks.jsonl`标为`navigation_text`，不冒充`source_text`。

7个在线入口、MediaWiki API及raw入口，以及从已保存目录抽查的5个章节页均返回HTTP 403 Cloudflare验证页（`Cf-Mitigated: challenge`）。当前没有可用浏览器控制连接，因此**目录已经整理，章节全文尚未补齐**。没有保存验证页冒充正文，也没有使用登录凭据。

### 后续离线正文提取入口

已经提供独立提取脚本，接收浏览器保存的MediaWiki HTML或MediaWiki XML导出；如果有目录之外的章节HTML，可继续处理：

```sh
# HTML需要scripts/requirements-adventures.txt中的beautifulsoup4
/tmp/ai-gm-adventure-tools/bin/python scripts/prepare_wiki_reference.py /path/to/chapter.html \
  --id lost-mine-of-phandelver \
  --url 'https://dnd.huijiwiki.com/wiki/凡戴尔的失落矿坑/简介'

# XML使用Python标准库，支持多页及历史版本
python3 scripts/prepare_wiki_reference.py /path/to/export.xml --id lost-mine-of-phandelver

# 重建这7份保存目录的导航索引（不联网）
/tmp/ai-gm-adventure-tools/bin/python scripts/index_saved_wiki.py ..
```

默认输出`adventures/wiki/<id>/<source-sha256>/`，包含原文件、manifest、章节正文、链接/图片清单和原文块。同一快照不会覆盖。HTML必须具有MediaWiki正文和页面标题；Cloudflare/登录/错误页会被拒绝。程序保留章节锚点与可提取到的修订ID；XML按每页最新时间戳选择修订，保留原始wikitext，**不自动展开模板、转引、Lua或外链内容**。正文准备结果暂不自动并入原有检索库，待覆盖核验后再决定合并方式。

单个目录不能代替章节；还需取得实际章节和所需规则条目。当前没有下载地图依赖、生成怪物数值、转换2024效果、设计战役导入或修改前端/运行时。
