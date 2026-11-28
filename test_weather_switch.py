"""天气硬约束开关 + 常穿计数显示 自测。

覆盖两个用户反馈：
1. 「常穿 高帮帆布鞋 ×4」容易被误读成「有 4 件」——应改写成「穿过 4 次」。
2. 天气硬约束需要能手动关闭（不必依赖人设自动判断）。
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

_PKG = "mw_weather_switch"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_weather_switch.config import WeatherSection  # noqa: E402
from mw_weather_switch.decision import check  # noqa: E402

FAILED = 0


def check_it(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


class FakeWeather:
    """0°C 冷天，用来触发「太冷必须有外套」的天气告警。

    字段名对齐 decision._weather_errors 实际读取的属性。
    """

    available = True
    cold = True
    rain = False
    snow = False
    hot = False
    big_swing = False
    temp_now = 0.0
    season = "冬"

    def describe(self) -> str:
        return "当地是冬，晴，0°C"


COLD_OUTFIT = {
    "top": {"name": "短袖T恤", "color": "白"},
    "bottom": {"name": "短裤", "color": "黑"},
    "panties": {"name": "内裤", "color": "白"},
    "socks": {"name": "船袜", "color": "白"},
    "shoes": {"name": "凉鞋", "color": "黑"},
}


def main() -> int:
    print("=== 1. 配置字段存在且默认开启 ===")
    ws = WeatherSection()
    check_it("WeatherSection 有 enforce_weather 字段", hasattr(ws, "enforce_weather"))
    check_it("默认值为 True（保持原有行为）", ws.enforce_weather is True,
             f"实际 {ws.enforce_weather}")

    print("\n=== 2. 关掉硬约束后，0°C 穿短袖不再被拦 ===")
    w = FakeWeather()
    on = check(COLD_OUTFIT, weather=w, enforce_weather=True)
    off = check(COLD_OUTFIT, weather=w, enforce_weather=False)
    check_it("开启时被拦下（有错误）", on.ok is False and bool(on.errors),
             f"错误数={len(on.errors)}")
    check_it("关闭时放行（只剩结构校验）", off.ok is True,
             f"错误={off.errors}")

    print("\n=== 3. 结构校验不受开关影响 ===")
    bad = {"top": {"name": "", "color": ""}}  # 缺名字/颜色/主穿搭/必需件
    r = check(bad, weather=None, enforce_weather=False)
    check_it("关掉天气约束后，结构错误仍然拦", r.ok is False,
             f"错误数={len(r.errors)}")

    print("\n=== 4. 常穿显示不再用容易误解的 ×N ===")
    report_src = (HERE / "report.py").read_text(encoding="utf-8")
    check_it("已移除 `×{it.wear_count}` 写法", "×{it.wear_count}" not in report_src)
    check_it("常穿行改为「（N 次）」写法", "{it.wear_count} 次" in report_src)
    check_it("常穿标题说明了括号含义", "括号里是穿过的次数" in report_src)
    check_it("展开明细也改成「穿过 N 次」", "穿过 {it.wear_count} 次" in report_src)

    print("\n=== 5. generation 读取两个开关 ===")
    gen_src = (HERE / "generation.py").read_text(encoding="utf-8")
    check_it("读取 config.weather.enforce_weather", "config.weather" in gen_src and "enforce_weather" in gen_src)
    check_it("与 sense 判定做 AND 组合", "config_enforce and sense_enforce" in gen_src)

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())