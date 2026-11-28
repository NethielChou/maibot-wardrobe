"""emoji 分类单元测试（v3 最终版）。

覆盖审议中容易翻车的边界用例：
  高跟鞋 / 高跟凉鞋 / 平底皮鞋 / 针织背心 / 面包 / 帆布袋
  娃娃领衬衫 / t-shirt / sports bra / 日常文胸 / 多配饰非连续重复
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

_PKG = "mw_icons_v3"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_icons_v3.icons import (  # noqa: E402
    SLOT_ICON,
    item_icon,
    join_icons,
    normalize,
)

FAILED = 0
PASSED = 0


def check(name: str, slot: str, expected: str, note: str = "") -> None:
    global FAILED, PASSED
    got = item_icon(name, slot)
    ok = got == expected
    if ok:
        PASSED += 1
    else:
        FAILED += 1
    tail = f"  ← {note}" if note else ""
    print(f"{'✓' if ok else '✗'} {name:24} [{slot:9}] → {got}   期望 {expected}{tail}")


def group(title: str) -> None:
    print(f"\n{'─' * 68}\n{title}\n{'─' * 68}")


def main() -> int:
    # ══════════ 审议点名的 10 个易翻车用例 ══════════
    group("【审议点名的易翻车用例】")

    check("黑色细高跟鞋", "shoes", "👠", "删掉单字「鞋」后才能命中")
    check("高跟凉鞋", "shoes", "🩴", "形制词「凉鞋」优先于修饰词「高跟」")
    check("平底皮鞋", "shoes", "👞", "形制词「皮鞋」优先于修饰词「平底」")
    check("针织背心", "top", "🎽", "形制词「背心」优先于修饰词「针织」")
    check("红豆面包", "prop", "🍪", "「包」放最后，面包不被截胡")
    check("米色帆布袋", "prop", "👜", "帆布袋归手提包，不跨槽位漏到 👟")
    check("娃娃领衬衫", "top", "👔", "不跨槽位，不会被配饰 🎀 截胡")
    check("t-shirt", "top", "👕", "预处理去连字符 + 转小写")
    check("sports bra", "bra", "🎽", "预处理去空格后关键词可命中")
    check("白色蕾丝文胸", "bra", "👙", "日常文胸走槽位默认")

    # ══════════ 预处理 ══════════
    group("【输入预处理】")
    for raw, expect in [
        ("T恤", "t恤"), ("t-shirt", "tshirt"), ("t shirt", "tshirt"),
        ("T Shirt", "tshirt"), ("ＳＨＩＲＴ", "shirt"), ("JK", "jk"),
        ("Polo", "polo"), ("运 动 鞋", "运动鞋"), ("sports-bra", "sportsbra"),
    ]:
        got = normalize(raw)
        ok = got == expect
        if ok:
            globals()["PASSED"] += 1
        else:
            globals()["FAILED"] += 1
        print(f"{'✓' if ok else '✗'} normalize({raw!r:12}) → {got!r}   期望 {expect!r}")

    # ══════════ 鞋：优先级链 ══════════
    group("【鞋子优先级链】")
    check("黑色细高跟鞋", "shoes", "👠")
    check("高跟凉鞋", "shoes", "🩴", "凉鞋 > 高跟")
    check("高跟靴", "shoes", "🥾", "靴 > 高跟")
    check("平底皮鞋", "shoes", "👞", "皮鞋 > 平底")
    check("平底单鞋", "shoes", "🥿")
    check("高帮帆布鞋", "shoes", "👟")
    check("白色运动鞋", "shoes", "👟")
    check("棕色的鞋", "shoes", "👟", "无其他形制词，走默认")

    # ══════════ 上衣：形制词优先 ══════════
    group("【上衣形制优先级】")
    check("针织背心", "top", "🎽", "背心 > 针织")
    check("吊带背心", "top", "🎽")
    check("奶黄色针织衫", "top", "🧶")
    check("白色雪纺衬衫", "top", "👔")
    check("灰色连帽卫衣", "top", "🧥")
    check("某件普通上衣", "top", "👚", "兜底")

    # ══════════ 下装 ══════════
    group("【下装】")
    check("藏青格纹半身裙", "bottom", "👗")
    check("白色棉质短裙", "bottom", "👗")
    check("黑色工装短裤", "bottom", "🩳")
    check("米色工装裤", "bottom", "👖")
    # 连衣裙只属于 onepiece；放错槽位到 bottom 时仍按「裙」容错成 👗（可接受）
    check("浅蓝色连衣裙", "onepiece", "👗")
    check("浅蓝色连衣裙", "bottom", "👗", "放错槽位时按「裙」容错，不崩")

    # ══════════ 一件式 ══════════
    group("【一件式】")
    check("浅蓝色连衣裙", "onepiece", "👗")
    check("白色婚纱", "onepiece", "👗", "婚纱归长衣")
    check("樱花色和服", "onepiece", "👗", "和服归长衣")
    check("深蓝色死库水", "onepiece", "🩱", "泳衣独立")
    check("粉色比基尼", "onepiece", "👙", "比基尼独立")
    check("米白色睡裙", "onepiece", "👗", "睡衣归长衣（无场景 emoji）")

    # ══════════ 文胸 / 套装：只留运动款规则 ══════════
    group("【文胸与套装：只留特殊款规则】")
    check("运动文胸", "bra", "🎽")
    check("sports bra", "bra", "🎽")
    check("浅灰运动内衣", "bra", "🎽")
    check("白色无钢圈文胸", "bra", "👙", "日常文胸走默认")
    check("运动服套装", "set", "🎽")
    check("水手服JK套装", "set", "👔", "其余走默认")
    check("西装套装", "set", "👔")

    # ══════════ 外套 / 假发 / 眼镜 / 首饰 / 配饰 / 随身 ══════════
    group("【外套 / 假发 / 眼镜 / 首饰 / 配饰 / 随身】")
    check("奶黄色针织开衫", "outer", "🧶")
    check("黑色西装马甲", "outer", "🦺")
    check("白色实验白大褂", "outer", "🧥", "白大褂归外套")
    check("驼色长风衣", "outer", "🧥")

    # ── 眼镜：已从 accessory 独立，槽位默认 👓 ──
    check("黑色墨镜", "eyewear", "🕶️", "带变体选择符")
    check("细框圆眼镜", "eyewear", "👓")
    check("金丝圆框平光镜", "eyewear", "👓")
    check("未知眼镜", "eyewear", "👓", "走槽位默认")

    # ── 首饰：已从 accessory 独立，槽位默认 💍 ──
    check("珍珠耳钉", "jewelry", "💎")
    check("银色铃铛项链", "jewelry", "📿")
    check("黑色皮项圈", "jewelry", "⛓️", "项圈与项链区分")
    check("素圈戒指", "jewelry", "💍")
    check("银色手表", "jewelry", "⌚")
    check("未知首饰", "jewelry", "💍", "走槽位默认")

    # ── 假发：新槽位，默认 💇 ──
    check("浅粉色双马尾长假发", "wig", "💇")
    check("黑色波波头假发", "wig", "💇")
    check("未知假发", "wig", "💇", "走槽位默认")

    # ── 配饰：已收窄，默认 🎀，只留服装与功能类 ──
    check("米色草帽", "accessory", "🧢", "帽子合并一类")
    check("黑色礼帽", "accessory", "🧢")
    check("红色鲨鱼夹", "accessory", "🎀")
    check("黑色皮质腰带", "accessory", "🧵", "腰带现在有专属规则")
    check("米色羊绒围巾", "accessory", "🧣")
    check("白色蕾丝手套", "accessory", "🧤")
    check("酒红领结", "accessory", "👔")
    check("未知配件", "accessory", "🎀", "走槽位默认")

    # ══════════ v0.3.0 新增 4 槽位 ══════════
    group("【新增：intimate / implant / cosmetics / perfume】")

    # intimate：只有槽位默认，不做细分
    check("黑色蕾丝吊带袜夹", "intimate", "🔒", "intimate 不做细分")
    check("丝质腰封", "intimate", "🔒")
    check("未知私密物", "intimate", "🔒", "走槽位默认")

    # implant：奇幻 → 🔮，其余 → ⚙️（关键：「核心」不能误杀）
    check("魔导核心", "implant", "🔮")
    check("魔力导管", "implant", "🔮")
    check("能源核心", "implant", "⚙️", "科幻核心走默认，不能被「核心」误杀")
    check("赛博义体", "implant", "⚙️")
    check("未知嵌入结构", "implant", "⚙️", "走槽位默认")

    # cosmetics / perfume：不做过度细分
    check("豆沙色水光唇釉", "cosmetics", "💄", "cosmetics 不做过度细分")
    check("杏色单色眼影", "cosmetics", "💄")
    check("白桃雪松淡香水", "perfume", "🧴")

    check("帆布双肩包", "prop", "🎒")
    check("米色托特包", "prop", "👜")
    check("小羊皮手拿包", "prop", "👛")
    check("银色行李箱", "prop", "🧳")
    check("透明长柄伞", "prop", "☂️", "带变体选择符")
    check("翻到一半的小说", "prop", "📖")
    check("黑色钢笔", "prop", "✒️", "带变体选择符")

    # ══════════ 多配饰去重 ══════════
    group("【多单品保序全局去重】")
    cases = [
        (["💎", "💎"], "💎", "连续重复合并"),
        (["💎", "📿", "💎"], "💎📿", "非连续重复也要去重"),
        (["📿", "💎", "🎀"], "📿💎🎀", "全不重复保持原序"),
        (["💎", "📿", "💎", "🎀", "📿"], "💎📿🎀", "多处重复 + 保序"),
        (["🧢", "🧢", "🧢"], "🧢", "全同"),
        ([], "", "空列表"),
    ]
    for icons, expect, note in cases:
        got = join_icons(icons)
        ok = got == expect
        if ok:
            globals()["PASSED"] += 1
        else:
            globals()["FAILED"] += 1
        print(f"{'✓' if ok else '✗'} join{icons} → {got!r:14} 期望 {expect!r:14} {note}")

    # 超过 3 个去重图标截断
    got = join_icons(["💎", "📿", "🎀", "⌚", "🧣"])
    ok = got == "💎📿🎀"
    if ok:
        globals()["PASSED"] += 1
    else:
        globals()["FAILED"] += 1
    print(f"{'✓' if ok else '✗'} join 5 种 → {got!r} 期望 '💎📿🎀'（截断到 3）")

    # ══════════ 兜底 ══════════
    group("【兜底与容错】")
    check("某种奇怪的东西", "top", "👚")
    check("", "shoes", "👟")
    check("未知配件", "accessory", "🎀")
    check("x", "不存在的槽位", "👕", "未知槽位用通用图标")

    # ══════════ 汇总 ══════════
    passed = globals()["PASSED"]
    failed = globals()["FAILED"]
    print(f"\n{'═' * 68}")
    print(f"通过 {passed} 项，失败 {failed} 项")
    if failed:
        print("❌ 有测试未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())