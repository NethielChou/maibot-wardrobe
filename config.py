"""配置模型。

对齐本机 futures/fx 插件的写法：`PluginConfigBase` + `Field`，
所有字段必须有默认值，`plugin.config_version` 必须声明。
"""

from __future__ import annotations

import re
from typing import Any, Literal

from maibot_sdk import Field, PluginConfigBase


def _split_ids(value: Any) -> set[str]:
    """把 "123, 456 789" 或列表解析成去重的 ID 集合。"""

    if value is None:
        return set()
    items: list[str] = []
    if isinstance(value, (list, tuple, set)):
        items = [str(v) for v in value]
    else:
        items = re.split(r"[,，\s;；]+", str(value))
    return {item.strip() for item in items if item.strip()}


# 本机聊天的平台标识（内部常量，不对用户暴露）。
# 宿主的 is_local_operator() 只认 bot_console，而 WebUI 聊天室的 platform 是 internal，
# 所以插件必须自己认这几个值，否则用户在启动器里跟麦麦说话会被当成外人。
_LOCAL_PLATFORMS: frozenset[str] = frozenset({
    "internal",      # 启动器内置 WebUI 聊天室（用户日常用的）
    "webui",         # 插件自定义网页
    "bot_console",   # 宿主命令行控制台
    "maisaka_cli",   # Maisaka 命令行
})


class PluginSection(PluginConfigBase):
    """插件基础设置。"""

    __ui_label__ = "插件设置"
    __ui_icon__ = "settings"

    config_version: str = Field(default="1.0.0", description="配置版本，请勿手改")
    enabled: bool = Field(
        default=True,
        description="是否启用衣橱",
        json_schema_extra={"label": "启用衣橱"},
    )
    auto_daily: bool = Field(
        default=True,
        description="每天自动换一身（跨日后第一次被问到时生成，不会重复消耗模型）",
        json_schema_extra={"label": "每天自动换装"},
    )


class WeatherSection(PluginConfigBase):
    """天气设置。"""

    __ui_label__ = "天气"
    __ui_icon__ = "cloud-sun"

    enabled: bool = Field(
        default=True,
        description="是否参考天气决定穿搭；关闭后只按季节和人设",
        json_schema_extra={"label": "参考天气"},
    )
    location_mode: Literal["real", "virtual"] = Field(
        default="real",
        description=(
            "地点模式：real = 查真实天气（下面填城市）；"
            "virtual = 用你虚构的地点，真实天气接口不参与，"
            "天气由你下面手工指定（适合异世界/赛博/奇幻人设）"
        ),
        json_schema_extra={"label": "地点模式"},
    )
    city: str = Field(
        default="",
        description=(
            "城市名，如「杭州」「Sydney」。留空则不查天气，只按季节处理。"
            "季节会按该城市的纬度自动判断（南半球自动错半年）"
        ),
        json_schema_extra={"label": "城市", "placeholder": "杭州"},
    )
    timezone: str = Field(
        default="",
        description=(
            "时区（IANA 名称，如 Asia/Shanghai、Australia/Sydney）。"
            "留空则用城市自动解析到的时区；「今天」按此时区的日期计算"
        ),
        json_schema_extra={"label": "时区", "placeholder": "Asia/Shanghai"},
    )
    virtual_place: str = Field(
        default="",
        description=(
            "【虚拟地点名】仅在「地点模式 = 虚构」时使用。"
            "如「雾隐谷」「第七区」「星落城」，会写进提示词让麦麦知道自己在哪"
        ),
        json_schema_extra={"label": "虚拟地点名", "placeholder": "雾隐谷"},
    )
    virtual_weather: str = Field(
        default="",
        description=(
            "【虚拟天气】仅在「地点模式 = 虚构」时使用，自由描述，"
            "如「常年飘着细雨，空气里有铁锈味」「双月同天，气温骤降」。"
            "会原样写进提示词，不会被当成真实气象数据校验"
        ),
        json_schema_extra={"label": "虚拟天气描述", "placeholder": "常年飘着细雨"},
    )
    virtual_season: Literal["auto", "春", "夏", "秋", "冬", "全年温和"] = Field(
        default="auto",
        description=(
            "【虚拟季节】仅虚构模式使用。auto = 按纬度自动推断；"
            "选了具体季节就固定用它，不再按纬度算"
        ),
        json_schema_extra={"label": "虚拟季节"},
    )
    sense: Literal["auto", "human", "mild", "immune"] = Field(
        default="auto",
        description=(
            "天气敏感度：auto=按人设自动判断；"
            "human=和人类一样怕冷怕热；"
            "mild=有一点感觉但不严格；"
            "immune=不受天气影响（机器人/幽灵等），天气只作参考不强制"
        ),
        json_schema_extra={"label": "天气敏感度"},
    )
    enforce_weather: bool = Field(
        default=True,
        description=(
            "【天气硬约束】开启后，天气不合适会拒绝这身穿搭并要求重选"
            "（比如 0°C 只穿短袖会被拦下）。"
            "关闭后天气仍然会写进提示词影响麦麦的选择，但不再强制拦截，"
            "怎么穿完全由麦麦自己决定。"
        ),
        json_schema_extra={"label": "启用天气硬约束"},
    )
    cache_hours: float = Field(
        default=2.0,
        description="天气缓存时长（小时），避免频繁请求",
        json_schema_extra={"label": "缓存时长", "step": 0.5},
    )
    timeout_seconds: float = Field(
        default=8.0,
        description="天气请求超时（秒）；超时后按季节降级",
        json_schema_extra={"label": "请求超时"},
    )


class DisplaySection(PluginConfigBase):
    """展示设置。"""

    __ui_label__ = "展示"
    __ui_icon__ = "palette"

    theme: Literal["retro", "soft"] = Field(
        default="retro",
        description="卡片主题：retro 复古街机（对齐启动器 future-retro）/ soft 柔和",
        json_schema_extra={"label": "卡片主题"},
    )
    discreet_display: Literal["auto", "always", "count_only", "never"] = Field(
        default="auto",
        description=(
            "【内衣等贴身层的总开关】这一项决定“允许显示到什么程度”，"
            "下面两项再按群聊/私聊分别收窄。\n"
            "auto = 按渠道各自决定（私聊明细、群聊件数）\n"
            "always = 允许显示明细（还受下面分渠道设置约束）\n"
            "count_only = 已确认渠道只说件数；无法确认渠道时完全隐藏\n"
            "never = 完全隐藏，连件数都不提（最高优先级，下面两项失效）"
        ),
        json_schema_extra={
            "label": "贴身层：总开关",
            "choices_labels": {
                "auto": "自动（按下面分渠道）",
                "always": "允许明细",
                "count_only": "只说件数",
                "never": "完全隐藏",
            },
        },
    )
    discreet_in_group: Literal["follow", "detail", "count", "hidden"] = Field(
        default="follow",
        description=(
            "【群聊里的贴身层】\n"
            "follow = 跟随总开关（推荐）\n"
            "detail = 群里也显示明细\n"
            "count = 群里只说件数\n"
            "hidden = 群里完全不提"
        ),
        json_schema_extra={
            "label": "群里怎么显示",
            "choices_labels": {
                "follow": "跟随总开关",
                "detail": "显示明细",
                "count": "只说件数",
                "hidden": "完全隐藏",
            },
        },
    )
    discreet_in_private: Literal["follow", "detail", "count", "hidden"] = Field(
        default="follow",
        description=(
            "【私聊里的贴身层】\n"
            "follow = 跟随总开关（推荐）\n"
            "detail = 私聊显示明细\n"
            "count = 私聊只说件数\n"
            "hidden = 私聊完全不提"
        ),
        json_schema_extra={
            "label": "私聊怎么显示",
            "choices_labels": {
                "follow": "跟随总开关",
                "detail": "显示明细",
                "count": "只说件数",
                "hidden": "完全隐藏",
            },
        },
    )
    show_card: bool = Field(
        default=True,
        description="是否发送穿搭卡片图；关闭后只发文字",
        json_schema_extra={"label": "发送卡片图"},
    )
    use_forward: bool = Field(
        default=True,
        description="多条信息合并转发；关闭后逐条发送",
        json_schema_extra={"label": "合并转发"},
    )


class DiscardSection(PluginConfigBase):
    """丢弃设置。"""

    __ui_label__ = "丢弃与淘汰"
    __ui_icon__ = "trash-2"

    mode: Literal["self", "admin", "protected"] = Field(
        default="self",
        description=(
            "谁能丢衣服："
            "self=麦麦自己就能丢（管理员当然也能）；"
            "admin=麦麦想丢要管理员在群里发 /衣橱 批准；"
            "protected=禁止丢弃，只有管理员能强行丢"
        ),
        json_schema_extra={"label": "丢弃权限"},
    )
    protect_given: bool = Field(
        default=True,
        description="主人送的衣服额外保护（麦麦不能直接丢）",
        json_schema_extra={"label": "保护主人送的"},
    )
    protect_signature: bool = Field(
        default=True,
        description="标志性单品额外保护",
        json_schema_extra={"label": "保护标志款"},
    )
    max_items: int = Field(
        default=500,
        description="衣柜容量上限；超出后自动淘汰穿得最少、最久没穿的",
        json_schema_extra={"label": "容量上限", "step": 10},
    )
    trim_to: int = Field(
        default=480,
        description="触发淘汰后回落到多少件（留缓冲，避免每次都触发）",
        json_schema_extra={"label": "淘汰后保留", "step": 10},
    )


class GenerationSection(PluginConfigBase):
    """生成设置。"""

    __ui_label__ = "生成"
    __ui_icon__ = "sparkles"

    task_name: str = Field(
        default="utils",
        description="生成穿搭使用的模型任务名（utils 快且实例必配）",
        json_schema_extra={"label": "模型任务"},
    )
    temperature: float = Field(
        default=0.8,
        description="生成温度；越高越有变化，越低越稳定",
        json_schema_extra={"label": "温度", "step": 0.1},
    )
    max_tokens: int = Field(
        default=1800,
        description=(
            "生成最大 token 数。槽位增至 19 个 + 4 个妆造字段后，"
            "1200 容易把 JSON 尾部截断，默认提到 1800"
        ),
        json_schema_extra={"label": "最大 token", "step": 100},
    )
    timeout_ms: int = Field(
        default=45000,
        description="生成超时（毫秒）",
        json_schema_extra={"label": "超时", "step": 1000},
    )
    retry_on_invalid: int = Field(
        default=1,
        description="生成结果不合法（JSON 错/违反硬约束）时重试次数",
        json_schema_extra={"label": "重试次数"},
    )
    ai_autonomy: Literal["free", "admin_only"] = Field(
        default="free",
        description=(
            "【麦麦自己换装的权限】麦麦可以在聊天中自己决定换一身。"
            "free = 群里任何人都能通过对话让她换（默认，推荐：她是人的话本来就会自己换衣服）；"
            "admin_only = 只有管理员 QQ 号能让她换，其他人只能看。"
            "注意：这条只管「麦麦自己换」，/衣橱 干涉、丢弃、送衣等管理命令始终要管理员。"
        ),
        json_schema_extra={"label": "麦麦自主换装"},
    )
    proactive_push: bool = Field(
        default=False,
        description="是否定时主动播报今天穿什么（默认关，避免打扰）",
        json_schema_extra={"label": "主动播报"},
    )
    proactive_time: str = Field(
        default="08:00",
        description="主动播报时间，24 小时制 HH:MM",
        json_schema_extra={"label": "播报时间", "placeholder": "08:00"},
    )



class LinkageSection(PluginConfigBase):
    """与其他插件的联动。

    三个开关各自独立，**默认全部关闭**。
    关闭时衣橱完全不访问其他插件，行为与之前版本一致。
    """

    __ui_label__ = "插件联动"
    __ui_icon__ = "plug"

    follow_mai_life: bool = Field(
        default=False,
        description=(
            "读取「麦生活」插件的城市与时区，用来判断季节和查天气。"
            "需要麦生活 v1.28.0 或更高版本；读不到时自动回落到下面「天气」里"
            "手动配置的城市。"
        ),
        json_schema_extra={"label": "读取麦生活的位置"},
    )
    follow_mai_weave: bool = Field(
        default=False,
        description=(
            "读取「麦织」插件的生活状态：当前所在地点、在做什么、是睡是醒、"
            "体力和压力、以及它已经查好的天气。可以让她穿得贴合当前生活场景。"
            "需要麦织 v0.13.5 或更高版本；读不到时自动回落。"
        ),
        json_schema_extra={"label": "读取麦织的生活状态"},
    )
    share_outfit: bool = Field(
        default=False,
        description=(
            "允许其他插件（如麦生活的生图）读取今日穿搭。"
            "**只给公开衣物**：主穿搭、鞋袜、饰品、假发眼镜、妆品、携带物；"
            "内衣等贴身层永远不会出现在这个接口里，"
            "也不给搭配手记等自由文本。"
        ),
        json_schema_extra={"label": "允许他插件读取今日穿搭"},
    )

class NotifySection(PluginConfigBase):
    """管理员。

    只暴露两个概念，和用户的心智模型一致：
    1. **管理员 QQ 号** —— 在真实 QQ 群里谁能管理；
    2. **本机聊天默认为管理员** —— 在启动器的聊天窗口里，你就是主人。
    """

    __ui_label__ = "管理员"
    __ui_icon__ = "shield-check"

    private_user_ids: str = Field(
        default="",
        description=(
            "在真实 QQ 群里，只有这些号能换装、丢弃、干涉、送衣（其他人只能看）。"
            "多个用逗号或空格分隔，如：123456789, 987654321"
        ),
        json_schema_extra={"label": "管理员 QQ 号", "placeholder": "123456789"},
    )
    local_operator_is_admin: bool = Field(
        default=True,
        description=(
            "开启后，在启动器的聊天窗口里跟麦麦说话的人可以直接换装、丢弃、干涉、送衣，"
            "不用另外配 QQ 号。关掉后，本机聊天也必须有管理员 QQ 号才能管理。"
        ),
        json_schema_extra={"label": "本机聊天默认为管理员"},
    )

    def admin_user_ids(self) -> set[str]:
        """解析出管理员 QQ 号集合。"""

        return _split_ids(self.private_user_ids)

    def local_platforms(self) -> set[str]:
        """本机聊天的平台标识（内部常量，不对用户暴露）。

        这些是宿主内部给「本机来源」打的 platform 值，用户不需要知道。
        - ``internal``    : 启动器内置 WebUI 聊天室（用户日常用的就是它）
        - ``webui``       : 插件的自定义网页
        - ``bot_console`` : 宿主命令行控制台
        - ``maisaka_cli`` : Maisaka 命令行
        """

        return set(_LOCAL_PLATFORMS)


class WardrobeConfig(PluginConfigBase):
    """衣橱插件完整配置。"""

    plugin: PluginSection = Field(default_factory=PluginSection)
    weather: WeatherSection = Field(default_factory=WeatherSection)
    display: DisplaySection = Field(default_factory=DisplaySection)
    discard: DiscardSection = Field(default_factory=DiscardSection)
    generation: GenerationSection = Field(default_factory=GenerationSection)
    linkage: LinkageSection = Field(default_factory=LinkageSection)
    notify: NotifySection = Field(default_factory=NotifySection)
