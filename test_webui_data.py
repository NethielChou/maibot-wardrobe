"""WebUI 数据层测试（不启动宿主）。

验证 webui_data 的三个构建函数：
- build_overview / build_outfit / build_history
重点：隐私层按配置隐藏、参数夹取、空数据容错、JSON 可序列化。
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

HERE = Path(r"D:\Agent\Agent Workspace\DSH\projects\maibot\artifacts\wardrobe\mai-wardrobe")
sys.path.insert(0, str(HERE.parent))

_PKG = "mw_webui"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_webui import webui_data  # noqa: E402
from mw_webui.wardrobe import Item, Outfit  # noqa: E402

FAILED = 0


def chk(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


def mk(item_id: str, name: str, slot: str, color: str = "白",
       count: int = 1, sig: int = 0, discreet: int = 0) -> Item:
    return Item(id=item_id, name=name, slot=slot, color=color, detail="",
                first_worn="2026-11-20", last_worn="2026-11-28", wear_count=count,
                signature=sig, source="worn", is_discreet=discreet,
                created_at="2026-11-20")


ITEMS = [
    mk("t1", "白色水手服衬衫", "top", "白", 7),
    mk("t2", "宽松条纹T恤", "top", "蓝白", 3),
    mk("b1", "藏青格纹半身裙", "bottom", "藏青", 5),
    mk("b2", "黑色工装短裤", "bottom", "黑", 2),
    mk("s1", "高帮帆布鞋", "shoes", "黑", 9, sig=1),
    mk("o1", "奶黄色针织开衫", "outer", "奶黄", 1),
    mk("j1", "珍珠耳钉", "jewelry", "奶白", 4),
    mk("p1", "珍珠蕾丝内裤", "panties", "白", 6, discreet=1),
    mk("i1", "黑色蕾丝吊带袜夹", "intimate", "黑", 2, discreet=1),
]

TODAY_PAYLOAD = {
    "outfit": {
        "top": {"name": "白色水手服衬衫", "color": "白"},
        "bottom": {"name": "藏青格纹半身裙", "color": "藏青"},
        "shoes": {"name": "高帮帆布鞋", "color": "黑"},
        "panties": {"name": "珍珠蕾丝内裤", "color": "白"},
        "jewelry": [{"name": "珍珠耳钉", "color": "奶白"}],
    },
    "styling": {"hair": "低双马尾", "scent": "白桃雪松"},
    "reason": "今天想去图书馆",
}

OUTFIT_ROWS = [
    Outfit(date="2026-11-28", payload=TODAY_PAYLOAD, weather="杭州 · 冬 晴 8°C",
           decided_by="admin", created_at="2026-11-28T08:00:00"),
    Outfit(date="2026-11-27",
           payload={"outfit": {"top": {"name": "宽松条纹T恤", "color": "蓝白"},
                               "bottom": {"name": "黑色工装短裤", "color": "黑"}},
                    "styling": {}, "reason": "随便穿穿"},
           weather="杭州 · 冬 阴 6°C", decided_by="self",
           created_at="2026-11-27T08:00:00"),
]


def main() -> int:
    print("=== 1. 衣柜总览：含隐私层 ===")
    d = webui_data.build_overview(ITEMS, top_limit=20, max_items=500,
                                  today_payload=TODAY_PAYLOAD,
                                  today_weather="杭州 · 冬 晴 8°C",
                                  discreet_visible=True)
    chk("total == 9", d["total"] == 9, str(d["total"]))
    chk("分类里含 panties", any(c["slot"] == "panties" for c in d["categories"]))
    chk("分类里含 intimate", any(c["slot"] == "intimate" for c in d["categories"]))
    chk("discreet.visible == True", d["discreet"]["visible"] is True)
    chk("排行里含隐私件", any("内裤" in x["name"] for x in d["top"]))
    chk("今日穿搭含隐私层行",
        any(r["slot"] == "panties" for r in d["today"]["rows"]))
    chk("今日 styling 带出", d["today"]["styling"].get("hair") == "低双马尾")
    chk("usage_ratio 合理", 0 < d["usage_ratio"] < 1, str(d["usage_ratio"]))

    print("\n=== 2. 衣柜总览：隐藏隐私层 ===")
    d2 = webui_data.build_overview(ITEMS, top_limit=20, max_items=500,
                                   today_payload=TODAY_PAYLOAD,
                                   today_weather="", discreet_visible=False)
    chk("分类里无 panties", not any(c["slot"] == "panties" for c in d2["categories"]))
    chk("分类里无 intimate", not any(c["slot"] == "intimate" for c in d2["categories"]))
    chk("discreet.visible == False", d2["discreet"]["visible"] is False)
    chk("discreet.count == 2", d2["discreet"]["count"] == 2, str(d2["discreet"]["count"]))
    chk("排行里无隐私件", not any("内裤" in x["name"] for x in d2["top"]))
    chk("今日穿搭无隐私层行",
        not any(r["slot"] == "panties" for r in d2["today"]["rows"]))
    leaked = json.dumps(d2, ensure_ascii=False)
    chk("整包 JSON 不含隐私品名", "蕾丝内裤" not in leaked and "吊带袜夹" not in leaked)

    print("\n=== 3. 排行排序与截断 ===")
    d3 = webui_data.build_overview(ITEMS, top_limit=3, max_items=500, discreet_visible=False)
    chk("取 3 条", len(d3["top"]) == 3, str(len(d3["top"])))
    chk("按穿着次数降序", [x["wear_count"] for x in d3["top"]] == [9, 7, 5],
        str([x["wear_count"] for x in d3["top"]]))
    chk("ordinal 从 1 开始", [x["ordinal"] for x in d3["top"]] == [1, 2, 3])

    print("\n=== 4. 空衣柜容错 ===")
    d4 = webui_data.build_overview([], max_items=500)
    chk("total == 0", d4["total"] == 0)
    chk("categories 为空", d4["categories"] == [])
    chk("top 为空", d4["top"] == [])
    chk("today.available == False", d4["today"]["available"] is False)

    print("\n=== 5. 单日穿搭 ===")
    o1 = webui_data.build_outfit("2026-11-28", TODAY_PAYLOAD,
                                 weather="冬 晴", decided_by="admin", discreet_visible=False)
    chk("available", o1["available"] is True)
    chk("day 正确", o1["day"] == "2026-11-28")
    chk("rows 无隐私层", not any(r["slot"] == "panties" for r in o1["rows"]))
    chk("styling 带出", o1["styling"].get("hair") == "低双马尾")
    chk("reason 带出", o1["reason"] == "今天想去图书馆")

    o2 = webui_data.build_outfit("2026-11-01", None)
    chk("无记录时 available == False", o2["available"] is False)

    print("\n=== 6. 历史记录 ===")
    h = webui_data.build_history(OUTFIT_ROWS, days=14, discreet_visible=False)
    chk("count == 2", h["count"] == 2, str(h["count"]))
    chk("第一天的隐私件被隐藏计数 > 0", h["entries"][0]["discreet_hidden"] >= 1,
        str(h["entries"][0]["discreet_hidden"]))
    chk("names 不含隐私品名",
        all("蕾丝内裤" not in n for e in h["entries"] for n in e["names"]))
    chk("decided_by 带出", h["entries"][0]["decided_by"] == "admin")
    h2 = webui_data.build_history(OUTFIT_ROWS, days=14, discreet_visible=True)
    chk("可见时 names 含隐私件",
        any("蕾丝内裤" in n for e in h2["entries"] for n in e["names"]))

    print("\n=== 7. 参数工具函数 ===")
    chk("normalize_day 空 → 今天",
        webui_data.normalize_day("") == __import__("datetime").date.today().isoformat())
    chk("normalize_day 非法 → 今天",
        webui_data.normalize_day("abc") == __import__("datetime").date.today().isoformat())
    chk("normalize_day 合法保留", webui_data.normalize_day("2026-11-20") == "2026-11-20")
    chk("clamp 低值", webui_data.clamp_int(1, default=20, low=5, high=60) == 5)
    chk("clamp 高值", webui_data.clamp_int(999, default=20, low=5, high=60) == 60)
    chk("clamp 非法 → 默认", webui_data.clamp_int("x", default=20, low=5, high=60) == 20)

    print("\n=== 8. JSON 可序列化（宿主会校验）===")
    for name, obj in (("overview", d), ("overview_hidden", d2),
                      ("outfit", o1), ("history", h)):
        try:
            s = json.dumps(obj, ensure_ascii=False)
            chk(f"{name} 可序列化", True, f"{len(s)} 字符")
        except Exception as e:  # noqa: BLE001
            chk(f"{name} 可序列化", False, str(e))

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())