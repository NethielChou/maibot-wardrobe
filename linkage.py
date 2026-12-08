"""与其他插件的联动：读取位置与生活状态，并提供今日穿搭。

设计原则（与两个作者达成的约定）：

1. **用户开关控制**：三个开关都在配置页，默认全关。关闭时完全不调用其他插件。
2. **失败必须降级**：任何调用失败、超时、接口不存在，都静默回落到本地配置，
   绝不让衣橱加载失败或让生图卡住。
3. **不形成强依赖**：衣橱不读其他插件的文件或数据库，只走公开 API。
4. **隐私边界**：对外提供的今日穿搭走 ``visibility.public_outfit_result()``，
   固定最严格档位，不含贴身层与自由文本。

接口约定（来自对应插件作者）：

- 麦生活 v1.28.0+：``maibot-community.mai-life.get_location`` version="1"
  返回 ``{"success": bool, "data": {city, timezone, local_date, utc_offset, local_time, ...}}``
  业务字段在 **data** 不是 result。关闭分享时返回
  ``{"success": false, "error": "location_sharing_disabled", "data": null}``。

- 麦织 v0.13.5+：``ilworkcn.maiweave.get_life_status`` version="1"
  返回 ``{"version": 1, "ready": bool, "city": str, "timezone": str,
  "location": str|None, "outdoor": bool|None, "sleeping": bool|None,
  "energy": float|None, "stress": float|None, "weather": {...},
  "current": {title, kind, location, ...}|None, ...}``
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


# 各插件 API 的完整标识（宿主用 "<plugin_id>.<api_name>" 定位）
MAI_LIFE_LOCATION_API = "maibot-community.mai-life.get_location"
MAI_WEAVE_STATUS_API = "ilworkcn.maiweave.get_life_status"


@dataclass
class ExternalLocation:
    """从其他插件读到的位置信息。"""

    city: str = ""
    timezone: str = ""
    local_date: str = ""          # 对方当地的 YYYY-MM-DD
    source: str = ""              # "麦生活" / "麦织"
    note: str = ""                # 失败原因或说明

    @property
    def usable(self) -> bool:
        return bool(self.city or self.timezone)


@dataclass
class LifeContext:
    """从麦织读到的生活状态。"""

    ready: bool = False
    city: str = ""
    timezone: str = ""
    location: str = ""            # 当前所在地点，如「卧室」
    outdoor: bool | None = None
    sleeping: bool | None = None
    energy: float | None = None
    stress: float | None = None
    activity: str = ""            # 当前在做什么
    activity_kind: str = ""
    # 麦织已查好的天气，直接复用避免两边数据打架
    weather_available: bool = False
    weather_code: int | None = None
    temp_now: float | None = None
    temp_apparent: float | None = None
    source: str = ""
    note: str = ""

    @property
    def usable(self) -> bool:
        """有任何可用信息就算可用。"""
        return bool(
            self.ready or self.city or self.location or self.activity
            or self.weather_available
        )

    def summary(self) -> str:
        bits = []
        if self.city:
            bits.append(self.city)
        if self.location and self.location != self.city:
            bits.append(f"在{self.location}")
        if self.activity:
            bits.append(self.activity)
        if self.sleeping:
            bits.append("睡着")
        return "·".join(bits)


def _nested(payload: Any) -> dict[str, Any]:
    """从宿主 api.call 的返回里取出业务字段。

    宿主有两层包装：外层 ``{"success": bool, "result": ...}``，
    各插件内层风格不一（麦生活用 ``data``，麦织直接平铺）。
    这里统一拆到最内层 dict。
    """

    if not isinstance(payload, dict):
        return {}
    # 外层宿主包装
    if payload.get("success") is False:
        return {}
    inner = payload.get("result", payload.get("data", payload))
    if not isinstance(inner, dict):
        return {}
    # 麦生活第二层：{"success": True, "data": {...}}
    if inner.get("success") is False:
        return {}
    branch = inner.get("data", inner.get("result", inner))
    return branch if isinstance(branch, dict) else {}


# ══════════════════ 读取其他插件 ══════════════════


async def fetch_mai_life_location(ctx: Any) -> ExternalLocation:
    """读麦生活的位置。失败返回带 note 的空对象，不抛异常。"""

    try:
        raw = await ctx.api.call(MAI_LIFE_LOCATION_API, version="1")
    except Exception as exc:  # noqa: BLE001
        return ExternalLocation(note=f"调用失败：{type(exc).__name__}")

    data = _nested(raw)
    if not data:
        # 区分「用户关闭了分享」和「接口不存在」
        blob = str(raw or "")
        if "location_sharing_disabled" in blob:
            return ExternalLocation(note="用户在麦生活里关闭了位置分享")
        return ExternalLocation(note="麦生活未返回位置数据")

    return ExternalLocation(
        city=str(data.get("city") or "").strip(),
        timezone=str(data.get("timezone") or "").strip(),
        local_date=str(data.get("local_date") or "").strip(),
        source="麦生活",
    )


async def fetch_mai_weave_status(ctx: Any) -> LifeContext:
    """读麦织的生活状态。失败返回带 note 的空对象，不抛异常。"""

    try:
        raw = await ctx.api.call(MAI_WEAVE_STATUS_API, version="1")
    except Exception as exc:  # noqa: BLE001
        return LifeContext(note=f"调用失败：{type(exc).__name__}")

    data = _nested(raw)
    if not data:
        return LifeContext(note="麦织未返回状态数据")

    out = LifeContext(
        ready=bool(data.get("ready")),
        city=str(data.get("city") or "").strip(),
        timezone=str(data.get("timezone") or "").strip(),
        location=str(data.get("location") or "").strip(),
        source="麦织",
    )

    outdoor = data.get("outdoor")
    if isinstance(outdoor, bool):
        out.outdoor = outdoor

    sleeping = data.get("sleeping")
    if isinstance(sleeping, bool):
        out.sleeping = sleeping

    for attr in ("energy", "stress"):
        val = data.get(attr)
        if isinstance(val, (int, float)):
            setattr(out, attr, float(val))

    # 当前活动：麦织叫 current，是 {title, kind, location, ...}
    current = data.get("current")
    if isinstance(current, dict):
        out.activity = str(current.get("title") or "").strip()
        out.activity_kind = str(current.get("kind") or "").strip()
        if not out.location:
            out.location = str(current.get("location") or "").strip()

    # 麦织已经查好的天气
    weather = data.get("weather")
    if isinstance(weather, dict):
        temp = weather.get("temperature_2m", weather.get("temp"))
        if isinstance(temp, (int, float)):
            out.weather_available = True
            out.temp_now = float(temp)
        apparent = weather.get("apparent_temperature", weather.get("apparent"))
        if isinstance(apparent, (int, float)):
            out.temp_apparent = float(apparent)
        code = weather.get("weather_code", weather.get("code"))
        if isinstance(code, int):
            out.weather_code = code

    return out


# ══════════════════ 拼提示词区块 ══════════════════


def world_block(life: LifeContext | None) -> str:
    """把麦织的生活状态拼成给模型的提示词区块。

    读不到时返回空串，提示词与没有联动时完全一致。
    """

    if life is None or not life.usable:
        return ""

    bits: list[str] = []
    if life.city:
        bits.append(f"- 你生活的地方：{life.city}")
    if life.location:
        where = life.location + ("（户外）" if life.outdoor else "")
        bits.append(f"- 你现在在：{where}")
    if life.activity:
        kind = f"（{life.activity_kind}）" if life.activity_kind else ""
        bits.append(f"- 你正在做：{life.activity}{kind}")

    if life.energy is not None:
        if life.energy < 25:
            bits.append(f"- 你的体力只剩 {life.energy:.0f}，很疲倦")
        elif life.energy < 50:
            bits.append(f"- 你的体力 {life.energy:.0f}，有点累")

    if life.stress is not None and life.stress > 60:
        bits.append(f"- 你的压力偏高（{life.stress:.0f}），可能需要放松的穿着")

    if life.sleeping:
        bits.append("- 你现在是睡着的状态，穿着应该偏居家或睡衣")

    if not bits:
        return ""

    return (
        "\n## 你现在的生活（来自生活引擎，供参考）\n"
        + "\n".join(bits)
        + "\n请让今天的穿着符合你此刻的生活状态——"
          "在卧室休息、出门办事、工作、吃饭，穿的东西应该不一样。\n"
    )