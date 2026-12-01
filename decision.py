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
#
# **每个部位都可穿可不穿，包括完全真空**（用户明确要求）。
# 能量体、小动物、机器人本来就没有「穿不穿」的概念；
# 人类角色在家只穿一件甚至不穿也是正常状态。
# 所以 required 全为 False，check() 里也不做「至少穿一件」的限制。
SLOTS: dict[str, tuple[str, bool, bool, bool]] = {
    # ── 隐私层：是否展示明细完全由后台 effective_mode 决定 ──
    "bra":      ("文胸",   False, False, True),
    "panties":  ("内裤",   False, False, True),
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
    "shoes":    ("鞋子",   False, False, False),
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

# 有资格充当「至少穿了一件」的槽位。
# 饰品（首饰/配饰）、妆品、香水、携带物**不算衣物**——只戴项链不算穿了衣服。
GARMENT_SLOTS: tuple[str, ...] = tuple(
    k for k in SLOTS
    if k not in {"prop", "cosmetics", "perfume", "jewelry", "accessory"}
)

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
    """把模型返回的穿搭对象规整成统一结构；不可用时返回 None。

    **允许 ``outfit`` 为空对象**：每个部位都可穿可不穿，完全真空也是合法状态
    （能量体、小动物、机器人本来就不穿衣服；人类在家里也可能什么都不穿）。
    只要模型给出了合法 JSON，我们就不该在这里 reject。
    """

    if not isinstance(payload, dict):
        return None

    explicit_empty = "outfit" in payload and payload.get("outfit") == {}
    raw = payload.get("outfit")
    if raw is None:
        # 兼容模型直接返回扁平结构
        raw = {k: v for k, v in payload.items() if k in SLOTS}
    if not isinstance(raw, dict):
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

    reason = str(payload.get("reason") or "").strip()
    styling = normalize_styling(payload)

    # 完全没有可识别内容 → 视为无效（模型没按格式回）
    # 但 **显式给出 ``"outfit": {}``** 是「今天什么都不穿」的合法表达，
    # 需要和「什么都没给」区分开。
    if not outfit and not reason and not styling and not explicit_empty:
        return None

    return {"outfit": outfit, "reason": reason, "styling": styling}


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
        (每个部位都可穿可不穿，包括完全真空，无需额外开关。)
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
        # **每个部位都可穿可不穿，包括完全真空**（用户明确要求）。
        # 能量体、小动物、机器人本来就没有「穿不穿」的概念；
        # 人类角色在家只穿一件甚至不穿也是正常状态。
        # 所以这里不做任何「必须至少穿一件」的限制。
        pass
    elif chosen > 1:
        if has_one and has_sep:
            errors.append("全身装不能再配上衣或下装")
        if has_set and has_sep:
            errors.append("套装不能再配上衣或下装")
        if has_one and has_set:
            errors.append("全身装与套装不能同时穿")
    else:
        # 只走了「分开穿搭」这一支：**不强制凑齐上下装**。
        # 所有部位都可以不穿（用户明确要求），只穿上衣或只穿下装都合法。
        pass

    # ── 3. 必需件 ──
    # 所有部位都可以不穿，所以这一步现在恒为空。
    # 保留循环是为了将来若恢复某个必需槽位时能自动生效。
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


# ── 硬约束级别的干涉：把自然语言要求翻译成可校验的规则 ──
# 只覆盖「能明确判定」的几类，其余交给提示词做软引导。
# 宁可少判，不可误判——误判会让模型反复重试直到降级。

# 槽位关键词 → 槽位名
# 注意：「内衣」这类统称可能指多个槽位，用元组映射到多个
_SLOT_WORDS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("胸罩", "胸衣", "文胸", "bra", "乳贴"), "bra"),
    (("内裤", "底裤", "panties"), "panties"),
    (("打底", "背心", "base"), "base"),
    (("私密穿戴", "情趣", "intimate"), "intimate"),
    (("上衣", "衬衫", "t恤"), "top"),
    (("下装", "裤子", "半裙", "短裤", "长裤"), "bottom"),
    (("全身装", "连衣裙", "褙子", "汉服"), "onepiece"),
    (("套装", "set"), "set"),
    (("外套", "外衣", "坎肩", "马甲", "开衫", "outer"), "outer"),
    (("袜子", "丝袜", "socks"), "socks"),
    (("鞋子", "鞋", "shoes"), "shoes"),
    (("假发", "wig"), "wig"),
    (("眼镜", "eyewear"), "eyewear"),
    (("手链", "项链", "耳环", "首饰", "jewelry"), "jewelry"),
    (("帽子", "围巾", "腰带", "手套", "配饰", "accessory"), "accessory"),
    (("包", "随身", "携带", "prop"), "prop"),
)

# 「内衣」是统称，可能指 bra 或 panties —— 单独处理：
# 要求穿内衣时，任一贴身层存在即满足。
_UNDERWEAR_WORDS: tuple[str, ...] = ("内衣", "贴身衣物", "底衣")

# 否定词：出现在槽位词前面一定距离内，判定为「不许穿」
_NEGATIONS = ("不穿", "别穿", "不要穿", "脱掉", "脱了", "去掉", "拿掉",
              "别戴", "不戴", "不要戴", "禁止", "不许", "免了")


def check_strict_overrides(
    outfit: dict[str, Any],
    instructions: list[str],
) -> list[str]:
    """校验硬约束级别的干涉是否被满足。

    目前只处理两类明确可判定的要求：

    1. **否定型**：「不穿外套」「别戴眼镜」→ 对应槽位必须为空
    2. **必须含某物**：「穿胸罩」→ 对应槽位必须非空

    识别不出的语句**不做校验**（返回空），交给提示词软引导，
    避免因语义理解不准导致无限重试。
    """

    errors: list[str] = []

    for raw in instructions or []:
        text = str(raw or "").strip()
        if not text:
            continue

        # 判断是「否定」还是「要求」
        is_negative = any(neg in text for neg in _NEGATIONS)

        # 「内衣」是统称：要求穿时任一贴身层存在即可，禁止时全部不得存在
        if any(w in text for w in _UNDERWEAR_WORDS):
            worn = [s for s in DISCREET_SLOTS if outfit.get(s)]
            if is_negative and worn:
                labels = "、".join(SLOTS[s][0] for s in worn)
                errors.append(f"主人要求「{text}」，但你穿了{labels}")
            elif not is_negative and not worn:
                errors.append(f"主人要求「{text}」，但你一件贴身衣物都没穿")
            continue

        # 找出这句里提到的槽位
        hit_slots: list[str] = []
        for words, slot in _SLOT_WORDS:
            if any(w in text for w in words):
                hit_slots.append(slot)
        if not hit_slots:
            continue

        for slot in hit_slots:
            present = bool(outfit.get(slot))
            label = SLOTS.get(slot, (slot,))[0]
            if is_negative and present:
                errors.append(f"主人要求「{text}」，但你穿了{label}")
            elif not is_negative and not present:
                # 「穿X」型要求：必须出现
                errors.append(f"主人要求「{text}」，但你缺少{label}")

    return errors