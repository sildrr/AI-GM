# 数据规则执行器：读取、结算与填表示例

> 当前内容库已扩展到 45 份正式定义（新增[通用动作](COMMON-ACTIONS.zh-CN.md)），并已[按职业归档](RULE-ORGANIZATION.zh-CN.md)；本页中的 14 份数字记录机制接入阶段的历史基线。新增 20 份的范围与使用方式见[首批内容说明](RULE-BATCH01.zh-CN.md)。


v0.2 模板现已接入真实战役结算。服务器启动后从 `rules/dnd2024/executor/live` 编译本地 JSON；原前端的能力、施法、疾走按钮沿用原入口，已迁移的条目自动走新执行器。AI 队友使用相同入口。运行时不联网下载规则，也不接受客户端上传执行程序。

**本轮是可运行的首批迁移，不代表 v0.2 的24类高级机制已全部自动化。** 文档后面的边界和服务器 `execution_ready` 报告区分“格式能表达”和“当前能结算”。尚未迁移的既有能力继续使用原实现。

## 可以直接看的填好示例

下列文件就是运行时读取的原文件，修改参数会改变实际效果，不是展示用伪代码。

|示例|查看文件|填写内容与复用范围|
|---|---|---|
|回气|[second_wind.rule.json](../rules/dnd2024/executor/live/rules/fighter/core/second-wind.rule.json)|等级条件、附赠动作、共享资源池引用、1d10+战士等级、治疗自己。最适合作为简单主动能力起点|
|动作如潮|[action_surge.rule.json](../rules/dnd2024/executor/live/rules/fighter/core/action-surge.rule.json)|资源成本、每回合限制、额外动作的允许／禁止标签；使用受限动作子机制|
|神圣火花：光耀|[divine_spark_radiant.rule.json](../rules/dnd2024/executor/live/rules/cleric/core/divine-spark-radiant.rule.json)|目标与视线、等级缩放骰数、体质豁免、成功减半、光耀伤害；治疗／黯蚀分支是另外两份定义，共享同一引导神力资源池|
|疗伤术|[cure-wounds.rule.json](../rules/dnd2024/executor/live/rules/shared/spells/cure-wounds.rule.json)|目标选择、环阶参数、动作与法术位、升环骰数、施法属性调整值、逐目标治疗|
|祝福术|[bless.rule.json](../rules/dnd2024/executor/live/rules/shared/spells/bless.rule.json)|升环目标数、每次攻击／豁免独立d4、持续一分钟、专注与同名不叠加；效果实例写入存档|
|生命门徒|[disciple_of_life.rule.json](../rules/dnd2024/executor/live/rules/cleric/life-domain/disciple-of-life.rule.json)|生命领域与等级、治疗发生前事件、限定消耗法术位施法、增加2+环阶；不需要独立按钮|
|至高治疗|[supreme_healing.rule.json](../rules/dnd2024/executor/live/rules/cleric/life-domain/supreme-healing.rule.json)|治疗骰声明前、来源条件、以最大值替换待掷结果|

另有治疗真言、魔法飞弹、神圣火花治疗／黯蚀、受祝福的医者、塑能强化、疾走，共 **14份可执行定义**。魔法飞弹沿用已有界面的单目标齐射模式；分配多目标仍待扩展，不能当作完整法术迁移完成。

## 实际需要填多少

每份作者文件分为四部分：

- `source_entry`：现有资料目录的稳定ID。读取器自动补入版本、文档位置和哈希，不必逐条重复填写来源正文。
- `definition`：条件、参数、触发器和程序；这是主要业务内容。`programs[].steps` 写执行步骤与公式。
- `mechanics`：需要高级子机制时填写；简单治疗、伤害等不必填。
- `binding`：与现有按钮／事件连接的薄适配。`op` 为 `feature`、`cast`、`action` 或 `event`；主动入口的 `key` 对应既有命令。它不提供授权，服务器仍验证角色的职业、等级、子职、准备法术和控制权。

[common.json](../rules/dnd2024/executor/live/common.json) 统一保存上下文声明、资源上限、短休／长休恢复以及存档资源键。回气的使用次数和恢复规则在这里；三种神圣火花引用同一个资源ID，不重复定义。新内容使用已有池时只填引用，新增资源池时再补这一份公共配置。

以回气为例，主要是两个成本加两个步骤：

```json
"steps": [
  {"id":"healing", "type":"roll", "count":{"type":"constant","value":1},
   "sides":10, "add":{"type":"reference","path":"actor.class_levels.fighter"}},
  {"id":"heal", "type":"heal", "subject":"actor",
   "amount":{"type":"reference","path":"roll.healing.total"}}
]
```

简单能力通常复制类似条目，调整来源、门槛、成本、骰子／数值和目标。带豁免的效果再填检定与分支；持续效果再填持续／叠加；被动能力重点填写触发事件和适用条件。JSON的缩进和 `type` 字段占了不少行数，实际规则选择比文件行数少。

**能复用现有操作时，无需写该能力专用 Python；出现新机制时，要先实现一次通用适配，再批量填数据。** 每条仍需对照来源核验并测试规则边界，模板不能自动判断规则书语义是否写对。`source_review=verified` 说明来源定位及哈希已关联，不表示该条所有分支都已完整自动化。

## 读取与结算过程

1. 加载公共配置及所有 `rules/**/*.rule.json`，补来源，按 v0.2 强类型合同校验，检查跨引用和服务器能力覆盖，生成规则库哈希。
2. 接收 `RuleIntent`，只接受定义／触发ID、角色、版本和强类型选择；不接受客户端的骰点、伤害结果或任意状态修改。
3. 验证控制权、战役修订号、回合、角色资格、目标数量／阵营／距离／视线、生命状态及全部成本。读取可用性不会扣费或回满资源。
4. 在私有状态副本里支付成本、执行表达式和程序，派发服务器事件，复用既有治疗、伤害、抗性、临时HP、濒死、专注及地图规则。全部成功才提交；失败不会留下已扣成本或半段效果。
5. 返回效果、服务器骰记录、逐步 `trace`、定义修订号和规则库哈希。相同请求返回原结果；同一编号更换内容会拒绝。HTTP入口使用既有SQLite事务。
6. 持续修改器保存来源、选择／结果快照、持续时间和叠加组；回合／世界时间清理效果，失去专注清理同次施法效果。资源按公共数据的恢复策略处理，读取旧存档不会补满次数。

表达式是受限的数据AST，只读显式上下文字段，禁止 Python `eval`、属性访问和客户端代码。规则文件属于服务器受信配置；修改后先运行检查，再重启服务加载。

## 检查与导出

在 `ai-gm-web` 目录执行：

```sh
.venv/bin/python scripts/check_live_rules.py
.venv/bin/python scripts/check_live_rules.py --export /tmp/live-rule-pack.json
.venv/bin/python scripts/validate_rule_pack.py /tmp/live-rule-pack.json
.venv/bin/python -m pytest -q tests/test_rule_runtime.py tests/test_class_abilities.py
```

作者文件是便于填写的分文件格式，`--export` 输出合并后的标准 v0.2 RulePack，供现有schema与校验工具使用。`validate_rule_pack.py` 只验证独立数据合同，因此仍报告 `runtime_binding=not_connected`；本机运行时是否已适配，应以 `check_live_rules.py` 或服务器接口的报告为准。

登录后可读 `GET /api/dnd/executor` 查看实际能力清单及每条 `execution_ready`／缺失适配；`GET /api/dnd/executor/feature.second_wind` 查看作者文件与编译后的定义。

原 `POST /api/rooms/{rid}/dnd/command` 新增 `op=rule`，`command` 内提供 `actor_id`、`intent`，战斗时同样提供当前 `turn_id`。`intent` 使用 [rule-intent.schema.json](../rules/dnd2024/executor/v0.2/rule-intent.schema.json)，`expected_revision` 用最新战役版本；外层 `request_id` 是HTTP重试标识，服务器覆盖内层同名字段。现有按钮无需自行构造此协议。

## 当前执行范围

已接入：安全表达式与等级缩放、主动／服务器被动事件、动作／附赠动作／次数／法术位成本、短休／长休资源恢复、目标校验、掷骰、属性检定／豁免、分支、逐目标循环、伤害／治疗／临时HP、计数资源恢复、疾走移动预算、受限额外动作、攻击／豁免持续修改器、待掷结果替换、时间／回合结束及专注、请求去重与原子结算。事件支持范围包括治疗前、掷骰声明前、施法后、自己回合开始／结束和休息完成；按优先级及稳定ID执行。

24类子机制已追加处理入口，覆盖状态为 **partial**。召唤、变形、可选反应、资源转换、预存骰、持续区域、派生属性、持续任务、材料、复活、成长等的范围及明确限制见[通用子机制说明](RULE-LIFECYCLES.zh-CN.md)。正式定义仍为14份；机制测试不作为批量内容发布。

`check_live_rules.py` 和执行器接口返回 `capabilities` 分类摘要，以及每份定义的 `execution_ready`／`unsupported`。注册了分类入口不表示该分类全部变体已支持。缺失适配的主动定义在扣费前拒绝，被动定义不注册。未迁移法术继续由原有专用处理器负责其已有规则，不能假设所有旧流程已发出新模板事件。
