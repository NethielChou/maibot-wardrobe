"""生成：人设 + 天气 + 场合 + 管理员干涉 → 结构化穿搭。

设计原则（用户定调）：
- **不预设任何人设分类**。人设原文直接进提示词，麦麦是什么样就穿什么样。
- 衣服是**生成**的，不是从固定清单里挑；衣柜只作为"记忆"喂进去保持风格连续。
- 严格解析（只认 success + response，拒 bool/越界），失败即降级，不静默出错。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, TYPE_CHECKING

from . import decision

if TYPE_CHECKING:
    from .config import WardrobeConfig


SLOTS_FOR_PROMPT = """可用槽位（key 必须原样使用）：
- bra 文胸 / panties 内裤 / base 打底背心（贴身层，单件）
- intimate 私密穿戴物（可多件，选填，贴身层）
- top 上衣 / bottom 下装（二选一组合用，单件）
- onepiece 全身装（连衣裙等一件式，单件）
- set 套装（上下成套，单件）
- outer 外套（单件）
- socks 袜子 / shoes 鞋子（单件）
- wig 假发（单件，选填：戴的物理假发，如「浅粉色双马尾长假发」）
- eyewear 眼镜（单件，选填：近视镜/平光镜/墨镜，一副就够）
- jewelry 首饰（可多件，选填：耳饰、项链、项圈、戒指、手链、手表、胸针）
- accessory 配饰（可多件，选填：帽子、发饰、围巾/丝巾、手套、领带/领结、腰带）
- implant 嵌入结构（可多件，选填：赛博义体、魔导核心、仿生关节等，仅非人类人设使用）
- cosmetics 化妆品（可多件，选填：唇釉、眼影盘、腮红等**实体单品**，color 填色号或外壳主色）
- perfume 香水（单件，选填：当天喷的**实体香水**，color 填瓶身或香液色）
- prop 携带物（可多件，数组：伞、包、书、玩偶等）"""


STYLING_FOR_PROMPT = """## 每日妆造（`styling`，全部选填）
除了穿什么，还要决定**今天头发和脸怎么弄、身上是什么气味**。这是当天的造型快照，
不是实物收纳，所以用自然语言描述就行，不需要 name/color：

- `hair` 发型：如「低双马尾，发尾微卷」「松散丸子头，留两缕碎发」
- `hair_color` 发色：如「亚麻棕」「浅粉（假发）」
- `makeup` 妆容：如「清透底妆，杏色腮红配水光豆沙唇釉」
- `scent` 香型：如「清甜白桃与淡淡雪松尾调」

### 实体 vs 印象，分工要清楚
- **实体瓶罐进衣柜**：今天实际用了哪支唇釉、哪瓶香水 → 写进 `cosmetics` / `perfume` 槽位。
- **当天整体印象进 styling**：妆面效果写 `makeup`，气味印象写 `scent`。
- 两者**不强行绑定**：用了 `perfume` 时 `scent` 应与它呼应，避免前后矛盾；
  但 `scent` 也可以只是自然的体味/环境味，不一定非得有香水。

### 不凑数（重要）
- **不要为了填满字段硬编**。没用到就整块省略或留空。
- **普通人类日常不要生成 `implant`**。这是给非人类/赛博/奇幻人设用的。
- **素颜或非人类人设时，`cosmetics` / `perfume` 留空**。
  机器人身上是机油/臭氧味、魔法生物是草木清香，这些写进 `scent` 就好，
  **不要逼着机器人去买香水**。
- 只写你有把握的部分：比如只写 `hair` 也行，其余全空则该字段不展示。"""


PROMPT_TEMPLATE = """你在扮演「{nickname}」，要决定今天穿什么。

## 你是谁
{persona}
{sense_block}
## 今天的环境
{weather}
{world_block}
{exposure_block}
{override_block}

## 你衣柜里最近穿过的（可以参考以保持风格，但不必拘泥）
{recent_items}

## 任务
按你自己的性格、今天的环境、以及下面这些现实约束，决定今天穿什么、带什么。

硬性要求（必须满足，否则要重来）：
1. 主穿搭三选一：`top`+`bottom`（上衣配下装）、`onepiece`（一件式）、`set`（套装）。
   三者不能同时出现；也可以都不要（见第 3 条）。
2. 上面三种都可以再叠一件 `outer`（外套）。
3. **每个部位都可以穿，也都可以不穿**，包括**完全什么都不穿**。
   只穿上衣、只穿裙子、只穿袜子、只穿贴身层、甚至一件都不穿，全都合法——
   人（或能量体、小动物、机器人）在家里的状态本来就可能这样。
   不要因为「空着不好看」就硬加东西；也不要因为「应该穿点什么」而违背情境。
4. 每件都要有 `name`（中文名字）和 `color`（颜色，用常见颜色词）。
   想出新衣物时，在品名里写出它实际是什么，例如「星汐·流苏背心」；保留你自己的取名风格。
   再次穿已有单品时，沿用衣柜里的原名和部位。
   新衣的具体信息可放进现有的 detail。袜子写实际袜口位置或是否连裤、吊带，
   鞋子写鞋型、鞋跟、鞋头等能看出的结构，衣裙写剪裁、主要面料或长度。
   如「袜口到小腿中部，绢丝罗纹」「平底布鞋，鞋头上翘，鞋面绣花」。
   细节只描述这件物品。写不准的特征可以留空，再穿旧物时沿用已知事实。
5. 天气参考：{weather_rules}
6. 你可以"穿"衣柜里已有的，也可以新想一件（等于买了新衣服），都行。
7. **别连着穿同一套**：如果上面列出的最近穿着里有和今天相似的，至少换掉一半单品。
   连续几天都穿得一模一样不像活人。可以保持风格，但要有变化。
8. 配饰、首饰、携带物、嵌入结构、化妆品、私密穿戴物数量按需，可以是空数组。
9. `wig`（假发）、`eyewear`（眼镜）、`perfume`（香水）都是**单件**：
   不可能同时戴两顶假发、两副眼镜、喷两瓶香水。
10. **不要为了填满字段硬编**。没用到就整块省略，见下面「每日妆造」里的不凑数说明。

{slots}
{styling_hint}

## 输出格式（只输出 JSON，不要任何解释、不要 markdown 代码块）
{{
  "outfit": {{
    "panties": {{"name": "白色纯棉内裤", "color": "白"}},
    "top": {{"name": "白色水手服衬衫", "color": "白", "detail": "领口别着一颗小别针"}},
    "bottom": {{"name": "藏青格纹半身裙", "color": "藏青"}},
    "outer": {{"name": "奶黄色针织开衫", "color": "奶黄"}},
    "socks": {{"name": "白色过膝长袜", "color": "白"}},
    "shoes": {{"name": "黑色圆头小皮鞋", "color": "黑"}},
    "wig": {{"name": "浅粉色双马尾长假发", "color": "樱粉"}},
    "eyewear": {{"name": "细框圆片平光镜", "color": "金"}},
    "jewelry": [{{"name": "银色小铃铛项链", "color": "银"}},
                {{"name": "珍珠耳钉", "color": "奶白"}}],
    "accessory": [{{"name": "米色贝雷帽", "color": "米白"}}],
    "cosmetics": [{{"name": "豆沙色水光唇釉", "color": "豆沙"}},
                  {{"name": "杏色单色眼影", "color": "杏"}}],
    "perfume": {{"name": "白桃雪松淡香水", "color": "透明"}},
    "prop": [{{"name": "米色帆布托特包", "color": "米白"}}]
  }},
  "styling": {{
    "hair": "戴着假发的低双马尾，发尾微卷",
    "hair_color": "浅粉（假发）",
    "makeup": "清透底妆，杏色腮红配水光豆沙唇釉",
    "scent": "清甜白桃与淡淡雪松尾调"
  }},
  "reason": "用第一人称说一句今天为什么这么穿，不超过 60 字"
}}

`detail` 是可选的本品描述（如袜长、领型、面料、纹样、鞋底或卷起的袖口），没有就省略这个字段。
`wig` / `eyewear` / `implant` / `cosmetics` / `perfume` / `intimate` /
`jewelry` / `accessory` / `prop` / `styling` 都是**选填**，不需要就整块省略。
`implant` 只在非人类/赛博/奇幻人设下才可能出现，普通人类日常不要写。
`reason` 要能从「今天的环境」里找到依据，不要空泛。"""


@dataclass
class GenerationResult:
    """生成结果。"""

    ok: bool
    payload: dict[str, Any] | None = None
    reason: str = ""
    styling: dict[str, str] = field(default_factory=dict)
    attempts: int = 0
    errors: list[str] = field(default_factory=list)
    raw_preview: str = ""
    degraded: bool = False


def _json_rules(weather: Any, sense: Any = None) -> str:
    """把天气转成给模型的规则文字；按天气敏感度裁剪。"""

    if sense is not None and not getattr(sense, "use_weather_prompt", True):
        return "你不太受天气影响，不用为了天气刻意改变穿搭。"

    if weather is None or not getattr(weather, "available", True):
        return "天气数据暂缺，按季节常识处理即可。"

    rules: list[str] = []
    if getattr(weather, "rain", False) or getattr(weather, "snow", False):
        rules.append("今天有雨雪 → `prop` 里建议有一把伞或雨衣")
    if getattr(weather, "cold", False):
        rules.append(f"现在 {weather.temp_now:g}°C 偏冷 → `outer` 建议有一件保暖外套")
    if getattr(weather, "hot", False):
        rules.append(f"现在 {weather.temp_now:g}°C 偏热 → 不要穿 `outer`，选轻薄料子")
    if getattr(weather, "big_swing", False):
        rules.append("昼夜温差大 → 建议带一件外套")
    if not rules:
        rules.append("天气温和，按日常搭配即可")

    if sense is not None and not getattr(sense, "enforce_constraints", True):
        rules.append("（你对天气不太敏感，这些只是参考，不必严格照办）")
    return "；".join(rules)


def build_prompt(
    *,
    nickname: str,
    persona: str,
    weather: Any,
    recent_items: list[str],
    overrides: list[str],
    sense: Any = None,
    world_block: str = "",
    exposure_block: str = "",
) -> str:
    """组装生成提示词。"""

    override_block = ""
    if overrides:
        joined = "\n".join(f"- {item}" for item in overrides)
        override_block = (
            "\n## 主人的额外要求（优先级最高，但不得违反下面的硬性要求）\n"
            f"{joined}\n"
        )

    sense_block = ""
    if sense is not None:
        sense_block = f"\n## 你和天气的关系\n{getattr(sense, 'hint', '')}\n"

    recent_block = "、".join(recent_items[:30]) if recent_items else "（衣柜还是空的，随便想）"

    return PROMPT_TEMPLATE.format(
        nickname=nickname or "麦麦",
        persona=(persona or "一个普通的聊天机器人，没有什么特别的性格。").strip(),
        weather=weather.as_prompt(sense) if weather is not None else "天气未知",
        world_block=world_block,
        exposure_block=exposure_block,
        sense_block=sense_block,
        override_block=override_block,
        recent_items=recent_block,
        weather_rules=_json_rules(weather, sense),
        slots=SLOTS_FOR_PROMPT,
        styling_hint=STYLING_FOR_PROMPT,
    )


def parse_response(payload: Any) -> tuple[dict[str, Any] | None, str]:
    """严格解析宿主 llm.generate 的返回。

    真实契约（已核对宿主源码并实测）：
        {"success": bool, "response": str, "model_name": str, "prompt_tokens": int, ...}

    Returns:
        (规范化的穿搭 dict 或 None, 诊断说明)
    """

    if not isinstance(payload, dict):
        return None, f"返回值不是 dict：{type(payload).__name__}"
    if payload.get("success") is not True:
        return None, f"success 不是 True：{payload.get('success')!r}"
    text = payload.get("response")
    if not isinstance(text, str) or not text.strip():
        return None, "response 不是非空字符串"

    # 去掉可能的 markdown 代码块围栏
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    start = cleaned.find("{")
    if start < 0:
        return None, "response 里没有 JSON 对象"
    try:
        data, _ = json.JSONDecoder().raw_decode(cleaned[start:])
    except ValueError as exc:
        return None, f"JSON 解析失败：{exc}"
    if not isinstance(data, dict):
        return None, "JSON 顶层不是对象"

    normalized = decision.normalize(data)
    if normalized is None:
        return None, "JSON 里没有可用的 outfit"
    return normalized, "ok"


async def generate(
    ctx: Any,
    config: "WardrobeConfig",
    *,
    nickname: str,
    persona: str,
    weather: Any,
    recent_items: list[str],
    overrides: list[str],
    sense: Any = None,
    world_block: str = "",
    strict_overrides: list[str] | None = None,
    exposure_block: str = "",
) -> GenerationResult:
    """调模型生成穿搭，带一次重试与降级。"""

    max_attempts = 1 + max(0, int(config.generation.retry_on_invalid))
    errors: list[str] = []
    raw_preview = ""
    feedback = ""
    # 两个条件都满足才启用天气硬约束：
    # 1. 配置里的总开关（user-facing，默认开）；
    # 2. 人设对天气敏感（机器人/幽灵等 sense.enforce_constraints=False 时不强制）。
    # 关掉硬约束后，天气仍会写进提示词影响选择，只是不再拦截重选。
    config_enforce = bool(getattr(config.weather, "enforce_weather", True))
    sense_enforce = bool(getattr(sense, "enforce_constraints", True)) if sense is not None else True
    enforce_weather = config_enforce and sense_enforce

    for attempt in range(1, max_attempts + 1):
        prompt = build_prompt(
            nickname=nickname, persona=persona, weather=weather,
            recent_items=recent_items, overrides=overrides, sense=sense,
            world_block=world_block,
            exposure_block=exposure_block,
        )
        if feedback:
            prompt = prompt + "\n\n## 上一版的问题（必须修正）\n" + feedback

        try:
            payload = await ctx.call_capability(
                "llm.generate",
                timeout_ms=int(config.generation.timeout_ms),
                prompt=prompt,
                task_name=str(config.generation.task_name),
                temperature=float(config.generation.temperature),
                max_tokens=int(config.generation.max_tokens),
            )
        except Exception as exc:  # noqa: BLE001 - 调用异常也要记录并重试/降级
            errors.append(f"第{attempt}次调用异常：{type(exc).__name__}: {exc}")
            continue

        if isinstance(payload, dict):
            raw_preview = str(payload.get("response") or "")[:400]

        normalized, why = parse_response(payload)
        if normalized is None:
            errors.append(f"第{attempt}次解析失败：{why}")
            feedback = "上次输出不是合法的 JSON 对象，请严格按格式只输出 JSON。"
            continue

        check_result = decision.check(
            normalized["outfit"], weather=weather, enforce_weather=enforce_weather,
        )
        # 硬约束级别的干涉（管理员下达）必须真的被满足，否则打回重来。
        # 软干涉只进提示词，模型可以不听。
        if strict_overrides:
            failed = decision.check_strict_overrides(
                normalized["outfit"], strict_overrides,
            )
            if failed:
                check_result.ok = False
                check_result.errors.extend(failed)
        if not check_result.ok:
            errors.append(f"第{attempt}次违反约束：{check_result.feedback()}")
            feedback = decision.describe_check(check_result)
            continue

        return GenerationResult(
            ok=True, payload=normalized["outfit"],
            reason=str(normalized.get("reason") or ""),
            styling=dict(normalized.get("styling") or {}),
            attempts=attempt, errors=errors, raw_preview=raw_preview,
        )

    return GenerationResult(
        ok=False, payload=None, attempts=max_attempts,
        errors=errors, raw_preview=raw_preview, degraded=True,
    )
