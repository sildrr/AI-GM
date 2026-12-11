"""Typed DM commerce/reward tools. Effects and settlement stay server-owned."""

from .models import tool

LINE = dict(
    type="object",
    properties=dict(
        definition_id=dict(type="string"),
        quantity=dict(type="integer", minimum=1, maximum=10000),
    ),
    required=["definition_id", "quantity"],
    additionalProperties=False,
)
LINES = dict(type="array", items=LINE, maxItems=50)
LOOKUP = tool(
    "lookup_items",
    "查询物品目录。奖励、商人库存须使用返回的definition_id；不能靠物品名称推测效果。",
    dict(query=dict(type="string")),
    ["query"],
)
REGISTER = tool(
    "register_item",
    "注册普通自定义任务物品或外观饰品。不能定义自动法术/加值效果；定价为整数铜币，未定价则不能交易。ref稳定，不可静默改写已有定义。",
    dict(
        ref=dict(type="string"),
        name=dict(type="string"),
        description=dict(type="string"),
        base_price_cp=dict(type="integer", minimum=0),
        unit_weight_g=dict(type="integer", minimum=0),
        unit_bulk=dict(type="integer", minimum=0),
        stack_max=dict(type="integer", minimum=1, maximum=10000),
        equipment_slots=dict(type="array", items=dict(type="string")),
        requires_attunement=dict(type="boolean"),
    ),
    ["ref", "name"],
)
TRADE = tool(
    "open_trade",
    "只有玩家提出交易且NPC同意时开放交易界面。merchant_ref稳定；initial_stock含货币且只在首次建立商人时生效，重开不会补货。不得通过此工具扣玩家物品或直接成交。",
    dict(
        merchant_ref=dict(type="string"),
        merchant_name=dict(type="string"),
        actor_id=dict(type="string"),
        initial_stock=LINES,
    ),
    ["merchant_ref", "merchant_name", "actor_id"],
)
QUEST = tool(
    "record_quest",
    "登记已向玩家交代的任务及明确约定的报酬。completion 在完成时自动发放；delivery 等日后实际交付。items_each 为每名队员各得的物品或金币，allocations 为指定分配，两者二选一。尚无明确承诺时省略 reward。",
    dict(quest_ref=dict(type="string"), name=dict(type="string"), reward=dict(
        type="object",
        properties=dict(
            trigger=dict(type="string", enum=["completion", "delivery"]),
            items_each=LINES,
            allocations=dict(type="array", minItems=1, maxItems=8, items=dict(
                type="object", properties=dict(recipient_id=dict(type="string"), items=LINES),
                required=["recipient_id", "items"], additionalProperties=False,
            )),
            xp_each=dict(type="integer", minimum=1, maximum=1000000),
        ),
        required=["trigger"], additionalProperties=False,
    )),
    ["quest_ref", "name"],
)
COMPLETE = tool(
    "complete_quest",
    "玩家实际完成已记录任务后标记完成，返回的任务ID可用于grant_rewards。不能凭空完成任务。",
    dict(quest_ref=dict(type="string")),
    ["quest_ref"],
)
REWARD = tool(
    "grant_rewards",
    "为一次胜利或已完成任务提交完整奖励分配。source.id使用服务器提供的遭遇ID或任务ID。allocations中每名接收者填写一次，同一来源只结算一次。金币用coin-gp，容量不足保留为待领取战利品。",
    dict(
        source=dict(
            type="object",
            properties=dict(
                type=dict(type="string", enum=["battle", "quest"]),
                id=dict(type="string"),
            ),
            required=["type", "id"],
            additionalProperties=False,
        ),
        allocations=dict(
            type="array",
            minItems=1,
            maxItems=8,
            items=dict(
                type="object",
                properties=dict(recipient_id=dict(type="string"), items=LINES),
                required=["recipient_id", "items"],
                additionalProperties=False,
            ),
        ),
        reason=dict(type="string"),
    ),
    ["source", "allocations", "reason"],
)
EXPERIENCE = tool(
    "grant_experience",
    "战斗胜利或已完成任务的经验奖励。xp_each是每名队员各获得的XP，不是队伍总额；包含真人、AI和离线角色。同一来源经验只发一次，与物品奖励独立去重。服务器自动升级，必须等待玩家确认后推进。先完成物品奖励，最后调用此工具。",
    dict(
        source=REWARD["function"]["parameters"]["properties"]["source"],
        xp_each=dict(type="integer", minimum=1, maximum=1000000),
        reason=dict(type="string"),
    ),
    ["source", "xp_each", "reason"],
)
TOOLS = [LOOKUP, REGISTER, TRADE, QUEST, COMPLETE, REWARD, EXPERIENCE]
AFTERMATH_TOOLS = [LOOKUP, REGISTER, COMPLETE, REWARD, EXPERIENCE]
NAMES = {t["function"]["name"] for t in TOOLS}
PROMPT = """\n物品、装备、货币统一由服务器持有实例管理。物品定义和价格先lookup_items查询；未列出的普通任务物品先register_item，只能添加描述或外观，不能编造自动特效。不得通过dnd_resolve/inventory或equipment凭空生成资产。实际完成任务用record_quest记录的ref调用complete_quest；战斗胜利或任务完成后用grant_rewards按真实来源发奖。source.id使用战斗encounter_id或已完成任务ID。重复来源不会重复发奖，容量不足会进入待领取战利品。玩家请求交易且NPC愿意时调用open_trade，指定提出交易的角色actor_id和稳定merchant_ref。只有首次创建商人才提供initial_stock，须包括商人的现金货币；价格从目录读取。返回waiting_for_trade时停止推进，等玩家成交或关闭窗口。"""

PROMPT += "\n经验奖励调用grant_experience，source与物品奖励相同但独立去重，xp_each表示每名队员各得的经验。先结算物品奖励，再发经验；奖励以服务器结果为准，不得通过dnd_resolve的xp/level_up修改经验等级。服务器自动按经验门槛升级。返回waiting_for_confirmation后仅说明奖励与升级摘要并停止，等待角色确认，不继续剧情、不再开战或检定。"
PROMPT += "\n委托谈妥时立即用 record_quest 持久登记报酬及发放时机。约定交货即付，用 reward.trigger=completion（每人10金币为 items_each:[{definition_id:coin-gp,quantity:10}]），到账由服务器随任务完成处理。另约日后筹齐、找指定人领取等，填 delivery，实际交付时再核销。不要重复提交这些已登记的报酬。未事先登记的临时奖励只在实际交付时结算。"
