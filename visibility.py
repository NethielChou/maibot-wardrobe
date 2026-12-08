"""按接收方构造衣橱的聊天、图卡、库存及公开 API 视图。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from .decision import DISCREET_SLOTS, SLOTS, STYLING
from .wardrobe_palette import COLOR_HEX, PALETTE_WEIGHT

DiscreetMode = Literal["auto", "always", "count_only", "never"]
Channel = Literal["group", "private", "unknown"]


def detect_channel(*, group_id: str = "", is_private: bool = False) -> Channel:
    """从工具/命令参数推断渠道。"""

    if str(group_id or "").strip():
        return "group"
    if is_private:
        return "private"
    return "unknown"


def resolve_mode(mode: DiscreetMode, channel: Channel) -> Literal["off", "count", "full"]:
    """配置档位 + 渠道 → 实际生效的三态（内部仍用 off/count/full）。"""

    if channel not in {"group", "private"} or mode not in {"auto", "always", "count_only", "never"}:
        return "off"
    if mode == "always":
        return "full"
    if mode == "count_only":
        return "count"
    if mode == "never":
        return "off"
    # auto
    if channel == "private":
        return "full"
    if channel == "group":
        return "count"
    return "off"


# 分渠道档位 → 三态；follow 表示跟随总开关（返回 None）
_PER_CHANNEL: dict[str, Literal["off", "count", "full"] | None] = {
    "follow": None,
    "detail": "full",
    "count": "count",
    "hidden": "off",
}

# 三态的宽松程度，用于「只能收窄、不能放宽」的比较
_RANK: dict[str, int] = {"off": 0, "count": 1, "full": 2}


def resolve_mode_scoped(
    mode: DiscreetMode,
    channel: Channel,
    *,
    group_pref: str = "follow",
    private_pref: str = "follow",
) -> Literal["off", "count", "full"]:
    """总开关 + 分渠道设置 → 最终三态。

    规则（与适配器设置的心智一致）：

    1. **总开关是上界**。``never`` 直接全关，分渠道设置无效。
    2. **分渠道只能收窄，不能放宽**。比如总开关是 ``count_only``，
       私聊设成 ``detail`` 也只给件数——不然总开关就形同虚设。
    3. ``follow`` = 完全跟随总开关在该渠道的默认行为。
    """

    base = resolve_mode(mode, channel)

    if mode == "never":
        return "off"

    pref = group_pref if channel == "group" else private_pref
    if channel == "unknown":
        # 未知渠道永远最保守，不看分渠道设置
        return base

    target = _PER_CHANNEL.get(str(pref or "follow"), None)
    if target is None:
        return base if pref == "follow" else "off"

    # 只能收窄：取两者中更保守的那个
    return target if _RANK[target] <= _RANK[base] else base


@dataclass
class ViewOutfit:
    """经过过滤的穿搭投影。**这是唯一允许外传的形态。**"""

    slots: dict[str, Any] = field(default_factory=dict)
    effective_mode: Literal["off", "count", "full"] = "off"
    channel: Channel = "unknown"
    discreet_count: int = 0
    discreet_items: list[dict[str, Any]] = field(default_factory=list)
    reason: str = ""
    # 每日妆造（发型/化妆）。非隐私层，但同样要经过本投影才能外传。
    styling: dict[str, str] = field(default_factory=dict)

    @property
    def total(self) -> int:
        """可对外的总件数；off 档不含隐私层。"""

        n = sum(len(v) if isinstance(v, list) else 1 for k, v in self.slots.items() if v)
        if self.effective_mode == "full":
            n += len(self.discreet_items)
        elif self.effective_mode == "count":
            n += self.discreet_count
        return n

    @property
    def total_without_discreet(self) -> int:
        """不含隐私层的件数（off 档也用这个，避免反推）。"""

        return sum(len(v) if isinstance(v, list) else 1 for k, v in self.slots.items() if v)

    def discreet_label(self) -> str:
        if self.effective_mode == "off":
            return ""
        if self.effective_mode == "count":
            return f"已穿 {self.discreet_count} 件 · 明细不展示"
        return ""

    def visible_names(self) -> list[str]:
        """允许被引用的单品名（模型摘要只能用这个）。**不含妆造**。"""

        names: list[str] = []
        for slot in SLOTS:
            value = self.slots.get(slot)
            if not value:
                continue
            entries = value if isinstance(value, list) else [value]
            for entry in entries:
                if isinstance(entry, dict) and entry.get("name"):
                    names.append(str(entry["name"]))
        if self.effective_mode == "full":
            for entry in self.discreet_items:
                if entry.get("name"):
                    names.append(str(entry["name"]))
        return names

    def has_styling(self) -> bool:
        """今天有没有妆造可展示。"""

        return bool(self.styling)


# 常量同时充当允许公开的槽位和展示词表。名称只用于选择已有词条；
# detail、手记、规则及整段妆造文本都没有进入受限视图的路径。
_PUBLIC_SHAPES = {
    "top": ("针织开衫", "针织短袖衫", "针织衫", "毛衣", "衬衫", "卫衣", "T恤", "背心", "上衣"),
    "bottom": ("百褶裙", "半身裙", "半裙", "短裙", "牛仔裤", "长裤", "短裤", "西裤"),
    "outer": ("针织开衫", "开衫", "大衣", "风衣", "夹克", "西装外套", "羽绒服", "外套"),
    "onepiece": ("连衣裙", "长裙", "旗袍", "褙子", "连体裤"),
    "set": ("女仆套装", "西服套装", "运动套装", "汉服", "套装"),
    "socks": ("连裤袜", "泡泡袜", "大腿袜", "过膝袜", "小腿袜", "长袜", "短袜", "丝袜"),
    "shoes": ("玛丽珍鞋", "高跟鞋", "长靴", "短靴", "运动鞋", "绣花履", "皮鞋", "单鞋", "布鞋"),
    "wig": ("双马尾", "马尾", "短发", "长发", "卷发", "假发"),
    "eyewear": ("墨镜", "眼镜"), "jewelry": ("发簪", "项链", "耳环", "戒指", "手链"),
    "accessory": ("围巾", "帽子", "腰带", "皮带", "手套", "领带", "项圈"),
    "cosmetics": ("唇釉", "口红", "腮红", "眼影"), "perfume": ("香水",),
    "implant": ("机械臂", "义肢", "义体"), "prop": ("雨伞", "长柄伞", "手提包", "书", "玩偶", "杯"),
}
_PRIVATE_NAMES = ("内裤", "底裤", "三角裤", "文胸", "胸罩", "胸衣", "乳贴", "内衣",
                  "衬裤", "衬裙", "私密", "贴身层", "打底内搭", "打底背心", "打底衫",
                  "安全裤", "打底裤", "裤衩", "亵衣", "亵裤")


def _value(item: Any, key: str, default: Any = "") -> Any:
    return item.get(key, default) if isinstance(item, dict) else getattr(item, key, default)


def _shape(slot: str, name: str) -> str:
    return next((shape for shape in _PUBLIC_SHAPES.get(slot, ())
                 if name.casefold().endswith(shape.casefold())), "")


def is_sensitive_item(slot: str, item: Any) -> bool:
    """保护明确标为敏感、旧版错分、或无法辅证归类的礼物。"""
    if slot not in _PUBLIC_SHAPES or _value(item, "is_discreet", False):
        return True
    name = str(_value(item, "name") or "").strip()
    if any(word in name for word in _PRIVATE_NAMES):
        return True
    return _value(item, "source") == "given" and not _shape(slot, name)


def safe_item_fields(slot: str, item: Any) -> dict[str, str]:
    """从可见单品选择受控展示名与色名。调用方先执行可见性检查。"""
    shape = _shape(slot, str(_value(item, "name") or "").strip())
    label = SLOTS[slot][0]
    raw_color = _value(item, "color")
    color = raw_color.strip() if isinstance(raw_color, str) else ""
    if color not in COLOR_HEX:
        stripped = color.removesuffix("色")
        color = stripped if stripped in COLOR_HEX else ""
    return {"name": shape or label, "color": color, "detail": ""}


@dataclass(frozen=True)
class InventoryRow:
    slot: str
    name: str
    color: str
    wear_count: int
    last_worn: str
    signature: bool


def project_inventory(items: list[Any], effective: str) -> tuple[list[InventoryRow], int]:
    rows: list[InventoryRow] = []
    count = 0
    for item in items:
        slot = _value(item, "slot")
        if slot not in _PUBLIC_SHAPES and slot not in DISCREET_SLOTS:
            continue
        if effective != "full" and is_sensitive_item(slot, item):
            count += effective == "count"
            continue
        fields = item if effective == "full" else safe_item_fields(slot, item)
        rows.append(InventoryRow(slot, _value(fields, "name"), _value(fields, "color"),
                                 _value(item, "wear_count", 0), _value(item, "last_worn"),
                                 bool(_value(item, "signature", False))))
    return rows, count


def project_for_mode(
    outfit: dict[str, Any], *, effective: str, channel: Channel = "unknown",
    reason: str = "", styling: dict[str, str] | None = None,
) -> ViewOutfit:
    mode = effective if effective in {"count", "full"} else "off"
    view = ViewOutfit(effective_mode=mode, channel=channel)
    if not isinstance(outfit, dict):
        return view
    for slot in SLOTS:
        if slot not in _PUBLIC_SHAPES and slot not in DISCREET_SLOTS:
            continue
        value = outfit.get(slot)
        entries = value if isinstance(value, list) else [value]
        visible = []
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or not entry["name"].strip():
                continue
            sensitive = is_sensitive_item(slot, entry)
            if sensitive and mode != "full":
                if mode == "count":
                    view.discreet_count += 1
                continue
            if mode == "full":
                fields = {key: entry[key] for key in ("name", "color", "detail")
                          if isinstance(entry.get(key), str)}
            else:
                fields = safe_item_fields(slot, entry)
            if sensitive:
                view.discreet_items.append({**fields, "slot": slot})
                view.discreet_count += 1
            else:
                visible.append(fields)
        if visible:
            view.slots[slot] = visible if SLOTS[slot][1] else visible[0]
    if mode == "full":
        view.reason = reason if isinstance(reason, str) else ""
        if isinstance(styling, dict):
            view.styling = {k: styling[k] for k in STYLING if isinstance(styling.get(k), str) and styling[k]}
    else:
        # 旧快照的妆造来自完整的生成上下文。给生图的描述只从可见实物重新构造。
        wig = view.slots.get("wig")
        if wig:
            view.styling["hair"] = wig["name"]
            if wig["color"]:
                view.styling["hair_color"] = wig["color"]
        makeup = view.slots.get("cosmetics") or []
        if makeup:
            view.styling["makeup"] = "、".join(it["color"] + it["name"] for it in makeup)
    return view


def project(
    outfit: dict[str, Any], *, reason: str = "", mode: DiscreetMode = "auto",
    channel: Channel = "unknown", styling: dict[str, str] | None = None,
    group_pref: str = "follow", private_pref: str = "follow",
) -> ViewOutfit:
    effective = resolve_mode_scoped(mode, channel, group_pref=group_pref, private_pref=private_pref)
    return project_for_mode(outfit, effective=effective, channel=channel, reason=reason, styling=styling)


def public_outfit_result(row: Any = None) -> dict[str, Any]:
    """把今日快照转换为兼容 v1 的固定公开响应。"""
    result = {"date": "", "available": False, "reason": "暂无可展示的穿搭",
              "items": [], "styling": {}, "palette": []}
    payload = getattr(row, "payload", None)
    day = getattr(row, "date", "")
    try:
        canonical_day = date.fromisoformat(day).isoformat() if isinstance(day, str) else ""
    except ValueError:
        canonical_day = ""
    if canonical_day and day == canonical_day and isinstance(payload, dict):
        view = project_for_mode(payload.get("outfit", {}), effective="off")
        for slot, value in view.slots.items():
            for item in value if isinstance(value, list) else [value]:
                result["items"].append({"slot": slot, "label": SLOTS[slot][0], **item,
                                        "hex": COLOR_HEX.get(item["color"], "")})
        if result["items"]:
            colors = (it["hex"] for slot, _ in PALETTE_WEIGHT for it in result["items"]
                      if it["slot"] == slot and it["hex"])
            result.update(date=canonical_day, available=True, reason="",
                          styling=view.styling, palette=list(dict.fromkeys(colors))[:6])
    return {"success": True, "result": result}
