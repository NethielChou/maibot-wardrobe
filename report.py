"""纯文本播报（不依赖图片，渲染失败时兜底）。

对齐 futures 的 report.py 原则：短、可核对、必要时说明降级原因。
注意：**卡片图里不加 emoji**（渲染稳定性），emoji 只出现在聊天文字里。
"""

from __future__ import annotations

from typing import Any

from .decision import DISCREET_SLOTS, SLOTS, STYLING
from .icons import item_icon, join_icons, slot_icon
from .visibility import ViewOutfit

# 文字播报用的前缀符号（只用最稳的 emoji，避免生僻字变豆腐块）
ICON = {
    "weather": "🌤",
    "main": "👗",
    "outer": "🧥",
    "feet": "👟",
    "accessory": "💍",
    "prop": "🎒",
    "discreet": "🩲",
    "reason": "💭",
    "wardrobe": "🗄",
    "new": "✨",
    "discard": "🗑",
    "gift": "🎁",
}

# 天气 → 对应 emoji
_WEATHER_ICON = [
    (("雷",), "⛈"),
    (("雪",), "❄️"),
    (("雨", "毛毛雨", "阵雨"), "🌧"),
    (("晴间多云", "多云"), "⛅"),
    (("晴",), "☀️"),
    (("雾",), "🌫"),
    (("阴",), "☁️"),
]


def weather_icon(text: str) -> str:
    """按天气描述挑一个 emoji。"""

    for keys, icon in _WEATHER_ICON:
        if any(key in str(text) for key in keys):
            return icon
    return ICON["weather"]


# 每个衣柜类目专属的图标（类目行用）；具体物品用 icons.item_icon 按名字匹配
def _slot_icon(slot: str) -> str:
    """类目默认图标。"""

    return slot_icon(slot)


def slot_label(slot: str) -> str:
    return SLOTS.get(slot, (slot,))[0]


# 贴身层颜色/图标现在直接来自 project() 附加的 `slot` 字段，
# 不再靠品名关键词猜槽位（旧实现脆弱：新品名一律误判成 panties）。


def _entry_slot(entry: dict[str, Any], fallback: str = "panties") -> str:
    """取单件的真实槽位。

    `visibility.project()` 会给隐私层每件补 `slot`；
    非隐私槽位走 `slots` 字典时自带 key，不需要这个。
    """

    slot = str(entry.get("slot") or "").strip()
    return slot if slot in SLOTS else fallback


def format_outfit(view: ViewOutfit, *, weather_text: str = "") -> str:
    """把投影结果排成聊天可读的文本。

    **每个槽位独占一行**（上衣/下装分开、袜子/鞋子分开、
    文胸/内裤/打底各自分开），方便一眼看清整体结构。
    """

    lines: list[str] = []
    if weather_text:
        lines.append(f"{weather_icon(weather_text)} {weather_text}")

    slots = view.slots

    def one(key: str, title: str) -> None:
        """单件槽位输出一行。"""

        value = slots.get(key)
        if not value:
            return
        entry = value[0] if isinstance(value, list) else value
        if not isinstance(entry, dict):
            return
        name = str(entry.get("name", "")).strip()
        if not name:
            return
        lines.append(f"{item_icon(name, key)} {title}：{name}")

    def _multi_line(key: str, title: str) -> None:
        """可多件槽位合并成一行（图标拼接 + 顿号分隔的品名）。"""

        value = slots.get(key)
        if not value:
            return
        entries = value if isinstance(value, list) else [value]
        pairs = [
            (str(e.get("name", "")), item_icon(str(e.get("name", "")), key))
            for e in entries if isinstance(e, dict)
        ]
        pairs = [(n, i) for n, i in pairs if n]
        if pairs:
            lines.append(
                f"{join_icons([i for _n, i in pairs])} {title}：{'、'.join(n for n, _i in pairs)}"
            )

    # ── 一件式 / 套装：单独占一行 ──
    one("onepiece", "全身装")
    one("set", "套装")

    # ── 上衣、下装各自一行 ──
    one("top", "上衣")
    one("bottom", "下装")

    # ── 外套 ──
    one("outer", "外套")

    # ── 袜子、鞋子各自一行 ──
    one("socks", "袜子")
    one("shoes", "鞋子")

    # ── 假发 / 眼镜：单件，各自一行 ──
    one("wig", "假发")
    one("eyewear", "眼镜")

    # ── 首饰 / 配饰 / 随身：可多件，各自一行 ──
    for key, title in (("jewelry", "首饰"), ("accessory", "配饰"), ("prop", "随身")):
        _multi_line(key, title)

    # ── 嵌入结构 / 化妆品 / 香水（v0.3.0 新增，选填）──
    _multi_line("implant", "嵌入")
    _multi_line("cosmetics", "妆品")
    one("perfume", "香水")

    # ── 贴身层：每件独占一行（槽位来自 project() 附加的 slot 字段） ──
    label = view.discreet_label()
    if view.effective_mode == "full" and view.discreet_items:
        for entry in view.discreet_items:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name", "")).strip()
            if not name:
                continue
            slot_key = _entry_slot(entry)
            lines.append(f"{item_icon(name, slot_key)} {slot_label(slot_key)}：{name}")
    elif label:
        lines.append(f"🔒 贴身层：{label}")

    # ── 今日妆造：四个字段各自一行，非空才输出（不是隐私层，但同样走投影）──
    if view.has_styling():
        for key, icon in (("hair", "💇"), ("hair_color", "🎨"),
                          ("makeup", "💄"), ("scent", "🌿")):
            value = str(view.styling.get(key) or "").strip()
            if value:
                title = STYLING.get(key, (key,))[0]
                lines.append(f"{icon} {title}：{value}")

    if view.reason:
        lines.append(f"{ICON['reason']} {view.reason}")

    return "\n".join(lines)


def format_wardrobe(items: list[Any], *, total_limit: int = 0,
                    slot: str = "", page: int = 1,
                    discreet: str = "count") -> str:
    """衣柜清单。

    无 slot  → 分类计数概览（不逐件列举，避免刷屏）
    有 slot  → 该类目下的明细，最多 20 件，支持分页

    Args:
        discreet: 隐私层处理 —— "full" 显示明细 / "count" 只报件数 / "off" 完全不提
    """

    if not items:
        return "衣柜还是空的～先去 /衣橱 穿一身吧"

    # 隐私层单独处理，绝不混进普通清单
    discreet_slots = set(DISCREET_SLOTS)
    if discreet == "off":
        items = [it for it in items if it.slot not in discreet_slots]
    discreet_items = [it for it in items if it.slot in discreet_slots]

    grouped: dict[str, list[Any]] = {}
    for item in items:
        if discreet != "full" and item.slot in discreet_slots:
            continue
        grouped.setdefault(item.slot, []).append(item)

    # 指定了类目 → 展开明细（先按槽位过滤，避免把别的类目也列出来）
    if slot:
        if slot in discreet_slots and discreet != "full":
            label = SLOTS.get(slot, (slot,))[0]
            count = len([it for it in discreet_items if it.slot == slot])
            if count == 0:
                return f"衣柜里没有「{label}」这一类。"
            return f"{ICON['discreet']} {label}：已穿 {count} 件 · 明细不展示"

        bucket = [it for it in items if it.slot == slot]
        if not bucket:
            label = SLOTS.get(slot, (slot,))[0]
            return f"衣柜里没有「{label}」这一类。"
        bucket.sort(key=lambda it: (-it.wear_count, it.last_worn))
        page_size = 20
        pages = max(1, (len(bucket) + page_size - 1) // page_size)
        page = max(1, min(page, pages))
        start = (page - 1) * page_size
        rows = bucket[start:start + page_size]
        lines = [f"{ICON['wardrobe']} {SLOTS[slot][0]}（共 {len(bucket)} 件）"]
        for it in rows:
            mark = " ★" if it.signature else ""
            count = f" · 穿过 {it.wear_count} 次" if it.wear_count > 1 else ""
            color = f"（{it.color}）" if it.color else ""
            lines.append(f"  · {item_icon(it.name, it.slot)} {it.name}{color}{count}{mark}")
        if pages > 1:
            lines.append(f"▸ 第 {page}/{pages} 页；下一页：/衣橱 衣柜 {slot} {page + 1}")
        return "\n".join(lines)

    # 无 slot → 分类计数概览（一行一类 + 每类一个表情）
    header = f"{ICON['wardrobe']} 衣柜一共 {len(items)} 件"
    if total_limit:
        header += f"（上限 {total_limit}）"

    lines = [header]
    for key, (label, _multi, _required, is_discreet) in SLOTS.items():
        if is_discreet and discreet != "full":
            continue
        bucket = grouped.get(key)
        if not bucket:
            continue
        lines.append(f"{_slot_icon(key)} {label} {len(bucket)}")

    # 常穿 Top 5：只统计衣着类，且**排除隐私层**（避免泄露）
    # 注意：这里的数字是「穿过几次」，不是「有几件」——写清楚避免和上面的分类计数混淆。
    worn_items = [
        it for it in items
        if it.slot not in {"accessory", "prop"} | discreet_slots and it.wear_count > 1
    ]
    worn_items.sort(key=lambda it: (-it.wear_count, it.last_worn))
    if worn_items:
        lines.append("")
        lines.append(f"{ICON['new']} 常穿（括号里是穿过的次数）")
        for it in worn_items[:5]:
            lines.append(f"{item_icon(it.name, it.slot)} {it.name}（{it.wear_count} 次）")

    # 隐私层单独一行，只报件数
    if discreet == "count" and discreet_items:
        lines.append("")
        lines.append(f"{ICON['discreet']} 贴身层 {len(discreet_items)} 件（明细不展示）")

    # 提示怎么展开
    slots_with_items = [k for k in SLOTS if grouped.get(k) and
                        not (SLOTS[k][3] and discreet != "full")]
    if slots_with_items:
        labels = "、".join(SLOTS[k][0] for k in slots_with_items[:6])
        lines.append("")
        lines.append(f"▸ 看明细：/衣橱 衣柜 <类目>（可选：{labels}）")

    return "\n".join(lines)


def slot_by_name(name: str) -> str:
    """把用户输入的中文类目名映射回槽位 key。"""

    text = str(name or "").strip()
    if not text:
        return ""
    # 直接是 key
    if text in SLOTS:
        return text
    # 中文名精确匹配
    for key, (label, *_rest) in SLOTS.items():
        if label == text:
            return key
    # 包含匹配（如「上衣类」「衬衫」→ 上衣）
    for key, (label, *_rest) in SLOTS.items():
        if label in text or text in label:
            return key
    alias = {
        "衬衫": "top", "T恤": "top", "毛衣": "top", "外套类": "outer",
        "裙子": "bottom", "裤子": "bottom", "裤": "bottom", "裙": "bottom",
        "连衣裙": "onepiece", "鞋": "shoes", "袜": "socks",
        "饰品": "accessory", "道具": "prop", "包": "prop", "伞": "prop",
        "内衣": "panties",
    }
    return alias.get(text, "")


def format_pending(pending: list[dict[str, Any]]) -> str:
    """待批准丢弃清单。"""

    if not pending:
        return f"{ICON['discard']} 没有待批准的丢弃请求。"
    lines = [f"{ICON['discard']} 待批准丢弃（{len(pending)} 件）："]
    for row in pending:
        lines.append(f"  · {row.get('item_name', '')}（{row.get('item_id', '')}）")
    lines.append("▸ 用 /衣橱 批准 <编号> 或 /衣橱 驳回 处理。")
    return "\n".join(lines)


def format_degraded(reason: str, weather_text: str = "") -> str:
    """生成/渲染失败时的兜底文本。"""

    parts = []
    if weather_text:
        parts.append(f"{weather_icon(weather_text)} {weather_text}")
    parts.append(f"😵 今天没能挑好衣服（{reason}），还穿着昨天那身。")
    return "\n".join(parts)


def with_reason(text: str, reason: str) -> str:
    """在穿搭正文后追加理由行（带 💭 前缀）。"""

    if not reason:
        return text
    return f"{text}\n{ICON['reason']} {reason}"