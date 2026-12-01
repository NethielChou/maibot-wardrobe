"""排行榜三条规则的回归测试（对齐 Codex 管理页设计单）。

1. 总览默认只显示前 5 件
2. 礼物收到时记 0 次
3. 同一次正式穿搭里的同一件衣物只计一次
"""

from __future__ import annotations

import sys
import tempfile
import types
from pathlib import Path

HERE = Path(r"D:\Agent\Agent Workspace\DSH\projects\maibot\artifacts\wardrobe\mai-wardrobe")
sys.path.insert(0, str(HERE.parent))

_PKG = "mw_rank"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]
    sys.modules[_PKG] = pkg

from mw_rank import webui_data  # noqa: E402
from mw_rank.wardrobe import Item, Ledger  # noqa: E402

FAILED = 0


def chk(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


def mk(i: int, name: str, slot: str, wear: int, *, source: str = "worn",
       archived: int = 0) -> Item:
    return Item(
        id=f"{slot[:3]}_{i:03d}", name=name, slot=slot, color="白", detail="",
        first_worn="2026-11-20", last_worn="2026-11-28", wear_count=wear,
        signature=0, source=source, is_discreet=0, created_at="2026-11-20",
        collected_at="2026-11-20", archived=archived,
    )


def main() -> int:
    print("=" * 66)
    print("规则1：总览默认只显示前 5 件")
    print("=" * 66)
    many = [mk(i, f"衣服{i}", "top", wear=20 - i) for i in range(12)]
    d = webui_data.build_overview(many, max_items=500, discreet_visible=False)
    chk("默认 top 只有 5 条", len(d["top"]) == 5, str(len(d["top"])))
    chk("count 未超 5", d.get("count", 5) <= 5, str(d.get("count")))
    chk("top_total 报出总条数 12", d.get("top_total") == 12, str(d.get("top_total")))
    chk("按次数降序", [x["wear_count"] for x in d["top"]] == [20, 19, 18, 17, 16],
        str([x["wear_count"] for x in d["top"]]))

    # 显式要更多时应返回更多
    d10 = webui_data.build_overview(many, top_limit=10, max_items=500)
    chk("显式 limit=10 返回 10 条", len(d10["top"]) == 10, str(len(d10["top"])))

    print()
    print("=" * 66)
    print("规则2：零穿着不进榜（礼物收到记 0 次）")
    print("=" * 66)
    mix = [
        mk(1, "穿过的衬衫", "top", wear=5),
        mk(2, "刚收到的开衫", "outer", wear=0, source="given"),
        mk(3, "穿过的鞋子", "shoes", wear=3),
    ]
    d = webui_data.build_overview(mix, max_items=500)
    names = [x["name"] for x in d["top"]]
    chk("榜里没有零穿着的礼物", "刚收到的开衫" not in names, str(names))
    chk("榜里只有真正穿过的", set(names) == {"穿过的衬衫", "穿过的鞋子"}, str(names))
    chk("top_total 也只算穿过的", d["top_total"] == 2, str(d.get("top_total")))

    print()
    print("=" * 66)
    print("规则2b：Ledger 层礼物初始次数为 0")
    print("=" * 66)
    with tempfile.TemporaryDirectory() as tmp:
        led = Ledger(Path(tmp) / "t.db")
        led.upsert_item(item_id="g_1", name="朋友送的开衫", slot="outer",
                        color="粉", source="given")
        chk("given 默认 0 次", led.get_item("g_1").wear_count == 0,
            str(led.get_item("g_1").wear_count))

        led.upsert_item(item_id="w_1", name="自己买的衬衫", slot="top",
                        color="白", source="worn")
        chk("worn 默认 1 次", led.get_item("w_1").wear_count == 1,
            str(led.get_item("w_1").wear_count))

        # 再次 upsert 礼物（等于穿上了）应 +1
        led.upsert_item(item_id="g_1", name="朋友送的开衫", slot="outer",
                        color="粉", source="given")
        chk("穿上礼物后变 1 次", led.get_item("g_1").wear_count == 1,
            str(led.get_item("g_1").wear_count))
        led.close()

    print()
    print("=" * 66)
    print("规则3：同一次穿搭里同一 ID 只计一次")
    print("=" * 66)
    # 模拟 _record_items 的去重逻辑
    outfit = {
        "jewelry": [
            {"name": "银铃铛项链", "color": "银"},
            {"name": "银铃铛项链", "color": "银"},   # 同一件列了两遍
        ],
        "accessory": [
            {"name": "银铃铛项链", "color": "银"},   # 不同槽位同名
        ],
        "top": {"name": "白衬衫", "color": "白"},
    }
    from mw_rank.plugin import _item_id  # noqa: E402
    recorded: set[str] = set()
    order = []
    for slot, value in outfit.items():
        entries = value if isinstance(value, list) else [value]
        for e in entries:
            iid = _item_id(slot, e["name"])
            if iid in recorded:
                continue
            recorded.add(iid)
            order.append((slot, e["name"], iid))

    chk("jewelry 重复项被去重", len([o for o in order if o[0] == "jewelry"]) == 1,
        str([o for o in order if o[0] == "jewelry"]))
    chk("跨槽位同名仍分开计（不同 ID）",
        len([o for o in order if o[1] == "银铃铛项链"]) == 2,
        str([o for o in order if o[1] == "银铃铛项链"]))
    chk("总记录 3 条", len(order) == 3, str(order))

    print()
    print("=" * 66)
    print("边界：归档不进榜")
    print("=" * 66)
    arch = [
        mk(1, "在柜衬衫", "top", wear=9),
        mk(2, "已归档裙子", "bottom", wear=15, archived=1),
    ]
    d = webui_data.build_overview(arch, max_items=500)
    names = [x["name"] for x in d["top"]]
    chk("归档品不进榜", "已归档裙子" not in names, str(names))

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())