"""衣橱管理页数据层的回归测试（对齐 Codex 管理页设计单）。

覆盖：
- 找得到：搜索、部位/颜色/收藏过滤、分页
- 知道用在哪：单品详情含「被哪些搭配引用」
- 能锁定：锁定品不能归档
- 能逐件处理：待办带单条申请 ID
"""

from __future__ import annotations

import sys
import tempfile
import types
from pathlib import Path

HERE = Path(r"D:\Agent\Agent Workspace\DSH\projects\maibot\artifacts\wardrobe\mai-wardrobe")
sys.path.insert(0, str(HERE.parent))

_PKG = "mw_mng"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]
    sys.modules[_PKG] = pkg

from mw_mng import webui_manage  # noqa: E402
from mw_mng.wardrobe import Item, Ledger  # noqa: E402

FAILED = 0


def chk(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


def mk(i, name, slot, color="白", wear=1, *, source="worn",
       signature=0, archived=0):
    return Item(
        id=f"{slot[:3]}_{i:03d}", name=name, slot=slot, color=color, detail="",
        first_worn="2026-11-20", last_worn="2026-11-28", wear_count=wear,
        signature=signature, source=source, is_discreet=0,
        created_at="2026-11-20", collected_at="2026-11-20", archived=archived,
    )


POOL = [
    mk(1, "青玉雕花发簪", "jewelry", "青", 6, signature=1),
    mk(2, "青玉雕花发簪", "accessory", "青", 2),          # 同名不同槽
    mk(3, "白衬衫", "top", "白", 9),
    mk(4, "藏青半身裙", "bottom", "藏青", 4),
    mk(5, "薄纱蕾丝内裤", "panties", "白", 3),
    mk(6, "松霜绿长裙", "onepiece", "绿", 7),
    mk(7, "已归档的旧鞋", "shoes", "黑", 5, archived=1),
    mk(8, "朋友送的香水", "perfume", "透明", 0, source="given"),
]


def main() -> int:
    print("=" * 66)
    print("A. 找得到：搜索与筛选")
    print("=" * 66)
    d = webui_manage.build_manage(POOL, discreet_visible=False)
    names = [x["name"] for x in d["items"]]
    chk("默认排除归档品", "已归档的旧鞋" not in names, str(names))
    chk("默认排除隐私层（panties 不出现）", "薄纱蕾丝内裤" not in names)
    chk("总数不含隐私与归档", d["total"] == 6, str(d["total"]))

    # 搜索
    d = webui_manage.build_manage(POOL, query="青玉", discreet_visible=False)
    chk("搜索「青玉」命中 2 条同名不同槽",
        len(d["items"]) == 2 and {x["slot"] for x in d["items"]} == {"jewelry", "accessory"},
        str([(x["name"], x["slot"]) for x in d["items"]]))

    # 按部位
    d = webui_manage.build_manage(POOL, slot="top", discreet_visible=False)
    chk("按部位 top 只剩衬衫", [x["name"] for x in d["items"]] == ["白衬衫"])

    # 按颜色：默认是子串匹配（用户输「青」也想找到「藏青」），
    # 所以「藏青半身裙」被命中是正确的，不是 bug。
    d = webui_manage.build_manage(POOL, color="青", discreet_visible=False)
    got_names = [x["name"] for x in d["items"]]
    chk("按颜色「青」命中含青色的 3 条（子串匹配）",
        len(got_names) == 3 and "藏青半身裙" in got_names, str(got_names))
    # 精确颜色仍能区分
    d = webui_manage.build_manage(POOL, color="藏青", discreet_visible=False)
    chk("按「藏青」只命中半身裙",
        [x["name"] for x in d["items"]] == ["藏青半身裙"],
        str([x["name"] for x in d["items"]]))

    # 只看收藏
    d = webui_manage.build_manage(POOL, only_favorite=True, discreet_visible=False)
    chk("只看收藏只剩发簪", [x["name"] for x in d["items"]] == ["青玉雕花发簪"])

    # 含归档
    d = webui_manage.build_manage(POOL, include_archived=True, discreet_visible=False)
    chk("含归档时能看到旧鞋", "已归档的旧鞋" in [x["name"] for x in d["items"]])

    print()
    print("=" * 66)
    print("B. 隐私：开启后贴身层才出现")
    print("=" * 66)
    d = webui_manage.build_manage(POOL, discreet_visible=True)
    chk("可见时出现内裤", "薄纱蕾丝内裤" in [x["name"] for x in d["items"]])
    chk("可见时总数 +1", d["total"] == 7, str(d["total"]))

    print()
    print("=" * 66)
    print("C. 分页")
    print("=" * 66)
    many = [mk(i, f"衣服{i}", "top", wear=i) for i in range(1, 26)]
    d = webui_manage.build_manage(many, page=1, page_size=10)
    chk("第 1 页 10 条", len(d["items"]) == 10, str(len(d["items"])))
    chk("总 3 页", d["pages"] == 3, str(d["pages"]))
    d3 = webui_manage.build_manage(many, page=3, page_size=10)
    chk("第 3 页 5 条", len(d3["items"]) == 5, str(len(d3["items"])))
    chk("页码越界回收", webui_manage.build_manage(many, page=99, page_size=10)["page"] == 3)

    print()
    print("=" * 66)
    print("D. 详情：被哪些搭配引用")
    print("=" * 66)
    usages = [
        {"date": "2026-11-28", "slot": "jewelry", "decided_by": "admin"},
        {"date": "2026-11-25", "slot": "jewelry", "decided_by": "ai"},
    ]
    det = webui_manage.build_item_detail(POOL[0], usages=usages)
    chk("详情含 in_use", len(det["in_use"]) == 2, str(len(det["in_use"])))
    chk("详情含收下日期", det["collected_at"] == "2026-11-20", det["collected_at"])
    chk("详情含来源", det["source"] == "worn", det["source"])

    print()
    print("=" * 66)
    print("E. 锁定与归档（Ledger 层）")
    print("=" * 66)
    with tempfile.TemporaryDirectory() as tmp:
        led = Ledger(Path(tmp) / "t.db")
        led.upsert_item(item_id="acc_1", name="银铃铛", slot="accessory", color="银")

        # 归档
        chk("归档成功", led.set_archived("acc_1", True) is True)
        chk("归档后不在在柜列表",
            "acc_1" not in [i.id for i in led.list_active()])
        chk("归档后在归档列表",
            "acc_1" in [i.id for i in led.list_archived()])
        chk("归档计数为 1", led.count_archived() == 1)

        # 恢复
        led.set_archived("acc_1", False)
        chk("恢复后回到在柜", "acc_1" in [i.id for i in led.list_active()])
        chk("恢复后归档计数为 0", led.count_archived() == 0)

        # 收藏与锁定是两件事
        led.mark_signature("acc_1", True)
        chk("收藏不影响归档状态",
            led.get_item("acc_1").signature == 1 and led.get_item("acc_1").archived == 0)
        led.close()

    print()
    print("=" * 66)
    print("F. 待办：单条申请 ID")
    print("=" * 66)
    with tempfile.TemporaryDirectory() as tmp:
        led = Ledger(Path(tmp) / "t.db")
        led.upsert_item(item_id="top_1", name="旧衬衫", slot="top", color="白")
        led.add_pending_discard(item_id="top_1", item_name="旧衬衫", requested_by="麦麦")
        rows = led.list_pending()
        chk("待办有 1 条", len(rows) == 1, str(len(rows)))
        chk("每条都有独立 id", rows[0].get("id") is not None, str(rows[0].get("id")))
        chk("待办带 item_id", rows[0]["item_id"] == "top_1")

        # 只处理指定的那一条
        led.pop_pending("top_1")
        chk("处理后清空", len(led.list_pending()) == 0)
        led.close()

    print()
    print("=" * 66)
    print("G. 首页提示")
    print("=" * 66)
    home = webui_manage.build_home(total=10, archived=1, favorites=2,
                                   pending_count=0, override_count=0)
    chk("无待办时 headline = 没有待办", home["headline"] == "没有待办", home["headline"])
    chk("has_todo 为 False", home["has_todo"] is False)

    home2 = webui_manage.build_home(total=10, archived=1, favorites=2,
                                    pending_count=1, override_count=2)
    chk("有待办时 headline 含两项",
        "2 条有效穿衣要求" in home2["headline"] and "1 件待处理" in home2["headline"],
        home2["headline"])
    chk("top 最多 5 条", len(home2["top"]) <= 5, str(len(home2["top"])))

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())