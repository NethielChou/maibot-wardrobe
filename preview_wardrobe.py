"""预览衣柜清单的两种显示格式（不连插件）。

用真实数据库里已有的 8 件演示：
  1. 默认概览（分类计数）
  2. 指定类目展开（上衣）
另外造一份 200+ 件的假数据，验证大规模下也不会刷屏。
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

_PKG = "mw_preview"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_preview import report  # noqa: E402
from mw_preview.wardrobe import Item  # noqa: E402


def mk(item_id: str, name: str, slot: str, color: str = "白",
       count: int = 1, last: str = "2026-11-27", sig: int = 0) -> Item:
    return Item(id=item_id, name=name, slot=slot, color=color,
                first_worn=last, last_worn=last, wear_count=count,
                signature=sig, source="worn", is_discreet=0, created_at=last)


REAL = [
    mk("a1", "蕾丝边纯棉内裤", "panties", "浅灰", 3),
    mk("a2", "宽松条纹T恤", "top", "蓝白", 3),
    mk("a3", "黑色工装短裤", "bottom", "黑", 3),
    mk("a4", "牛仔夹克", "outer", "浅蓝", 3),
    mk("a5", "中筒运动袜", "socks", "白", 3),
    mk("a6", "高帮帆布鞋", "shoes", "黑", 3),
    mk("a7", "黑色皮质腕带", "accessory", "黑", 3),
    mk("a8", "帆布双肩包", "prop", "军绿", 3),
]

BIG = []
slots = ["top", "bottom", "onepiece", "set", "outer", "socks", "shoes",
         "accessory", "prop", "bra", "panties", "base"]
# 每个槽位自己的名字池（不能混用，否则同一名字会出现在多个槽位）
NAMES = {
    "top": ["宽松条纹T恤", "白色衬衫", "奶黄针织衫", "黑色高领", "浅蓝条纹短袖"],
    "bottom": ["米色工装裤", "藏青格裙", "黑色工装短裤", "白色棉质短裙"],
    "onepiece": ["浅蓝连衣裙", "米白针织裙", "碎花长裙"],
    "set": ["水手服JK套装", "运动服套装", "女仆套装"],
    "outer": ["驼色风衣", "牛仔夹克", "奶黄开衫", "羽绒服"],
    "socks": ["白色长袜", "黑色短袜", "中筒运动袜"],
    "shoes": ["黑色皮鞋", "白色帆布鞋", "高帮帆布鞋"],
    "accessory": ["铃铛项圈", "红发带", "珍珠耳钉", "细框眼镜", "皮质腕带"],
    "prop": ["帆布托特包", "透明长柄伞", "橘猫玩偶", "有线耳机", "双肩包"],
    "bra": ["白色无钢圈文胸", "浅灰运动文胸"],
    "panties": ["白色纯棉内裤", "浅粉棉质内裤"],
    "base": ["白色蕾丝吊带背心", "黑色打底背心"],
}
idx = 0
for slot in slots:
    pool = NAMES[slot]
    per_slot = 28 if slot == "top" else 18   # 上衣造 28 件，验证分页（阈值 20）
    for n in range(per_slot):
        base = pool[n % len(pool)]
        suffix = "" if n < len(pool) else f" {n // len(pool) + 1}号"
        BIG.append(
            mk(f"b{idx}", f"{base}{suffix}", slot, "白",
               count=(n % 4) + 1, last=f"2026-11-{(n % 28) + 1:02d}")
        )
        idx += 1


def main() -> int:
    print("=== ① 真实衣柜（8 件）默认概览 ===")
    print(report.format_wardrobe(REAL, total_limit=500))
    print()

    print("=== ② 展开「上衣」 ===")
    print(report.format_wardrobe(REAL, slot="top"))
    print()

    print("=== ③ 大批量衣柜（216 件）默认概览（验证不刷屏）===")
    out = report.format_wardrobe(BIG, total_limit=500)
    print(out)
    print(f"  [行数={out.count(chr(10)) + 1}，字符数={len(out)}]")
    assert len(out) < 800, "概览太长了，会刷屏！"
    print()

    print("=== ④ 大批量下展开「上衣」（验证分页）===")
    page1 = report.format_wardrobe(BIG, slot="top", page=1)
    print(page1)
    print(f"  [字符数={len(page1)}]")
    assert "第 1/" in page1, "没有分页提示"
    print()

    print("=== ⑤ 类目名解析 ===")
    for raw in ["上衣", "下装", "裙", "衬衫", "鞋", "配饰", "道具", "头部", "乱七八糟"]:
        print(f"  {raw!r:8} → {report.slot_by_name(raw)!r}")

    print()
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())