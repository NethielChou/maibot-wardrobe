"""阶段二卡片版式测试（纯 HTML 断言，不启动浏览器）。

覆盖：
1. Hero 双中点 Bug 修复（空字段过滤后再拼 ·）
2. color_of 微调：白 → 暖米白、透明 → 浅蓝灰
3. 分层自适应网格（1/2/3/4 件的列数）
4. 配色条**绝不读隐私层颜色**（防反推）
5. L5 贴身层严格由 effective_mode 驱动（full/count/off）
6. 织物材质 class 注入
7. 严格无 emoji（含新增槽位与妆造）
8. 双主题 data-theme 切换
"""

from __future__ import annotations

import re
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

_PKG = "mw_cards_v3"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_cards_v3 import cards  # noqa: E402
from mw_cards_v3.visibility import project  # noqa: E402

FAILED = 0

# 覆盖常见 emoji 区段（卡片正文里一个都不该有）
EMOJI_RE = re.compile(
    "[" "\U0001F300-\U0001FAFF" "\U0001F000-\U0001F2FF"
    "\u2600-\u27BF" "\uFE0F" "\u2B00-\u2BFF" "]"
)


def ok(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


FULL = {
    "panties": {"name": "白色纯棉内裤", "color": "白"},
    "bra": {"name": "白色蕾丝文胸", "color": "白"},
    "intimate": [
        {"name": "黑色蕾丝吊带袜夹", "color": "黑"},
        {"name": "细链脚踝环", "color": "银"},
    ],
    "top": {"name": "白色水手服衬衫", "color": "白", "detail": "领口别着一颗小别针"},
    "bottom": {"name": "藏青格纹半身裙", "color": "藏青"},
    "outer": {"name": "奶黄色针织开衫", "color": "奶黄"},
    "socks": {"name": "白色过膝长袜", "color": "白"},
    "shoes": {"name": "黑色圆头小皮鞋", "color": "黑"},
    "wig": {"name": "浅粉色双马尾长假发", "color": "樱粉"},
    "eyewear": {"name": "细框圆片平光镜", "color": "金"},
    "jewelry": [{"name": "银色小铃铛项链", "color": "银"}],
    "accessory": [{"name": "米色贝雷帽", "color": "米白"}],
    "cosmetics": [{"name": "豆沙色水光唇釉", "color": "豆沙"}],
    "perfume": {"name": "白桃雪松淡香水", "color": "透明"},
    "prop": [{"name": "米色帆布托特包", "color": "米白"}],
}
STYLING = {
    "hair": "戴着假发的低双马尾", "hair_color": "浅粉（假发）",
    "makeup": "清透底妆", "scent": "白桃雪松尾调",
}


def text_of(html: str) -> str:
    """去掉 style 与标签，只留正文。"""
    body = re.sub(r"<style.*?</style>", "", html, flags=re.S)
    return re.sub(r"<[^>]+>", "", body)


def body_of(html: str) -> str:
    """只留 <body> 之后的部分（排除 <style> 里的 CSS 类名定义）。"""

    idx = html.find("<body")
    return html[idx:] if idx >= 0 else html


def main() -> int:
    print("=== 1. Hero 双中点 Bug 修复 ===")
    v = project(FULL, mode="always", channel="private", styling=STYLING)
    h1 = cards.build_html(v, theme="retro", weather_text=" · 冬 晴 8°C", day_text="杭州 · ")
    ok("正常情况不出现「· ·」", "· ·" not in text_of(h1),
       repr([l for l in text_of(h1).split("\n") if "·" in l][:2]))

    h2 = cards.build_html(v, theme="retro", weather_text="", day_text="杭州")
    ok("weather 为空时只剩城市", "杭州" in text_of(h2) and "· ·" not in text_of(h2))
    h3 = cards.build_html(v, theme="retro", weather_text="冬 晴", day_text="")
    ok("day 为空时不出现前导 ·", "· 冬 晴" not in text_of(h3),
       repr([l for l in text_of(h3).split("\n") if "冬" in l][:2]))
    h4 = cards.build_html(v, theme="retro", weather_text="", day_text="")
    ok("两者都空时 date 整块不渲染", 'class="date"' not in h4)

    print("\n=== 2. color_of 微调 ===")
    ok("「白」= #f4f4f0（暖米白，防隐身）", cards.color_of("白") == "#f4f4f0",
       cards.color_of("白"))
    ok("「透明」= #e8eef2", cards.color_of("透明") == "#e8eef2", cards.color_of("透明"))
    ok("未知色走 fallback", cards.color_of("玄色") == cards.FALLBACK_COLOR)
    ok("子串匹配仍生效（浅灰→灰）", cards.color_of("浅灰") == cards.COLOR_HEX["浅灰"])

    print("\n=== 3. 分层自适应网格 ===")
    for n, expect_cls in ((1, "c1"), (2, "c2"), (3, "c3"), (4, "c4")):
        got = cards._grid_class(n)
        ok(f"{n} 件 → {expect_cls}", got == expect_cls, got)

    # L1 主穿搭：只有 top+bottom → 2 件双列
    two = {"top": FULL["top"], "bottom": FULL["bottom"]}
    ht = cards.build_html(project(two, mode="never", channel="private"))
    ok("2 件主穿搭用 c2 双列", 'class="grid-p c2"' in ht)
    # 加 outer → 3 件三列
    three = dict(two, outer=FULL["outer"])
    ht3 = cards.build_html(project(three, mode="never", channel="private"))
    ok("3 件主穿搭用 c3 三列", 'class="grid-p c3"' in ht3)
    # 只有 onepiece → 1 件单列
    one = {"onepiece": {"name": "碎花连衣裙", "color": "樱粉"}}
    ht1 = cards.build_html(project(one, mode="never", channel="private"))
    ok("1 件主穿搭用 c1 单列", 'class="grid-p c1"' in ht1)

    # L2 配套：袜子+鞋 2 件双列；加假发+眼镜 4 件 2×2
    pair2 = {"socks": FULL["socks"], "shoes": FULL["shoes"]}
    hp2 = cards.build_html(project(pair2, mode="never", channel="private"))
    ok("2 件配套用 grid-c c2", 'class="grid-c c2"' in hp2)
    pair4 = dict(pair2, wig=FULL["wig"], eyewear=FULL["eyewear"])
    hp4 = cards.build_html(project(pair4, mode="never", channel="private"))
    ok("4 件配套用 grid-c c4（2×2）", 'class="grid-c c4"' in hp4)

    # 单件不再占整行留空（c1 而非 c2）
    pair1 = {"shoes": FULL["shoes"]}
    hp1 = cards.build_html(project(pair1, mode="never", channel="private"))
    ok("单件配套用 c1（消灭右半边空洞）", 'class="grid-c c1"' in hp1)

    print("\n=== 4. 配色条绝不读隐私层 ===")
    # Codex 建议：每个公开槽位都必须明确「参与」或「跳过」配色，
    # 防止将来新增槽位忘加白名单导致静默丢失。
    from mw_cards_v3.decision import DISCREET_SLOTS, SLOTS
    weighted = {s for s, _w in cards._PALETTE_WEIGHT}
    all_slots = set(SLOTS)
    ok("配色白名单里没有隐私槽位",
       not (weighted & set(DISCREET_SLOTS)),
       f"重叠={weighted & set(DISCREET_SLOTS)}")
    ok("配色白名单里的槽位都真实存在",
       weighted <= all_slots, f"多余={weighted - all_slots}")
    unweighted = all_slots - weighted - set(DISCREET_SLOTS)
    ok("未参与配色的公开槽位是有意跳过（implant/cosmetics/perfume）",
       unweighted == {"implant", "cosmetics", "perfume"}, f"{sorted(unweighted)}")

    # 只给隐私层颜色，配色条应该完全不渲染
    only_discreet = {
        "bra": {"name": "玫红文胸", "color": "红"},
        "panties": {"name": "酒红内裤", "color": "酒红"},
        "intimate": [{"name": "墨绿私物", "color": "墨绿"}],
        "top": {"name": "白衬衫", "color": "白"},
    }
    vo = project(only_discreet, mode="always", channel="private")
    ho = cards.build_html(vo)
    segs, words = cards._palette(vo)
    ok("配色条只含非隐私槽位的色", words == ["白"], f"{words}")
    ok("隐私层颜色没进配色条",
       not ({"红", "酒红", "墨绿"} & set(words)), f"{words}")
    # 直接读配色条 DOM 的色段，不要扫整页 HTML（会先命中样式表）
    if "palette-bar" in ho:
        bar = ho.split('class="palette-bar"')[1].split("</div>")[0]
        ok("隐私层色值没出现在配色条色段", "#d9534f" not in bar and "#8c2f39" not in bar, bar[:200])

    print("\n=== 5. L5 贴身层由 effective_mode 驱动 ===")
    v_full = project(FULL, mode="always", channel="private")
    h_full = cards.build_html(v_full)
    ok("full：渲染贴身层大卡", "贴身层" in text_of(h_full))
    ok("full：显示 PRIVATE 徽标", "PRIVATE" in h_full)
    ok("full：显示 intimate 品名", "黑色蕾丝吊带袜夹" in text_of(h_full))

    v_cnt = project(FULL, mode="count_only", channel="private")
    h_cnt = cards.build_html(v_cnt)
    ok("count：折叠成计数条", "countbar" in body_of(h_cnt))
    ok("count：显示件数", "已穿戴" in text_of(h_cnt))
    ok("count：不含任何隐私层品名",
       "黑色蕾丝吊带袜夹" not in text_of(h_cnt) and "白色蕾丝文胸" not in text_of(h_cnt))

    v_off = project(FULL, mode="never", channel="private")
    h_off = cards.build_html(v_off)
    ok("off：整块不渲染", "贴身层" not in text_of(h_off))
    ok("off：也不出计数条", "countbar" not in body_of(h_off))

    print("\n=== 6. 织物材质 class ===")
    ok("针织 → tex-knit", cards.texture_of("奶黄色针织开衫") == "tex-knit")
    ok("格纹 → tex-plaid", cards.texture_of("藏青格纹半身裙") == "tex-plaid")
    ok("蕾丝 → tex-lace", cards.texture_of("黑色蕾丝吊带袜夹") == "tex-lace")
    ok("牛仔 → tex-denim", cards.texture_of("直筒牛仔裤") == "tex-denim")
    ok("皮革 → tex-sheen", cards.texture_of("黑色皮质腰带") == "tex-sheen")
    ok("义体 → tex-tech", cards.texture_of("赛博义体组件") == "tex-tech")
    ok("认不出 → 空串", cards.texture_of("白色水手服衬衫") == "")

    htex = cards.build_html(project(FULL, mode="never", channel="private"))
    ok("HTML 里出现 tex-knit", "tex-knit" in htex)
    ok("HTML 里出现 tex-plaid", "tex-plaid" in htex)

    print("\n=== 7. 严格无 emoji ===")
    for theme in ("retro", "soft"):
        h = cards.build_html(project(FULL, mode="always", channel="private", styling=STYLING),
                             theme=theme)
        found = EMOJI_RE.findall(text_of(h))
        ok(f"{theme} 正文零 emoji", not found, f"{found[:5]}")
    # 赛博样例（含 implant）
    cyber = {
        "top": {"name": "碳纤维短上衣", "color": "深蓝"},
        "bottom": {"name": "战术工装长裤", "color": "黑"},
        "shoes": {"name": "高帮战术靴", "color": "黑"},
        "implant": [{"name": "仿生关节组件", "color": "银"},
                    {"name": "能源核心", "color": "蓝"}],
    }
    hc = cards.build_html(project(cyber, mode="never", channel="private"))
    found = EMOJI_RE.findall(text_of(hc))
    ok("赛博版正文零 emoji", not found, f"{found[:5]}")
    ok("植入结构区块已渲染", "嵌入结构" in text_of(hc))

    print("\n=== 8. 双主题 data-theme ===")
    hr = cards.build_html(v, theme="retro")
    hs = cards.build_html(v, theme="soft")
    ok("retro 主题标记", 'data-theme="retro"' in hr)
    ok("soft 主题标记", 'data-theme="soft"' in hs)
    ok("retro 有硬阴影（零模糊）", "box-shadow:3px 3px 0" in hr)
    ok("soft 无硬阴影", "box-shadow:3px 3px 0" not in hs)
    ok("retro 有竖色条", "width:4px;height:15px" in hr)
    ok("soft 有圆点", "width:9px;height:9px;border-radius:50%" in hs)
    ok("retro 有编号", 'class="num"' in hr)
    ok("soft 无编号", 'class="num"' not in hs)

    print("\n=== 9. 禁用高开销模糊 ===")
    ok("CSS 无 filter:blur", "filter:blur" not in hr.replace(" ", ""))
    ok("CSS 无 filter: blur", "filter: blur" not in hr)
    ok("硬约束：固定 760px 宽", "width:760px" in hr)

    print("\n=== 10. 空数据容错 ===")
    empty = project({}, mode="never", channel="private")
    he = cards.build_html(empty)
    ok("空穿搭不报错", isinstance(he, str) and len(he) > 100)
    ok("空穿搭无配色条", "palette-bar" not in body_of(he))
    ok("空穿搭无手记", "搭配手记" not in text_of(he))

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())