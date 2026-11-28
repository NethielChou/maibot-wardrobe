"""生成结果的合法性判定（硬约束）。

顺序很重要：**合法性优先于风格**。生成之后先过量规，不合法就带着原因重试；
重试仍失败则降级，绝不把一件 0°C 的短袖发出去。

槽位规则（与 Codex 审议后确认）：
- 主穿搭三选一：上衣+下装 / 全身装 / 套装；三者不得并存
- 三种都可以叠外套
- 必需件：内裤、鞋
- 配饰、首饰、携带物、嵌入结构、化妆品、私密穿戴物可多件

两类数据严格分离：
- **物理单品**（SLOTS，19 个）→ 落 `items` 表，计穿戴次数，参与淘汰
- **每日妆造**（STYLING，4 字段）→ 只落 `outfits` 快照，
  **不进 items、不计次数、不参与淘汰、不要求单一颜色色块**
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 槽位定义：key → (中文名, 是否可多件, 是否必需, 是否隐私层)
SLOTS: dict[str, tuple[str, bool, bool, bool]] = {
    # ── 隐私层：是否展示明细完全由后台 effective_mode 决定 ──
    "bra":      ("文胸",   False, False, True),
    "panties":  ("内裤",   False, True,  True),
    "base":     ("打底背心", False, False, True),
    # intimate：多件、隐私层。旧实现只支持单件隐私槽位，此处引入列表形态。
    "intimate": ("私密穿戴物", True, False, True),
    # ── 主穿搭 ──
    "top":      ("上衣",   False, False, False),
    "bottom":   ("下装",   False, False, False),
    "onepiece": ("全身装", False, False, False),
    "set":      ("套装",   False, False, False),
    "outer":    ("外套",   False, False, False),
    # ── 鞋袜 ──
    "socks":    ("袜子",   False, False, False),
    "shoes":    ("鞋子",   False, True,  False),
    # ── 头面（v0.2.0 从 accessory 独立）──
    "wig":      ("假发",   False, False, False),
    "eyewear":  ("眼镜",   False, False, False),
    # ── 装饰（配饰收窄为服装与功能类）──
    "jewelry":  ("首饰",   True,  False, False),
    "accessory": ("配饰",  True,  False, False),
    # ── v0.3.0 新增：非人类/奇幻/妆品实体 ──
    # implant：非人类人设的嵌入式部件。人类日常人设不填则完全隐藏。
    "implant":  ("嵌入结构", True, False, False),
    # cosmetics / perfume：当日使用的**实体**妆品，与 styling 的印象描述分工。
    "cosmetics": ("化妆品", True,  False, False),
    "perfume":  ("香水",   False, False, False),
    # ── 携带物 ──
    "prop":     ("携带物", True,  False, False),
}

DISCREET_SLOTS = tuple(k for k, v in SLOTS.items() if v[3])
MULTI_SLOTS = tuple(k for k, v in SLOTS.items() if v[1])

# 每日妆造：与穿搭槽位平级的选填对象，**只存当日快照**。
# 不进 items、不计穿戴次数、不参与淘汰、不要求颜色色块。
# key → (中文名, 说明)
STYLING: dict[str, tuple[str, str]] = {
    "hair":       ("发型", "今天头发怎么弄的，如「低双马尾，发尾微卷」"),
    "hair_color": ("发色", "今天的发色；戴假发时注明，如「浅粉（假发）」"),
    "makeup":     ("妆容", "今天的妆容，如「清透底妆，杏色腮红配水光豆沙唇釉」"),
    "scent":      ("香型", "今天的气味印象，如「清甜白桃与淡淡雪松尾调」"),
}

# 保暖等级：生成时由模型给 0/1/2，缺省按槽位估计
WARMTH_HINT = {"外套": 2, "outer": 2}


@dataclass
class CheckResult:
    """校验结果。"""

    ok: bool
    errors: list[str] = field(default_factory=list)

    def feedback(self) -> str:
        """给模型看的人话修正提示。"""

        return "；".join(self.errors)


def _iter_entries(outfit: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """把 payload 里的槽位展开成 (slot, entry) 列表。"""

    out: list[tuple[str, dict[str, Any]]] = []
    for slot in SLOTS:
        value = outfit.get(slot)
        if not value:
            continue
        if isinstance(value, list):
            for entry in value:
                if isinstance(entry, dict):
                    out.append((slot, entry))
        elif isinstance(value, dict):
            out.append((slot, value))
    return out


def normalize_styling(payload: Any) -> dict[str, str]:
    """把模型返回的 `styling` 规整成 `{hair, makeup}`（都可缺省）。

    妆造是**自由文本**，不要求 name/color，也不做单件/多件约束。
    空值、非字符串、未知 key 一律丢弃，保证下游拿到的永远是干净字符串。
    """

    if not isinstance(payload, dict):
        return {}
    raw = payload.get("styling")
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key in STYLING:
        text = str(raw.get(key) or "").strip()
        if text:
            out[key] = text
    return out


def normalize(payload: Any) -> dict[str, Any] | None:
    """把模型返回的穿搭对象规整成统一结构；不可用时返回 None。"""

    if not isinstance(payload, dict):
        return None
    raw = payload.get("outfit")
    if not isinstance(raw, dict):
        # 兼容模型直接返回扁平结构
        raw = {k: v for k, v in payload.items() if k in SLOTS}
    if not raw:
        return None

    outfit: dict[str, Any] = {}
    for slot, value in raw.items():
        if slot not in SLOTS:
            continue
        if not value:
            continue
        if isinstance(value, dict) and value.get("name"):
            outfit[slot] = [value] if SLOTS[slot][1] else value
        elif isinstance(value, list):
            entries = [v for v in value if isinstance(v, dict) and v.get("name")]
            if entries:
                outfit[slot] = entries if SLOTS[slot][1] else entries[0]

    if not outfit:
        return None

    reason = str(payload.get("reason") or "").strip()
    return {"outfit": outfit, "reason": reason, "styling": normalize_styling(payload)}


def check(
    outfit: dict[str, Any],
    *,
    weather: Any = None,
    enforce_weather: bool = True,
) -> CheckResult:
    """硬约束校验。

    Args:
        outfit: 规范化后的穿搭
        weather: 天气对象；None 时只做结构校验
        enforce_weather: 是否执行天气硬约束。
            人设对天气不敏感时（机器人/幽灵等）由调用方置 False，
            此时只校验结构，天气只作提示不作强制。
    """

    errors: list[str] = []

    # ── 1. 每件必须有名字和颜色（卡片要画色块）──
    for slot, entry in _iter_entries(outfit):
        name = str(entry.get("name") or "").strip()
        color = str(entry.get("color") or "").strip()
        label = SLOTS[slot][0]
        if not name:
            errors.append(f"{label}缺少名称")
        if not color:
            errors.append(f"{name or label}缺少颜色")

    # ── 2. 主穿搭三选一：按「槽位是否出现」判定，不按「是否凑成一对」──
    # 旧实现用 has_sep = top AND bottom，导致「onepiece + 只有上衣」
    # （或只有下装）这类组合完全检测不到——四种半套组合会静默通过校验。
    # 正确语义：top/bottom 任一出现就是「分开穿搭」这一支，
    # 再与 onepiece / set 互斥。
    has_top = bool(outfit.get("top"))
    has_bottom = bool(outfit.get("bottom"))
    has_one = bool(outfit.get("onepiece"))
    has_set = bool(outfit.get("set"))
    has_sep = has_top or has_bottom          # 分开穿搭：只出现其中一件也算
    chosen = sum([has_sep, has_one, has_set])

    if chosen == 0:
        errors.append("没有主穿搭：需要「上衣+下装」「全身装」或「套装」之一")
    elif chosen > 1:
        if has_one and has_sep:
            errors.append("全身装不能再配上衣或下装")
        if has_set and has_sep:
            errors.append("套装不能再配上衣或下装")
        if has_one and has_set:
            errors.append("全身装与套装不能同时穿")
    else:
        # 只走了「分开穿搭」这一支时，两件必须齐全
        if has_sep and not (has_top and has_bottom):
            missing = "下装" if has_top else "上衣"
            errors.append(f"分开穿搭缺少{missing}")

    # ── 3. 必需件 ──
    for slot, (label, _multi, required, _d) in SLOTS.items():
        if required and not outfit.get(slot):
            errors.append(f"缺少{label}")

    if weather is not None and enforce_weather:
        errors.extend(_weather_errors(outfit, weather))

    return CheckResult(ok=not errors, errors=errors)


def _weather_errors(outfit: dict[str, Any], weather: Any) -> list[str]:
    """天气硬约束。"""

    errors: list[str] = []
    if not getattr(weather, "available", True):
        return errors

    outer = outfit.get("outer")
    rain = bool(getattr(weather, "rain", False))
    snow = bool(getattr(weather, "snow", False))
    cold = bool(getattr(weather, "cold", False))
    hot = bool(getattr(weather, "hot", False))
    swing = bool(getattr(weather, "big_swing", False))

    # 雨雪必须有雨具：外套带 rain 功能，或携带物里有伞/雨衣
    if rain or snow:
        props = outfit.get("prop") or []
        if isinstance(props, dict):
            props = [props]
        prop_names = " ".join(str(p.get("name", "")) for p in props if isinstance(p, dict))
        outer_name = str((outer or {}).get("name", "")) if isinstance(outer, dict) else ""
        has_gear = any(k in (prop_names + outer_name) for k in ("伞", "雨衣"))
        if not has_gear:
            errors.append("今天有雨雪，必须带伞或穿雨衣")

    # 冷：必须有外套
    if cold and not outer:
        errors.append(f"现在 {getattr(weather, 'temp_now', 0):g}°C，必须有外套")

    # 热：不能有外套
    if hot and outer:
        errors.append(f"现在 {getattr(weather, 'temp_now', 0):g}°C，太热了不要穿外套")

    # 温差大：建议有外套（不强制，仅温差 ≥8 且非热时提醒）
    if swing and not outer and not hot:
        errors.append("昼夜温差大，需要带一件外套")

    return errors


def describe_check(result: CheckResult) -> str:
    """把校验失败原因整成给模型重试的一句话。"""

    if result.ok:
        return ""
    return "上一版穿搭不合法：" + "；".join(result.errors) + "。请修正后重新输出完整穿搭。"