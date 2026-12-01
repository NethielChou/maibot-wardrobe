"""隐私投影：**唯一出口**。

任何要对外展示或喂给模型的内容，都必须先经过 `project()`。
这样不可能漏——卡片、文字、模型摘要、工具返回、合并转发全都吃同一份投影结果。

档位规则（配置项 `discreet_display`）：

| 配置值 | 群聊 | 私聊 | 未知渠道 |
|---|---|---|---|
| auto        | 只报件数 | 显示明细 | **完全隐藏**（最保守） |
| always      | 显示明细 | 显示明细 | 显示明细 |
| count_only  | 只报件数 | 只报件数 | 只报件数 |
| never       | 完全隐藏 | 完全隐藏 | 完全隐藏 |
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from .decision import DISCREET_SLOTS, SLOTS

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
        return base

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


def project(
    outfit: dict[str, Any],
    *,
    reason: str = "",
    mode: DiscreetMode = "auto",
    channel: Channel = "unknown",
    styling: dict[str, str] | None = None,
    group_pref: str = "follow",
    private_pref: str = "follow",
) -> ViewOutfit:
    """把完整穿搭投影成可展示形态。所有出口都必须调用它。

    妆造（`styling`）不是隐私层，任何档位都原样带出——它描述的是
    「头发怎么弄的、化什么妆」，不涉及身体部位。但仍必须走本函数，
    以保证「唯一出口」这条纪律不被打破。

    隐私层支持**单件与多件混合**：``bra``/``panties``/``base`` 通常是单件
    字典，``intimate`` 是多件列表。这里统一展开成逐件平铺，并按实际件数
    计入 ``discreet_count``。

    每件 ``discreet_items`` 都会**补上 ``slot`` 字段**（原对象已有则不覆盖）。
    下游因此可以直接按真实槽位查图标，不必再靠品名猜槽位——
    ``report._discreet_slot()`` 那套关键词猜测是脆弱的，此字段替代它。

    **受限渠道必须同时清理自由文本**：``reason`` 和 ``styling`` 是模型自由写的，
    它完全可能把隐私层品名写进「为什么这么搭」（实测会写出
    「因为今天穿了珍珠蕾丝内裤所以搭白衬衫」）。只清 ``discreet_items``
    而放过 ``reason`` 等于门口锁了、窗户大开。
    """

    effective = resolve_mode_scoped(
        mode, channel, group_pref=group_pref, private_pref=private_pref
    )

    discreet: list[dict[str, Any]] = []
    discreet_names: set[str] = set()
    for slot in DISCREET_SLOTS:
        value = outfit.get(slot)
        if not value:
            continue
        entries = value if isinstance(value, list) else [value]
        for entry in entries:
            if isinstance(entry, dict) and entry.get("name"):
                # 附加真实槽位；原对象自带 slot 时以其为准（防御下游误传）
                discreet.append({"slot": slot, **entry} if "slot" not in entry else dict(entry))
                discreet_names.add(str(entry.get("name") or "").strip())

    visible = {k: v for k, v in outfit.items() if k not in DISCREET_SLOTS and v}
    clean_styling = {
        str(k): str(v).strip() for k, v in (styling or {}).items()
        if str(v or "").strip()
    }

    # ── 受限渠道：清掉自由文本里的隐私品名 ──
    # count / off 档都不该让「理由」或「妆造」把贴身物名字说出去。
    # full 档是后台明确允许展示明细的，保留原文。
    reason_out = reason
    if effective != "full" and discreet_names:
        reason_out, _ = _scrub(reason, discreet_names)
        clean_styling, _ = _scrub_styling(clean_styling, discreet_names)

    if effective == "off":
        return ViewOutfit(slots=visible, effective_mode=effective, channel=channel,
                          discreet_count=0, discreet_items=[], reason=reason_out,
                          styling=clean_styling)
    if effective == "count":
        return ViewOutfit(slots=visible, effective_mode=effective, channel=channel,
                          discreet_count=len(discreet), discreet_items=[], reason=reason_out,
                          styling=clean_styling)
    return ViewOutfit(slots=visible, effective_mode=effective, channel=channel,
                      discreet_count=len(discreet), discreet_items=discreet, reason=reason,
                      styling=clean_styling)


# 受限渠道下，自由文本里出现隐私品名时替换成的占位词
_REDACTED = "（略）"


def _scrub(text: str, names: set[str]) -> tuple[str, bool]:
    """把自由文本里出现的隐私层品名替换掉。

    返回 (清理后的文本, 是否发生过替换)。
    按名字长度降序替换，避免短名先命中把长名切碎。
    """

    out = str(text or "")
    if not out or not names:
        return out, False
    hit = False
    for name in sorted((n for n in names if n), key=len, reverse=True):
        if name and name in out:
            out = out.replace(name, _REDACTED)
            hit = True
    return out, hit


def _scrub_styling(styling: dict[str, str], names: set[str]) -> tuple[dict[str, str], bool]:
    """妆造字段同样可能提到隐私品名（如「和那条蕾丝内裤同色」）。"""

    out: dict[str, str] = {}
    hit = False
    for key, value in styling.items():
        cleaned, changed = _scrub(value, names)
        hit = hit or changed
        if cleaned.strip():
            out[key] = cleaned
    return out, hit