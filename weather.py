"""天气、时区、季节：**因地制宜、因人而异**。

两个关键修正（用户指出）：

一、**季节必须按当地算**
   不是按运行机器的月份，而是按「麦麦所在地区的纬度 + 当地日期」。
   - 悉尼 12 月是夏天，哈尔滨 12 月是冬天——不能用同一套月份表。
   - 赤道附近没有四季，用「旱雨」或直接给「四季如夏」的温和描述。
   - 当地日期也不一样：UTC+13 已经是明天，UTC-10 还是昨天。

二、**麦麦人设决定她在不在意天气**
   拟人的麦麦会冷会热，会怕晒、会淋雨；
   机器人麦麦、幽灵麦麦、异世界设定可能根本不怕天气。
   这要由人设决定，不能一刀切地硬套天气约束。
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"

_WMO = {
    0: "晴", 1: "晴间多云", 2: "多云", 3: "阴",
    45: "雾", 48: "雾凇",
    51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨",
    56: "冻毛毛雨", 57: "强冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    66: "冻雨", 67: "强冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "阵雨", 81: "强阵雨", 82: "暴雨",
    85: "阵雪", 86: "强阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "强雷阵雨伴冰雹",
}

_RAIN_CODES = frozenset({51, 53, 55, 56, 57, 61, 63, 65, 66, 67,
                         71, 73, 75, 77, 80, 81, 82, 85, 86, 95, 96, 99})
_SNOW_CODES = frozenset({71, 73, 75, 77, 85, 86})


# ══════════════════ 人设 → 天气敏感度 ══════════════════

WeatherSense = Literal["human", "mild", "immune"]
"""human  —— 和人类一样怕冷怕热、下雨要打伞（默认）
   mild   —— 有一点感觉，但不那么在意（比如半机械、精灵）
   immune —— 完全不受天气影响（机器人、幽灵、灵体、异世界存在）
"""


@dataclass(frozen=True)
class SenseProfile:
    """天气敏感度带来的行为差异。"""

    sense: WeatherSense
    label: str
    # 是否把天气写进生成提示词
    use_weather_prompt: bool
    # 是否执行天气硬约束（下雨必须伞 / 冷必须外套）
    enforce_constraints: bool
    # 附加给人设的说明
    hint: str


SENSE_PROFILES: dict[WeatherSense, SenseProfile] = {
    "human": SenseProfile(
        sense="human", label="和人类一样",
        use_weather_prompt=True, enforce_constraints=True,
        hint="你会冷会热，怕晒也怕淋雨，出门会看天气。",
    ),
    "mild": SenseProfile(
        sense="mild", label="有一点感觉",
        use_weather_prompt=True, enforce_constraints=False,
        hint=("你对温度不太敏感，但下雨淋湿了会不舒服、太晒会嫌烦。"
              "天气是个参考，不必硬跟着来。"),
    ),
    "immune": SenseProfile(
        sense="immune", label="不受天气影响",
        use_weather_prompt=False, enforce_constraints=False,
        hint=("你不太受天气影响，冷热雨雪对你来说无所谓。"
              "穿衣更多是出于喜好或场合，不是因为怕冷怕热。"),
    ),
}


def detect_sense(persona: str, override: str = "") -> SenseProfile:
    """判断麦麦对天气的敏感度。

    优先用配置里的显式 override；否则按人设文本粗判（只作默认，可被配置覆盖）。

    判定信号（都看人设原文，不预设风格分类）：
      immune —— 出现机器/机械/幽灵/灵体/程序/AI/不存在/异世界/神/精灵等
      mild   —— 出现半机械/仿生/合成/改造等
      其余   —— human

    `override` 为 "auto" 或空串时走自动判断（配置默认值就是 auto）。
    """

    if override and override in SENSE_PROFILES:
        return SENSE_PROFILES[override]  # type: ignore[index]

    text = (persona or "").strip()
    if not text:
        return SENSE_PROFILES["human"]

    immune_words = (
        "机器人", "机械", "机甲", "程序", "代码", "AI", "人工智能", "虚拟",
        "幽灵", "灵魂", "灵体", "鬼", "不死", "僵尸", "异世界", "魔物",
        "神明", "神", "精灵", "妖", "元素", "数据", "赛博", "义体",
        "没有身体", "怕不怕", "不受天气", "不需要穿",
    )
    mild_words = ("半机械", "仿生", "合成", "改造", "混合", "半人", "人造")

    if any(word in text for word in mild_words):
        return SENSE_PROFILES["mild"]
    if any(word in text for word in immune_words):
        return SENSE_PROFILES["immune"]
    return SENSE_PROFILES["human"]


# ══════════════════ 地理位置 ══════════════════


@dataclass
class Geo:
    """麦麦所在地区。"""

    city: str = ""
    latitude: float = 30.0
    longitude: float = 121.0
    timezone: str = "Asia/Shanghai"
    country: str = ""

    def local_tz(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            return ZoneInfo("Asia/Shanghai")

    def local_now(self) -> datetime:
        return datetime.now(self.local_tz())

    def local_date(self) -> date:
        return self.local_now().date()


def season_of(day: date | None = None, latitude: float = 30.0) -> str:
    """按**当地纬度**判断季节。

    Args:
        day: 当地日期；留空用今天
        latitude: 纬度（负数为南半球）

    Returns:
        春 / 夏 / 秋 / 冬 / 全年温和（低纬度）
    """

    day = day or date.today()
    lat = float(latitude)

    # 低纬度（热带）：没有明显四季
    if abs(lat) < 15.0:
        return "全年温和"

    month = day.month
    # 北半球气候学季节：春 3-5 / 夏 6-8 / 秋 9-11 / 冬 12-2
    if lat >= 0:
        if month in (3, 4, 5):
            return "春"
        if month in (6, 7, 8):
            return "夏"
        if month in (9, 10, 11):
            return "秋"
        return "冬"
    # 南半球整体错半年
    if month in (3, 4, 5):
        return "秋"
    if month in (6, 7, 8):
        return "冬"
    if month in (9, 10, 11):
        return "春"
    return "夏"


# ══════════════════ 天气 ══════════════════

# 需要补「季」字的季节名
_SEASON_WITH_SUFFIX = frozenset({"春", "夏", "秋", "冬"})


def season_label(season: str) -> str:
    """把季节名补成可读标签，避免「四季季」这种重复。

    - 空 / 四季 / 全年温和 → 原样返回（不加「季」）
    - 春夏秋冬 → 后面补「季」
    - 其它（人设自定义的季节名）→ 原样返回，不擅自加字
    """

    text = str(season or "").strip()
    if not text:
        return ""
    if text in _SEASON_WITH_SUFFIX:
        return f"{text}季"
    return text


def temp_range_text(low: float, high: float) -> str:
    """温度区间文本；上下限相同时只显示一个数，避免「-4.4~-4.4°C」。"""

    if abs(float(high) - float(low)) < 0.05:
        return f"{float(low):g}°C"
    return f"{float(low):g}~{float(high):g}°C"


@dataclass
class Weather:
    """当日天气快照（含当地时区信息）。

    ``virtual`` 为真时表示这是**虚构地点的手工天气**：不走真实气象接口，
    也不参与「冷/热/雨」这类基于数值的硬约束推断——因为那些阈值对
    「常年飘着细雨」「双月同天」这种描述没有意义。虚拟天气只作为
    自然语言写进提示词，让麦麦自己判断怎么穿。
    """

    city: str = ""
    temp_now: float = 20.0
    temp_max: float = 22.0
    temp_min: float = 18.0
    code: int = 0
    precip_prob: int = 0
    season: str = "四季"
    timezone: str = "Asia/Shanghai"
    latitude: float = 30.0
    available: bool = True
    note: str = ""
    # ── 虚拟地点 ──
    virtual: bool = False
    virtual_text: str = ""      # 用户手写的天气描述
    place: str = ""             # 虚拟地点名（如「雾隐谷」）

    @property
    def rain(self) -> bool:
        # 虚拟天气不做数值推断，交给描述本身
        if self.virtual:
            return False
        return self.precip_prob >= 40 or self.code in _RAIN_CODES

    @property
    def snow(self) -> bool:
        if self.virtual:
            return False
        return self.code in _SNOW_CODES

    @property
    def sunny(self) -> bool:
        if self.virtual:
            return False
        return self.code in {0, 1}

    @property
    def cold(self) -> bool:
        if self.virtual:
            return False
        return self.temp_now <= 10

    @property
    def hot(self) -> bool:
        if self.virtual:
            return False
        return self.temp_now >= 26

    @property
    def big_swing(self) -> bool:
        if self.virtual:
            return False
        return (self.temp_max - self.temp_min) >= 8

    @property
    def label(self) -> str:
        if self.virtual:
            return self.virtual_text or "天候未定"
        if not self.available:
            return self.note or "天气暂不可用"
        return f"{_WMO.get(self.code, '未知天候')} {self.temp_now:g}°C"

    def as_text(self) -> str:
        if self.virtual:
            place = self.place or self.city or "某处"
            bits = [place, self.virtual_text or "天候未定"]
            season_text = season_label(self.season)
            if season_text and season_text != "四季":
                bits.append(season_text)
            return "·".join(b for b in bits if b)
        if not self.available:
            return f"{self.city or '当地'}·{self.note}"
        return (f"{self.city}·{self.label}·{temp_range_text(self.temp_min, self.temp_max)}"
                f"·{season_label(self.season)}")

    def as_prompt(self, sense: SenseProfile | None = None) -> str:
        """喂给生成提示词的天气描述；按敏感度裁剪。"""

        profile = sense or SENSE_PROFILES["human"]

        # ── 虚拟地点：把用户写的情境原样交代，让模型自己发挥 ──
        if self.virtual:
            place = self.place or self.city or "某处"
            desc = self.virtual_text or "天候未定"
            season_text = season_label(self.season)
            tail = f"（这是{place}，{season_text}）" if season_text else f"（这是{place}）"
            if not profile.use_weather_prompt:
                return (f"你在{place}，当地{desc}。你不太受天气影响，"
                        "按自己的性子穿就好。" + tail)
            return (f"你在{place}。当地的天候：{desc}。{tail}"
                    "请结合这个环境决定穿什么——"
                    "虚构世界的天气可以有它自己的逻辑，不必套用现实常识。")

        if not profile.use_weather_prompt:
            return ("你不太受天气影响，天气只作参考，不必因为冷热雨雪改变穿衣。"
                    + (f"（当地是{season_label(self.season)}，{_WMO.get(self.code, '')}）"
                       if self.available else ""))

        if not self.available:
            return f"天气数据暂时取不到，按{self.season}的一般天气考虑。"

        bits = [f"地点{self.city}", f"现在{self.temp_now:g}°C",
                f"全天{temp_range_text(self.temp_min, self.temp_max)}",
                _WMO.get(self.code, ""), season_label(self.season)]
        if self.precip_prob:
            bits.append(f"降水概率{self.precip_prob}%")
        if self.rain:
            bits.append("可能下雨，需要雨具")
        if self.snow:
            bits.append("可能下雪")
        if self.big_swing:
            bits.append("昼夜温差大")
        if self.cold:
            bits.append("偏冷，需要保暖")
        if self.hot:
            bits.append("偏热，穿轻薄一点")
        return "，".join(b for b in bits if b)


def _http_json(url: str, timeout: float) -> object:
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class WeatherSource:
    """带缓存的天气源。城市可留空（不查天气，只按季节）。"""

    def __init__(self, *, city: str, cache_hours: float = 2.0, timeout: float = 8.0,
                 timezone_override: str = "") -> None:
        self._city = city.strip()
        self._cache_seconds = max(300.0, cache_hours * 3600.0)
        self._timeout = timeout
        self._tz_override = timezone_override.strip()
        self._cached: Weather | None = None
        self._cached_at: float = 0.0
        self._geo: Geo | None = None

    @property
    def city(self) -> str:
        return self._city

    @property
    def geo(self) -> Geo:
        """当前地理位置（未解析时给默认值）。"""

        return self._geo or Geo(city=self._city or "默认",
                                timezone=self._tz_override or "Asia/Shanghai")

    def set_city(self, city: str, timezone_override: str = "") -> None:
        city = city.strip()
        tz = timezone_override.strip()
        if city != self._city or tz != self._tz_override:
            self._city = city
            self._tz_override = tz
            self._cached = None
            self._cached_at = 0.0
            self._geo = None

    def local_date(self) -> date:
        """麦麦当地的日期（用于判断「今天」是否换了）。"""

        return self.geo.local_date()

    def local_now_text(self) -> str:
        now = self.geo.local_now()
        return now.strftime("%Y-%m-%d %H:%M")

    def _resolve_geo(self) -> Geo | None:
        if self._geo is not None:
            return self._geo
        if not self._city:
            # 没配城市：只知道时区，纬度给默认值
            self._geo = Geo(city="", timezone=self._tz_override or "Asia/Shanghai")
            return self._geo

        query = urllib.parse.urlencode({"name": self._city, "count": 1, "language": "zh"})
        try:
            data = _http_json(
                f"https://geocoding-api.open-meteo.com/v1/search?{query}", self._timeout
            )
        except Exception:  # noqa: BLE001 - 解析失败只影响天气，不阻断
            return None
        if not isinstance(data, dict):
            return None
        results = data.get("results") or []
        if not results:
            return None
        first = results[0]
        try:
            self._geo = Geo(
                city=self._city,
                latitude=float(first["latitude"]),
                longitude=float(first["longitude"]),
                timezone=self._tz_override or str(first.get("timezone") or "Asia/Shanghai"),
                country=str(first.get("country") or ""),
            )
        except (KeyError, TypeError, ValueError):
            return None
        return self._geo

    def get(self) -> Weather:
        """取天气。失败返回 available=False 的降级对象，不抛异常。"""

        now = time.monotonic()
        if self._cached is not None and (now - self._cached_at) < self._cache_seconds:
            return self._cached

        geo = self._resolve_geo()
        if geo is None:
            geo = Geo(city=self._city, timezone=self._tz_override or "Asia/Shanghai")
        season = season_of(geo.local_date(), geo.latitude)

        fallback = Weather(
            city=self._city or "当地", season=season,
            timezone=geo.timezone, latitude=geo.latitude,
            available=False,
            note=(f"{self._city}天气暂不可用" if self._city else "未配置城市"),
        )
        if not self._city:
            self._cached, self._cached_at = fallback, now
            return fallback

        params = urllib.parse.urlencode({
            "latitude": geo.latitude, "longitude": geo.longitude,
            "current": "temperature_2m,weather_code",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "auto", "forecast_days": 1,
        })
        try:
            data = _http_json(f"https://api.open-meteo.com/v1/forecast?{params}", self._timeout)
        except Exception:  # noqa: BLE001
            self._cached, self._cached_at = fallback, now
            return fallback
        if not isinstance(data, dict):
            self._cached, self._cached_at = fallback, now
            return fallback

        try:
            current = data.get("current") or {}
            daily = data.get("daily") or {}
            t_max = float((daily.get("temperature_2m_max") or [22.0])[0])
            t_min = float((daily.get("temperature_2m_min") or [18.0])[0])
            w = Weather(
                city=self._city,
                temp_now=float(current.get("temperature_2m", (t_max + t_min) / 2)),
                temp_max=t_max,
                temp_min=t_min,
                code=int(current.get("weather_code") or 0),
                precip_prob=int((daily.get("precipitation_probability_max") or [0])[0] or 0),
                season=season,
                timezone=str(data.get("timezone") or geo.timezone),
                latitude=geo.latitude,
                available=True,
            )
        except (KeyError, TypeError, ValueError, IndexError):
            self._cached, self._cached_at = fallback, now
            return fallback

        self._cached, self._cached_at = w, now
        return w