# -*- coding: utf-8 -*-
"""对外联动接口 get_today_outfit 的测试。

核心验证：**隐私层永不泄漏**，无论用户后台怎么配置。
这是对麦生活作者承诺的硬约束，必须有测试守着。
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
import types
from pathlib import Path

W = Path(__file__).resolve().parent
sys.path.insert(0, str(W.parent))

_PKG = "mw_api"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(W)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

FAILED = 0


def chk(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


class FakeLogger:
    def info(self, *a, **k):
        pass

    def warning(self, *a, **k):
        pass

    def error(self, *a, **k):
        pass


class FakePaths:
    def __init__(self, root: Path):
        self.data_dir = str(root / "data")


class FakeCtx:
    def __init__(self, root: Path):
        self.paths = FakePaths(root)
        self.logger = FakeLogger()


# 一件带隐私层的完整穿搭
FULL_OUTFIT = {
    "top": {"name": "白衬衫", "color": "月白", "detail": "领口有细褶，配薄纱蕾丝胸衣正好"},
    "wig": {"name": "栗色卷发", "color": "栗色"},
    "bottom": {"name": "藏青半裙", "color": "藏青"},
    "socks": {"name": "过膝长袜", "color": "墨黑"},
    "shoes": {"name": "浅口单鞋", "color": "浅杏"},
    "jewelry": [{"name": "青玉发簪", "color": "青玉"}],
    # ↓↓↓ 隐私层：以下三个绝不应出现在 API 返回里
    "bra": {"name": "薄纱蕾丝胸衣", "color": "暗绯"},
    "panties": {"name": "丝光绸衬裤", "color": "月白"},
    "intimate": [{"name": "黑色吊带夹", "color": "墨黑"}],
}
PRIVATE_NAMES = ["薄纱蕾丝胸衣", "丝光绸衬裤", "黑色吊带夹"]


async def run_case(discreet_mode: str) -> dict:
    """在指定隐私配置下调用 API，返回结果。"""
    from mw_api.config import WardrobeConfig
    from mw_api.plugin import WardrobePlugin

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        plugin = WardrobePlugin()
        plugin._ctx = FakeCtx(root)  # noqa: SLF001

        cfg = WardrobeConfig()
        cfg.display.discreet_display = discreet_mode  # type: ignore[assignment]
        cfg.linkage.share_outfit = True   # 测试公开接口需显式开启
        plugin._plugin_config_instance = cfg  # noqa: SLF001

        await plugin.on_load()

        # 写入一条带隐私层的穿搭
        plugin._ledger.save_outfit(  # noqa: SLF001
            day=__import__("datetime").date.today().isoformat(),
            payload={"outfit": FULL_OUTFIT, "reason": "因为穿了丝光绸衬裤所以这样搭",
                     "styling": {"hair": "长发挽起", "makeup": "薄粉", "scent": "和丝光绸衬裤同款的皂香"}},
            weather="晴 5°C",
            decided_by="self",
        )

        result = await plugin.get_today_outfit()
        # 相同公开衣物，独立改变私密记录、自由文本和未知槽位。
        other = dict(FULL_OUTFIT)
        other["bra"] = {"name": "另一件衣物"}
        other.pop("intimate")
        other["top"] = dict(other["top"], detail="另一段搭配手记")
        other["future_slot"] = {"name": "未审阅的字段"}
        plugin._ledger.save_outfit(
            day=__import__("datetime").date.today().isoformat(),
            payload={"outfit": other, "reason": "另一段手记", "styling": {"future_key": "自由描述"}},
            weather="", decided_by="self",
        )
        alternate = await plugin.get_today_outfit()
        chk(f"{discreet_mode}: 隐藏变化不影响完整公开响应", result == alternate)
        # Windows 上必须先关库，否则临时目录删不掉
        await plugin.on_unload()

        import json
        blob = json.dumps(result, ensure_ascii=False)
        leaked = [n for n in PRIVATE_NAMES if n in blob]
        return {"result": result, "leaked": leaked, "blob": blob}


async def main_async() -> int:
    print("=" * 72)
    print("get_today_outfit 结构检查")
    print("=" * 72)

    # 用户后台设成「总是显示明细」——最宽松的配置
    data = await run_case("always")
    res = data["result"]

    chk("返回 success=True", res.get("success") is True)
    chk("有 result 字段", "result" in res)
    payload = res.get("result") or {}
    chk("available=True", payload.get("available") is True, str(payload.get("available")))
    chk("date 正确", payload.get("date") == __import__("datetime").date.today().isoformat(), str(payload.get("date")))
    chk("items 非空", bool(payload.get("items")), f"{len(payload.get('items') or [])} 件")
    chk("妆造只根据可见假发构造", payload.get("styling") == {"hair": "卷发", "hair_color": "栗色"}, str(payload.get("styling")))
    chk("palette 有颜色", bool(payload.get("palette")),
        str(payload.get("palette")))

    print()
    print("=" * 72)
    print("隐私隔离：即便后台设为 always，API 也不得给出贴身层")
    print("=" * 72)
    for mode in ("always", "auto", "count_only", "never"):
        d = await run_case(mode)
        chk(f"  discreet_display={mode:11s} 无隐私泄漏",
            not d["leaked"], str(d["leaked"]))
        items = (d["result"].get("result") or {}).get("items") or []
        slots = {i["slot"] for i in items}
        chk(f"  discreet_display={mode:11s} 槽位不含隐私层",
            not (slots & {"bra", "panties", "base", "intimate"}), str(sorted(slots)))

    print()
    print("=" * 72)
    print("内容正确性（always 模式下逐项核对）")
    print("=" * 72)
    items = payload.get("items") or []
    by_slot = {i["slot"]: i for i in items}
    chk("含 top", "top" in by_slot, str(sorted(by_slot)))
    chk("含 shoes", "shoes" in by_slot)
    chk("含 socks", "socks" in by_slot)
    chk("含 jewelry", "jewelry" in by_slot)

    if "top" in by_slot:
        top = by_slot["top"]
        chk("top 名字正确", top["name"] == "衬衫", top["name"])
        chk("top 有 hex 色值", top["hex"].startswith("#"), top["hex"])
        chk("top 有中文色名", top["color"] == "月白", top["color"])
        chk("top detail 保留字段类型，不传自由描述", top["detail"] == "", top["detail"])
        chk("top 有中文 label", top["label"] == "上衣", top["label"])

    # reason 不应出现（可能提到内衣）
    chk("不含 reason 字段（防泄漏）", "reason" not in payload or not payload["reason"],
        str(payload.get("reason")))
    chk("reason 内容未泄漏", "丝光绸衬裤" not in data["blob"])

    chk("发型来自公开假发，忽略原始妆造", "长发挽起" not in data["blob"])

    print()
    print("=" * 72)
    print("空态与降级")
    print("=" * 72)
    from mw_api.config import WardrobeConfig
    from mw_api.plugin import WardrobePlugin

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        plugin = WardrobePlugin()
        plugin._ctx = FakeCtx(root)  # noqa: SLF001
        _c = WardrobeConfig()
        _c.linkage.share_outfit = True
        plugin._plugin_config_instance = _c  # noqa: SLF001
        await plugin.on_load()

        # 没有穿搭记录
        r = await plugin.get_today_outfit()
        p = r.get("result") or {}
        chk("空衣柜时 success=True", r.get("success") is True)
        chk("空衣柜时 available=False", p.get("available") is False)
        chk("空衣柜时 items 为空", p.get("items") == [])
        chk("空衣柜时给出 reason", bool(p.get("reason")), str(p.get("reason")))

        # 只有隐私层的穿搭
        plugin._ledger.save_outfit(  # noqa: SLF001
            day=__import__("datetime").date.today().isoformat(),
            payload={"outfit": {"bra": {"name": "蕾丝胸衣", "color": "白"}},
                     "reason": "", "styling": {}},
            weather="", decided_by="self",
        )
        r2 = await plugin.get_today_outfit()
        p2 = r2.get("result") or {}
        chk("只有隐私层时 available=False", p2.get("available") is False,
            str(p2.get("available")))
        chk("只有隐私层时 items 为空", p2.get("items") == [])
        chk("隐藏变化不改变完整空响应", r == r2)
        from unittest.mock import patch
        from types import SimpleNamespace
        from mw_api.visibility import public_outfit_result

        old_row = SimpleNamespace(date="缺少归档日期", payload={"outfit": FULL_OUTFIT})
        chk("旧记录的异常日期统一降级", public_outfit_result(old_row) == r)
        changed = dict(FULL_OUTFIT, top={"name": "宽领衬衫", "color": "未确认的颜色说明"})
        snapshot = SimpleNamespace(date=__import__("datetime").date.today().isoformat(),
                                   payload={"outfit": changed})
        fields = next(it for it in public_outfit_result(snapshot)["result"]["items"] if it["slot"] == "top")
        chk("未知颜色保留安全版型，只清空色名和色值",
            (fields["name"], fields["color"], fields["hex"]) == ("衬衫", "", ""))
        with patch.object(plugin._ledger, "get_outfit", side_effect=ValueError("内部诊断")):
            chk("读取错误采用和无记录相同的响应", await plugin.get_today_outfit() == r)
        await plugin.on_unload()

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


def main() -> int:
    return asyncio.run(main_async())


if __name__ == "__main__":
    raise SystemExit(main())
