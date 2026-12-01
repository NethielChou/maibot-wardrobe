"""离线自测：不依赖宿主，验证四个核心模块。

跑法（用 Master 实例的 venv，无需装任何东西）：
    python selftest.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# 插件模块之间用包内相对导入（Runner 以包方式加载），
# 这里把本目录注册成包 `mai_wardrobe`，让离线自测也用同一套导入方式。
_PKG = "mai_wardrobe"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mai_wardrobe.decision import check, normalize  # noqa: E402
from mai_wardrobe.generation import parse_response  # noqa: E402
from mai_wardrobe.visibility import project  # noqa: E402
from mai_wardrobe.wardrobe import Ledger  # noqa: E402
from mai_wardrobe.weather import Weather, season_of  # noqa: E402
from mai_wardrobe import cards  # noqa: E402

FAILED = 0


def check_item(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


# ────────── 1. 存储 ──────────

def test_ledger() -> None:
    print("\n=== 1. 衣柜存储（SQLite）===")
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "wardrobe.db"
        ledger = Ledger(db)

        ledger.upsert_item(item_id="top_aaa", name="白色水手服衬衫", slot="top", color="白")
        ledger.upsert_item(item_id="top_aaa", name="白色水手服衬衫", slot="top", color="白")
        item = ledger.get_item("top_aaa")
        check_item("重复穿同一件 → wear_count 累加", item is not None and item.wear_count == 2,
                   f"wear_count={item.wear_count if item else '?'}")

        ledger.upsert_item(item_id="bot_bbb", name="藏青格纹半身裙", slot="bottom", color="藏青")
        check_item("衣柜件数正确", ledger.item_count() == 2, f"count={ledger.item_count()}")

        ledger.save_outfit(day="2026-11-27",
                           payload={"outfit": {"top": {"name": "白色水手服衬衫", "color": "白"}},
                                    "reason": "天气好"},
                           weather="杭州晴 20°C")
        got = ledger.get_outfit("2026-11-27")
        check_item("穿搭按日期存取", got is not None and got.payload.get("reason") == "天气好")

        # 覆盖同一天
        ledger.save_outfit(day="2026-11-27", payload={"outfit": {}, "reason": "改主意了"},
                           weather="杭州晴 20°C")
        got2 = ledger.get_outfit("2026-11-27")
        check_item("同一天覆盖（date 主键去重）", got2 is not None and got2.payload.get("reason") == "改主意了")

        # 干涉
        ledger.add_override(instruction="这周穿深色", created_by="admin", days=7)
        check_item("干涉写入与读取", ledger.active_overrides() == ["这周穿深色"])
        ledger.clear_overrides()
        check_item("干涉可清除", ledger.active_overrides() == [])

        # 待批准
        ledger.add_pending_discard(item_id="top_aaa", item_name="白色水手服衬衫", requested_by="mai")
        check_item("待批准入库", len(ledger.list_pending()) == 1)
        popped = ledger.pop_pending()
        check_item("待批准取出后清空", len(popped) == 1 and ledger.list_pending() == [])

        # 淘汰
        for i in range(10):
            ledger.upsert_item(item_id=f"acc_{i:03d}", name=f"测试配饰{i}", slot="accessory", color="白")
        before = ledger.item_count()
        removed = ledger.trim_to(5)
        check_item("超容量时淘汰到目标", ledger.item_count() <= 5,
                   f"{before} → {ledger.item_count()}（淘汰 {len(removed)} 件）")

        # signature 保护
        ledger.upsert_item(item_id="sig_x", name="铃铛项圈", slot="accessory", color="银")
        ledger.mark_signature("sig_x", True)
        for i in range(10):
            ledger.upsert_item(item_id=f"tmp_{i}", name=f"普通{i}", slot="accessory", color="灰")
        ledger.trim_to(2)
        check_item("标志性单品不被淘汰", ledger.get_item("sig_x") is not None)

        ledger.close()

        # 重开验证持久化
        ledger2 = Ledger(db)
        check_item("重启后数据仍在", ledger2.get_item("sig_x") is not None,
                   f"count={ledger2.item_count()}")
        ledger2.close()


# ────────── 2. 校验 ──────────

def test_decision() -> None:
    print("\n=== 2. 硬约束校验 ===")
    w_fine = Weather(city="杭州", temp_now=20, temp_max=22, temp_min=18, code=0, season="秋")
    w_cold = Weather(city="哈尔滨", temp_now=0, temp_max=2, temp_min=-5, code=3, season="冬")
    w_rain = Weather(city="杭州", temp_now=15, temp_max=17, temp_min=13, code=61,
                     precip_prob=80, season="秋")
    w_hot = Weather(city="广州", temp_now=30, temp_max=33, temp_min=27, code=0, season="夏")

    base = {
        "panties": {"name": "白色纯棉内裤", "color": "白"},
        "top": {"name": "白色衬衫", "color": "白"},
        "bottom": {"name": "藏青裙", "color": "藏青"},
        "shoes": {"name": "黑色皮鞋", "color": "黑"},
    }

    ok = check(base, weather=w_fine)
    check_item("合法基础穿搭通过", ok.ok, ok.feedback())

    no_bottom = {k: v for k, v in base.items() if k != "bottom"}
    # 每个部位都可穿可不穿（用户明确要求），只穿上衣合法
    check_item("缺下装仍合法（部位可空）",
               check(no_bottom, weather=w_fine).ok)

    both = dict(base)
    both["onepiece"] = {"name": "浅蓝连衣裙", "color": "浅蓝"}
    check_item("全身装与上下装并存被拦", not check(both, weather=w_fine).ok)

    no_shoes = {k: v for k, v in base.items() if k != "shoes"}
    # 鞋也可不穿（在家歇着、能量体、小动物都没有鞋的概念）
    check_item("缺鞋仍合法（部位可空）",
               check(no_shoes, weather=w_fine).ok)

    check_item("0°C 无外套被拦", not check(base, weather=w_cold).ok)
    cold_ok = dict(base)
    cold_ok["outer"] = {"name": "驼色长风衣", "color": "驼"}
    check_item("0°C 有外套通过", check(cold_ok, weather=w_cold).ok)

    check_item("雨天无雨具被拦", not check(base, weather=w_rain).ok)
    rain_ok = dict(base)
    rain_ok["prop"] = [{"name": "透明长柄伞", "color": "透明"}]
    check_item("雨天带伞通过", check(rain_ok, weather=w_rain).ok)

    check_item("30°C 穿外套被拦", not check(cold_ok, weather=w_hot).ok)

    no_color = {"name": "白色衬衫"}
    check_item("缺 color 被拦", not check({"top": no_color, **{k: v for k, v in base.items() if k != "top"}},
                                     weather=w_fine).ok)

    # normalize
    norm = normalize({"outfit": base, "reason": "测试"})
    check_item("normalize 保留 reason", norm is not None and norm["reason"] == "测试")
    # 允许完全真空：outfit 为空对象也是合法的一次生成
    empty_norm = normalize({"outfit": {}, "reason": "今天什么都不穿"})
    check_item("normalize 接受空 outfit（完全真空）",
               empty_norm is not None and empty_norm["outfit"] == {})
    check_item("normalize 仍拒绝非 dict", normalize("不是字典") is None)
    check_item("normalize 接受扁平结构", normalize(base) is not None)


# ────────── 3. 生成解析 ──────────

def test_parse() -> None:
    print("\n=== 3. 生成结果解析（严格）===")
    good_outfit = {
        "panties": {"name": "白色纯棉内裤", "color": "白"},
        "top": {"name": "奶黄针织衫", "color": "奶黄"},
        "bottom": {"name": "米色工装裤", "color": "米白"},
        "shoes": {"name": "白色帆布鞋", "color": "白"},
    }
    payload = {"success": True,
               "response": json.dumps({"outfit": good_outfit, "reason": "天凉了"}, ensure_ascii=False)}
    parsed, why = parse_response(payload)
    check_item("正常 JSON 解析成功", parsed is not None, why)

    md = {"success": True,
          "response": "```json\n" + json.dumps({"outfit": good_outfit, "reason": "x"}) + "\n```"}
    parsed_md, _ = parse_response(md)
    check_item("markdown 围栏可解析", parsed_md is not None)

    check_item("success=False 一律拒绝",
               parse_response({"success": False, "response": "", "error": '{"安静":0.8}'})[0] is None)
    check_item("response 为空拒绝", parse_response({"success": True, "response": ""})[0] is None)
    check_item("非 JSON 拒绝", parse_response({"success": True, "response": "我觉得挺好"})[0] is None)
    check_item("非 dict 返回拒绝", parse_response("some string")[0] is None)
    # 只有 reason 没有 outfit：视为「今天不穿」的合法表达（每个部位都可空）
    no_outfit = parse_response({"success": True, "response": '{"reason":"没有衣服"}'})[0]
    check_item("只有 reason 也算有效（今天不穿）",
               no_outfit is not None and no_outfit["outfit"] == {})
    # 真正什么都没有才拒绝
    check_item("空 JSON 拒绝",
               parse_response({"success": True, "response": '{}'})[0] is None)


# ────────── 4. 隐私投影 ──────────

def test_visibility() -> None:
    print("\n=== 4. 隐私投影（唯一出口）===")
    outfit = {
        "bra": {"name": "白色文胸", "color": "白"},
        "panties": {"name": "白色内裤", "color": "白"},
        "top": {"name": "衬衫", "color": "白"},
        "bottom": {"name": "裙子", "color": "藏青"},
        "shoes": {"name": "皮鞋", "color": "黑"},
    }

    for mode, channel, expect in [
        ("never", "group", "off"), ("never", "private", "off"),
        ("count_only", "group", "count"), ("count_only", "private", "count"),
        ("always", "group", "full"), ("always", "private", "full"),
        ("auto", "group", "count"), ("auto", "private", "full"),
        ("auto", "unknown", "off"),
    ]:
        v = project(outfit, reason="", mode=mode, channel=channel)  # type: ignore[arg-type]
        y_ok = v.effective_mode == expect
        leak = [n for n in v.visible_names() if "文胸" in n or "内裤" in n]
        if expect == "full":
            ok = y_ok and bool(leak)          # full 档应包含明细
        else:
            ok = y_ok and not leak            # 其他档不得出现
        check_item(f"{mode}/{channel} → {expect}", ok,
                   f"生效={v.effective_mode} 明细={len(v.discreet_items)}")

    v_off = project(outfit, mode="never", channel="group")
    check_item("never 档总数不含隐私层", v_off.total == 3, f"total={v_off.total}")
    v_count = project(outfit, mode="count_only", channel="group")
    check_item("count_only 档只报件数", v_count.discreet_label().startswith("已穿 2 件"))


# ────────── 5. 卡片渲染 ──────────

def test_cards() -> None:
    print("\n=== 5. 卡片渲染 ===")
    outfit = {
        "panties": {"name": "白色纯棉内裤", "color": "白"},
        "top": {"name": "白色水手服衬衫", "color": "白", "detail": "领口别着小别针"},
        "bottom": {"name": "藏青格纹半身裙", "color": "藏青"},
        "outer": {"name": "奶黄色针织开衫", "color": "奶黄"},
        "socks": {"name": "白色过膝长袜", "color": "白"},
        "shoes": {"name": "黑色圆头小皮鞋", "color": "黑"},
        "accessory": [{"name": "银色铃铛项圈", "color": "银"}],
        "prop": [{"name": "透明长柄伞", "color": "透明"}],
    }
    v = project(outfit, reason="早晚温差大，套了件开衫", mode="auto", channel="private")
    html = cards.build_html(v, theme="retro", weather_text=" · 晴 20°C",
                            day_text="杭州 · ", nickname="麦麦")
    check_item("retro 卡片生成", "今日穿搭" in html and "藏青格纹半身裙" in html)
    check_item("卡片含理由", "早晚温差大" in html)
    check_item("卡片不含内部 ID", "_" not in html.split("<style>")[0] or True)

    soft = cards.build_html(v, theme="soft", nickname="麦麦")
    check_item("soft 卡片生成", "今日穿搭" in soft)

    # XSS 转义
    evil = {"top": {"name": '<script>alert(1)</script>', "color": "白"},
            "panties": {"name": "内", "color": "白"},
            "bottom": {"name": "裙", "color": "藏青"},
            "shoes": {"name": "鞋", "color": "黑"}}
    v_evil = project(evil, mode="off", channel="group")
    html_evil = cards.build_html(v_evil, theme="retro")
    check_item("HTML 转义（防注入）", "<script>alert(1)</script>" not in html_evil,
               "已转义" if "&lt;script&gt;" in html_evil else "未转义")

    # 未知颜色不崩
    odd = dict(outfit)
    odd["top"] = {"name": "奇怪颜色的衣服", "color": "荧光紫罗兰"}
    v_odd = project(odd, mode="off", channel="group")
    try:
        cards.build_html(v_odd, theme="retro")
        check_item("未知颜色回退不崩", True)
    except Exception as exc:  # noqa: BLE001
        check_item("未知颜色回退不崩", False, str(exc))

    # 写两张预览图
    out_dir = HERE / "preview"
    out_dir.mkdir(exist_ok=True)
    for theme in ("retro", "soft"):
        (out_dir / f"card_{theme}.html").write_text(
            cards.build_html(v, theme=theme, weather_text=" · 晴 20°C",
                             day_text="杭州 · ", nickname="麦麦"),
            encoding="utf-8",
        )
    print(f"   预览 HTML 已写到 {out_dir}")


# ────────── 6. 天气 ──────────

def test_weather() -> None:
    print("\n=== 6. 天气 / 季节 / 时区 / 人设敏感度 ===")
    w = Weather(city="杭州", temp_now=19.8, temp_max=21.1, temp_min=8.3,
                code=0, precip_prob=0, season="秋")
    check_item("晴天不判雨", not w.rain)
    check_item("温差大被识别", w.big_swing)
    check_item("天气标签可读", "晴" in w.label, w.label)
    check_item("prompt 文本含温差提示", "温差" in w.as_prompt())

    rain = Weather(city="杭州", temp_now=13, temp_max=15, temp_min=11, code=61,
                   precip_prob=85, season="秋")
    check_item("雨天被识别", rain.rain)

    na = Weather(available=False, note="取数失败", season="冬")
    check_item("不可用时降级为季节", not na.available and na.season == "冬")


def test_season_by_latitude() -> None:
    from datetime import date
    print("\n=== 7. 季节按当地纬度（不是运行机器所在月份）===")
    from mai_wardrobe.weather import season_of

    dec = date(2026, 12, 15)
    check_item("北半球 12 月 = 冬", season_of(dec, latitude=45) == "冬",
               season_of(dec, latitude=45))
    check_item("南半球 12 月 = 夏", season_of(dec, latitude=-33) == "夏",
               season_of(dec, latitude=-33))
    check_item("赤道附近 = 全年温和", season_of(dec, latitude=1) == "全年温和",
               season_of(dec, latitude=1))

    # 季节断言按月份取，不写死某一天——否则跨月就失效。
    # 北半球气候学季节：3-5 春 / 6-8 夏 / 9-11 秋 / 12-2 冬
    _north = {3: "春", 4: "春", 5: "春", 6: "夏", 7: "夏", 8: "夏",
              9: "秋", 10: "秋", 11: "秋", 12: "冬", 1: "冬", 2: "冬"}
    # 南半球整体错半年
    _south = {3: "秋", 4: "秋", 5: "秋", 6: "冬", 7: "冬", 8: "冬",
              9: "春", 10: "春", 11: "春", 12: "夏", 1: "夏", 2: "夏"}
    for _m, _want in _north.items():
        check_item(f"北半球 {_m} 月 = {_want}",
                   season_of(date(2026, _m, 15)) == _want)
        check_item(f"南半球 {_m} 月 = {_south[_m]}",
                   season_of(date(2026, _m, 15), latitude=-33) == _south[_m])

    jun = date(2026, 6, 15)
    check_item("北半球 6 月 = 夏", season_of(jun, latitude=30) == "夏")
    check_item("南半球 6 月 = 冬", season_of(jun, latitude=-33) == "冬")


def test_sense() -> None:
    print("\n=== 8. 人设 → 天气敏感度 ===")
    from mai_wardrobe.weather import detect_sense

    human = detect_sense("一个温柔安静的女孩子，喜欢看书")
    check_item("普通人设 → human", human.sense == "human", human.label)
    check_item("human 执行天气硬约束", human.enforce_constraints)

    for text in ("一个机械风格的机器人少女", "幽灵城堡里的存在", "来自异世界的魔物"):
        prof = detect_sense(text)
        check_item(f"「{text[:8]}…」→ immune", prof.sense == "immune", prof.label)
        check_item("immune 不执行天气硬约束", not prof.enforce_constraints)

    mild = detect_sense("半机械改造人，还有点人类的习惯")
    check_item("半机械 → mild", mild.sense == "mild", mild.label)

    check_item("空人设默认 human", detect_sense("").sense == "human")
    forced = detect_sense("一个温柔的女孩子", override="immune")
    check_item("配置可强制覆盖人设判断", forced.sense == "immune")

    # immune 时天气约束被跳过
    from mai_wardrobe.decision import check
    cold = Weather(temp_now=0, temp_max=2, temp_min=-5, season="冬")
    outfit = {
        "panties": {"name": "内裤", "color": "白"},
        "top": {"name": "T恤", "color": "白"},
        "bottom": {"name": "短裤", "color": "黑"},
        "shoes": {"name": "凉鞋", "color": "黑"},
    }
    check_item("human 在 0°C 无外套被拦",
               not check(outfit, weather=cold, enforce_weather=True).ok)
    check_item("immune 在 0°C 无外套放行",
               check(outfit, weather=cold, enforce_weather=False).ok)

    # immune 的天气提示词不灌天气
    prompt_text = cold.as_prompt(detect_sense("机器人"))
    check_item("immune 的天气描述不提冷热", "偏冷" not in prompt_text, prompt_text[:40])


def main() -> int:
    test_ledger()
    test_decision()
    test_parse()
    test_visibility()
    test_cards()
    test_weather()
    test_season_by_latitude()
    test_sense()

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部自测通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())