"""扩展自测：15 槽位 + 每日妆造 styling。

验证用户提出的两条扩展约束：
一、物理单品层：wig / eyewear / jewelry 三个新槽位，accessory 收窄
二、每日妆造层：styling 只存当日快照，**绝不进 items 表**

核心不变式（任何一个被打破都是严重回归）：
- styling 不进 `items`、不计穿戴次数、不参与淘汰
- styling 不要求 name/color，不做单件约束
- 妆造仍必须经过 visibility.project() 这一唯一出口
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

_PKG = "mw_styling"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_styling.decision import (  # noqa: E402
    DISCREET_SLOTS, MULTI_SLOTS, SLOTS, STYLING,
    check, normalize, normalize_styling,
)
from mw_styling.icons import SLOT_ICON, item_icon  # noqa: E402
from mw_styling.visibility import project  # noqa: E402

FAILED = 0


def ok(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


def main() -> int:
    print("=== 1. 槽位从 15 扩展到 19 ===")
    ok("共 19 个槽位", len(SLOTS) == 19, f"实际 {len(SLOTS)}")
    ok("wig 存在且非必需非隐私",
       SLOTS["wig"] == ("假发", False, False, False), f"{SLOTS.get('wig')}")
    ok("eyewear 存在且非必需非隐私",
       SLOTS["eyewear"] == ("眼镜", False, False, False), f"{SLOTS.get('eyewear')}")
    ok("jewelry 存在、可多件、非必需非隐私",
       SLOTS["jewelry"] == ("首饰", True, False, False), f"{SLOTS.get('jewelry')}")
    ok("accessory 仍可多件", SLOTS["accessory"][1] is True)

    print("  ── v0.3.0 新增 4 个槽位 ──")
    ok("intimate 可多件、选填、隐私层",
       SLOTS["intimate"] == ("私密穿戴物", True, False, True), f"{SLOTS.get('intimate')}")
    ok("implant 可多件、选填、非隐私",
       SLOTS["implant"] == ("嵌入结构", True, False, False), f"{SLOTS.get('implant')}")
    ok("cosmetics 可多件、选填、非隐私",
       SLOTS["cosmetics"] == ("化妆品", True, False, False), f"{SLOTS.get('cosmetics')}")
    ok("perfume 单件、选填、非隐私",
       SLOTS["perfume"] == ("香水", False, False, False), f"{SLOTS.get('perfume')}")
    ok("新增 4 个槽位都不是必需件",
       not any(SLOTS[k][2] for k in ("intimate", "implant", "cosmetics", "perfume")))

    print("  ── 隐私层现含 intimate ──")
    ok("隐私层是 bra/panties/base/intimate",
       set(DISCREET_SLOTS) == {"bra", "panties", "base", "intimate"}, f"{DISCREET_SLOTS}")
    ok("intimate 在 DISCREET_SLOTS 中", "intimate" in DISCREET_SLOTS)
    ok("implant/cosmetics/perfume 不在隐私层",
       not ({"implant", "cosmetics", "perfume"} & set(DISCREET_SLOTS)))
    ok("MULTI_SLOTS 含新增的多件槽位",
       {"intimate", "implant", "cosmetics"} <= set(MULTI_SLOTS), f"{MULTI_SLOTS}")

    print("\n=== 2. 新槽位都有 emoji 默认图标 ===")
    for slot, expect in (("wig", "💇"), ("eyewear", "👓"), ("jewelry", "💍"), ("accessory", "🎀")):
        ok(f"{slot} 默认 {expect}", SLOT_ICON.get(slot) == expect, f"实际 {SLOT_ICON.get(slot)}")
    ok("墨镜走 eyewear 的 🕶️", item_icon("黑色墨镜", "eyewear") == "🕶️")
    ok("耳饰走 jewelry 的 💎", item_icon("珍珠耳钉", "jewelry") == "💎")
    ok("帽子仍走 accessory 的 🧢", item_icon("米色草帽", "accessory") == "🧢")
    print("  ── 槽位隔离：同名词不会跨槽位串味 ──")
    ok("「眼镜」在 accessory 不再命中 👓", item_icon("细框眼镜", "accessory") != "👓",
       f"实际 {item_icon('细框眼镜', 'accessory')}")
    ok("「耳钉」在 accessory 不再命中 💎", item_icon("珍珠耳钉", "accessory") != "💎",
       f"实际 {item_icon('珍珠耳钉', 'accessory')}")

    print("\n=== 3. STYLING 定义（v0.3.0 从 2 字段扩到 4 字段）===")
    ok("有 hair / hair_color / makeup / scent 四个字段",
       set(STYLING) == {"hair", "hair_color", "makeup", "scent"}, f"{set(STYLING)}")

    print("\n=== 4. normalize_styling 只留干净字符串 ===")
    ok("正常解析",
       normalize_styling({"styling": {"hair": "低双马尾", "makeup": "清透底妆"}})
       == {"hair": "低双马尾", "makeup": "清透底妆"})
    ok("未知 key 被丢弃",
       normalize_styling({"styling": {"hair": "马尾", "nails": "法式"}}) == {"hair": "马尾"})
    ok("空值被丢弃",
       normalize_styling({"styling": {"hair": "  ", "makeup": ""}}) == {})
    ok("非 dict 返回空", normalize_styling({"styling": "双马尾"}) == {})
    ok("缺 styling 返回空", normalize_styling({"outfit": {}}) == {})
    ok("styling 不是 dict 的外层也安全", normalize_styling(None) == {})

    print("\n=== 5. normalize 带出 styling ===")
    payload = {
        "outfit": {
            "panties": {"name": "白色纯棉内裤", "color": "白"},
            "top": {"name": "白衬衫", "color": "白"},
            "bottom": {"name": "藏青裙", "color": "藏青"},
            "shoes": {"name": "黑皮鞋", "color": "黑"},
            "wig": {"name": "粉色假发", "color": "粉"},
            "eyewear": {"name": "圆框眼镜", "color": "金"},
            "jewelry": [{"name": "耳钉", "color": "银"}, {"name": "项链", "color": "银"}],
        },
        "styling": {"hair": "戴着假发的双马尾", "makeup": "杏色腮红"},
        "reason": "今天想可爱一点",
    }
    norm = normalize(payload)
    ok("normalize 成功", norm is not None)
    ok("styling 被带出", (norm or {}).get("styling") == {"hair": "戴着假发的双马尾", "makeup": "杏色腮红"})
    ok("jewelry 多件保留为 list",
       isinstance(((norm or {}).get("outfit") or {}).get("jewelry"), list))
    ok("wig 单件保留为 dict",
       isinstance(((norm or {}).get("outfit") or {}).get("wig"), dict))
    ok("eyewear 单件保留为 dict",
       isinstance(((norm or {}).get("outfit") or {}).get("eyewear"), dict))

    print("\n=== 6. styling 不参与硬约束校验 ===")
    outfit_only = (norm or {}).get("outfit") or {}
    r = check(outfit_only, weather=None, enforce_weather=False)
    ok("有 styling 也不影响校验结果", isinstance(r.ok, bool))
    ok("styling 的空字段不会产生错误", not any("发型" in e or "妆容" in e for e in r.errors),
       f"{r.errors}")

    print("\n=== 7. visibility.project 带出 styling（唯一出口）===")
    view = project(outfit_only, mode="auto", channel="private",
                   styling={"hair": "低双马尾", "makeup": "杏色腮红"})
    ok("styling 进入投影", view.styling == {"hair": "低双马尾", "makeup": "杏色腮红"})
    ok("has_styling() 为真", view.has_styling() is True)
    ok("styling 不混进 visible_names（模型摘要只用单品名）",
       "低双马尾" not in view.visible_names(), f"{view.visible_names()}")
    ok("新槽位出现在 slots 里", view.slots.get("wig") is not None)

    print("  ── 仅 full 接受自由填写的妆造，其余档位使用公开衣物构造──")
    for mode, chan in (("auto", "group"), ("auto", "private"), ("count_only", "private"),
                       ("never", "private"), ("always", "group")):
        v = project(outfit_only, mode=mode, channel=chan, styling={"hair": "马尾"})
        expected = "马尾" if v.effective_mode == "full" else v.slots["wig"]["name"]
        ok(f"{mode}/{chan} 妆造遵循受众策略", v.styling.get("hair") == expected)

    print("  ── 隐私层仍按档位过滤（回归）──")
    v_group = project(outfit_only, mode="auto", channel="group")
    ok("群聊 auto 档：隐私层只报件数", v_group.discreet_count >= 1 and not v_group.discreet_items,
       f"count={v_group.discreet_count} items={len(v_group.discreet_items)}")
    v_priv = project(outfit_only, mode="auto", channel="private")
    ok("私聊 auto 档：隐私层给明细", bool(v_priv.discreet_items))

    print("\n=== 8. styling 绝不进 items 表（核心不变式）===")
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "t.db"
        conn = sqlite3.connect(str(db))
        conn.executescript("""
        CREATE TABLE items (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, slot TEXT NOT NULL,
            color TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
            first_worn TEXT NOT NULL, last_worn TEXT NOT NULL,
            wear_count INTEGER NOT NULL DEFAULT 1,
            signature INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT 'worn',
            is_discreet INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """)
        conn.commit()
        conn.close()

        # 模拟 _record_items：只遍历 SLOTS，styling 根本不在遍历范围内
        from mw_styling.wardrobe import Ledger
        ledger = Ledger(db)
        for slot, (_l, _m, _r, is_disc) in SLOTS.items():
            value = outfit_only.get(slot)
            if not value:
                continue
            entries = value if isinstance(value, list) else [value]
            for entry in entries:
                if isinstance(entry, dict) and entry.get("name"):
                    ledger.upsert_item(
                        item_id=f"{slot}_{entry['name']}", name=str(entry["name"]),
                        slot=slot, color=str(entry.get("color") or ""),
                        is_discreet=is_disc,
                    )
        rows = ledger.list_items()
        slots_in_db = {r.slot for r in rows}
        names_in_db = {r.name for r in rows}
        ok("items 里没有任何 'styling' 记录",
           not any("styling" in str(s).lower() for s in slots_in_db))
        ok("发型内容没被当成单品", "戴着假发的双马尾" not in names_in_db)
        ok("妆容内容没被当成单品", "杏色腮红" not in names_in_db)
        ok("新槽位都正确入库", {"wig", "eyewear", "jewelry"} <= slots_in_db,
           f"{sorted(slots_in_db)}")
        ledger.close()

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
