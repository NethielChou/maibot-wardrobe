"""v0.3.0 阶段一专项测试：多件隐私槽位 + implant 图标隔离。

重点覆盖用户明确要求的两块：

A. ``intimate`` 含 2 件以上单品时，在 full / count / off 三种后台档位下的
   ``discreet_count``、``discreet_items`` 以及 ``report.py`` 输出结果。

B. 「魔导核心 → 🔮」「能源核心 → ⚙️」的图标用例，验证「核心」这个通用词
   没有污染奇幻规则。
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

_PKG = "mw_v3"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_v3.decision import DISCREET_SLOTS, SLOTS, STYLING, normalize, normalize_styling  # noqa: E402
from mw_v3.icons import SLOT_ICON, item_icon  # noqa: E402
from mw_v3.report import format_outfit  # noqa: E402
from mw_v3.visibility import project  # noqa: E402

FAILED = 0


def ok(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


# 3 件 intimate + 2 件常规隐私层 = 5 件隐私层
OUTFIT = {
    "top": {"name": "白色水手服衬衫", "color": "白"},
    "bottom": {"name": "藏青格纹半身裙", "color": "藏青"},
    "socks": {"name": "白色过膝长袜", "color": "白"},
    "shoes": {"name": "黑色圆头小皮鞋", "color": "黑"},
    "bra": {"name": "白色蕾丝文胸", "color": "白"},
    "panties": {"name": "白色纯棉内裤", "color": "白"},
    "intimate": [
        {"name": "黑色蕾丝吊带袜夹", "color": "黑"},
        {"name": "细链脚踝环", "color": "银"},
        {"name": "丝质腰封", "color": "酒红"},
    ],
}


def main() -> int:
    print("=" * 70)
    print("A. 多件 intimate 在三种后台档位下的行为")
    print("=" * 70)

    n_intimate = len(OUTFIT["intimate"])
    n_plain = 2  # bra + panties
    total = n_intimate + n_plain

    # ── full：后台开启明细 ──
    print("\n── full 档（后台开启明细展示）──")
    v_full = project(OUTFIT, mode="always", channel="private")
    ok("effective_mode = full", v_full.effective_mode == "full", v_full.effective_mode)
    ok(f"discreet_count = {total}（2 常规 + 3 intimate）",
       v_full.discreet_count == total, f"实际 {v_full.discreet_count}")
    ok(f"discreet_items 逐件平铺 = {total} 件",
       len(v_full.discreet_items) == total, f"实际 {len(v_full.discreet_items)}")
    ok("每件都带 slot 字段",
       all("slot" in it for it in v_full.discreet_items),
       f"{[it.get('slot') for it in v_full.discreet_items]}")
    ok("intimate 的 3 件 slot 都是 intimate",
       sum(1 for it in v_full.discreet_items if it.get("slot") == "intimate") == 3)
    ok("bra / panties 各 1 件",
       sum(1 for it in v_full.discreet_items if it.get("slot") == "bra") == 1
       and sum(1 for it in v_full.discreet_items if it.get("slot") == "panties") == 1)
    ok("隐私层不出现在 slots（已剥离）",
       not ({"bra", "panties", "intimate"} & set(v_full.slots)))

    text_full = format_outfit(v_full)
    print("\n  report 输出（full）：")
    for line in text_full.splitlines():
        print(f"    {line}")
    print()
    ok("文字含 3 件 intimate 品名",
       all(it["name"] in text_full for it in OUTFIT["intimate"]))
    ok("文字用「私密穿戴物」标签（来自真实 slot）",
       text_full.count("私密穿戴物") == 3, f"出现 {text_full.count('私密穿戴物')} 次")
    ok("文字含 bra 标签", "文胸" in text_full)
    ok("文字含 panties 标签", "内裤" in text_full)

    # ── count：只报件数 ──
    print("\n── count 档（后台设为仅报件数）──")
    v_cnt = project(OUTFIT, mode="count_only", channel="private")
    ok("effective_mode = count", v_cnt.effective_mode == "count", v_cnt.effective_mode)
    ok(f"discreet_count 仍为 {total}（件数照报）",
       v_cnt.discreet_count == total, f"实际 {v_cnt.discreet_count}")
    ok("discreet_items 为空（不给明细）", v_cnt.discreet_items == [])

    text_cnt = format_outfit(v_cnt)
    print("\n  report 输出（count）：")
    for line in text_cnt.splitlines():
        print(f"    {line}")
    print()
    ok("文字只报件数", f"已穿 {total} 件" in text_cnt, text_cnt.splitlines()[-1] if text_cnt else "")
    ok("文字不含任何隐私层品名",
       not any(it["name"] in text_cnt for it in OUTFIT["intimate"])
       and "白色蕾丝文胸" not in text_cnt)

    # ── off：完全不渲染 ──
    print("\n── off 档（后台关闭展示）──")
    v_off = project(OUTFIT, mode="never", channel="private")
    ok("effective_mode = off", v_off.effective_mode == "off", v_off.effective_mode)
    ok("discreet_count = 0（连件数都不给）", v_off.discreet_count == 0)
    ok("discreet_items 为空", v_off.discreet_items == [])

    text_off = format_outfit(v_off)
    print("\n  report 输出（off）：")
    for line in text_off.splitlines():
        print(f"    {line}")
    print()
    ok("文字完全不含「贴身层」字样", "贴身层" not in text_off)
    ok("文字完全不含隐私层品名",
       not any(it["name"] in text_off for it in OUTFIT["intimate"]))

    # ── auto 档按渠道分流（回归）──
    print("\n── auto 档仍按渠道分流（回归）──")
    v_g = project(OUTFIT, mode="auto", channel="group")
    v_p = project(OUTFIT, mode="auto", channel="private")
    ok("群聊 auto → count", v_g.effective_mode == "count")
    ok("私聊 auto → full", v_p.effective_mode == "full")
    ok("群聊不泄露明细", v_g.discreet_items == [] and v_g.discreet_count == total)

    print()
    print("=" * 70)
    print("B. implant 图标：奇幻 vs 科幻隔离")
    print("=" * 70)

    ok("implant 槽位默认是 ⚙️", SLOT_ICON.get("implant") == "⚙️",
       f"实际 {SLOT_ICON.get('implant')!r}")

    print("\n── 纯奇幻语汇 → 🔮 ──")
    for name in ("魔导核心", "魔法回路", "结晶义眼", "晶核引擎", "符文刻印",
                 "灵石嵌片", "法阵纹路", "魔力导管", "圣痕印记"):
        got = item_icon(name, "implant")
        ok(f"{name} → 🔮", got == "🔮", f"实际 {got}")

    print("\n── 科幻/机械语汇 → ⚙️（关键：不能被「核心」误杀）──")
    for name in ("能源核心", "聚变核心", "AI 核心", "反应核心",
                 "赛博义体", "仿生关节", "机械脊椎", "神经接驳芯片",
                 "钛合金义肢", "石墨烯骨骼"):
        got = item_icon(name, "implant")
        ok(f"{name} → ⚙️", got == "⚙️", f"实际 {got}")

    print("\n── 槽位隔离回归 ──")
    ok("别的槽位不会命中 implant 规则",
       item_icon("魔导核心", "jewelry") != "🔮",
       f"jewelry 下实际 {item_icon('魔导核心', 'jewelry')}")

    print()
    print("=" * 70)
    print("C. 新增妆造 4 字段")
    print("=" * 70)

    ok("STYLING 是 4 字段", set(STYLING) == {"hair", "hair_color", "makeup", "scent"})
    st = normalize_styling({"styling": {
        "hair": "低双马尾", "hair_color": "浅粉（假发）",
        "makeup": "清透底妆", "scent": "白桃雪松",
    }})
    ok("4 字段都能解析", st == {"hair": "低双马尾", "hair_color": "浅粉（假发）",
                                "makeup": "清透底妆", "scent": "白桃雪松"})

    v = project(OUTFIT, mode="always", channel="private", styling=st)
    text = format_outfit(v)
    print("\n  report 输出（含 4 字段妆造）：")
    for line in text.splitlines():
        print(f"    {line}")
    print()
    for key, title in (("hair", "发型"), ("hair_color", "发色"),
                       ("makeup", "妆容"), ("scent", "香型")):
        ok(f"文字含「{title}」行", title in text)

    # 只写部分字段
    v_part = project(OUTFIT, mode="always", channel="private",
                     styling={"scent": "机油与臭氧"})
    t_part = format_outfit(v_part)
    ok("只写 scent 时，其它三行不出现",
       "香型" in t_part and "发型" not in t_part and "妆容" not in t_part)

    print()
    print("=" * 70)
    print("D. 新旧数据兼容")
    print("=" * 70)

    ok("老 payload（无 styling）不报错",
       normalize({"outfit": OUTFIT, "reason": "x"})["styling"] == {})
    ok("老 styling（只有 2 字段）仍能解析",
       normalize_styling({"styling": {"hair": "马尾", "makeup": "淡妆"}})
       == {"hair": "马尾", "makeup": "淡妆"})
    ok("空 styling 整体隐藏", project(OUTFIT, mode="always", channel="private").has_styling() is False)

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())