# 正式执行规则目录

执行器递归读取本目录的 `**/*.rule.json`。目录用于维护和查找，能力资格由定义与角色数据决定：共享风格不会因为位于 shared 就自动授予所有角色。

| 目录 | 用途 |
|---|---|
| `shared/actions/` | 通用动作 |
| `shared/spells/` | 法术，按职业准备与授予规则使用 |
| `shared/fighting-styles/` | 多职业共享的战斗风格 |
| `shared/feats/` | 其他共享专长 |
| `<class>/core/` | 职业基础特性 |
| `<class>/<subclass>/` | 子职特性 |

现有文件已按此结构归档，去掉文件名的 `batch01-` 前缀，统一使用连字符。`definition.id`、`source_entry` 和既有命令别名保持不变；不要通过改 ID 来改展示名称。

所有文件的标准位置由 `app/rule_paths.py` 的 `relative_path()` 决定；历史首批生成器也使用它。新增规则可以直接填写 JSON，无须加入历史批次脚本。

## 三类执行入口

| 类别 | binding.op | triggers.event | 执行方式 |
|---|---|---|---|
| 主动能力 | `feature` / `cast` / `action` | `activate` | 控制者声明使用，服务器校验后执行 |
| 时机能力 | `event` | 已支持的战斗或检定事件 | 服务器派发，可按模板询问是否使用 |
| 持续被动 | `passive` | `passive_sync` | 获得资格后安装永久效果，丧失资格时移除 |

`passive_sync` 是被动同步器的专用入口声明，不是 AI 或玩家发送的战斗事件。被动模板使用 `id: grant`，对应程序填写 `trigger: grant`。执行器禁止玩家通过主动规则意图调用它。

当前被动安装程序只允许自身、无成本、永久的派生属性或感知效果，不支持主动成本、可选窗口或隐含时机。派生节点可填写 `conditions`，每次刷新根据当前装备等上下文判断；如防御风格仅穿甲时 +1 AC。省略 conditions 表示无附加条件。

既有存档需要的旧规则快照仍独立保留，新目录不会改变旧快照的文件位置或 ID。

战士进度见 [fighter/README.md](fighter/README.md)，详细生命周期与当前限制见 [项目说明](../../../../../docs/RULE-ORGANIZATION.zh-CN.md)。

通用动作现有12份定义（包含疾走、攻击及摇醒生物），使用方式及边界见[通用动作说明](../../../../../docs/COMMON-ACTIONS.zh-CN.md)。攻击已统一到 action.attack，旧命令保留兼容；施法、急救和起立使用对应入口。
