# -*- coding: utf-8 -*-
"""联动功能的测试。

重点验证：
1. 三个开关默认全关时，完全不影响原有行为
2. 开关打开时才调用其他插件
3. 其他插件返回异常/不存在时，静默降级不崩溃
4. 麦生活的 data 层与麦织的平铺层都能正确解析
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
import types
from pathlib import Path

W = Path(r"D:\Agent\Agent Workspace\DSH\projects\maibot\artifacts\wardrobe\mai-wardrobe")
sys.path.insert(0, str(W.parent))

_PKG = "mw_link"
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


# ── 假的宿主 API 返回 ──

MAI_LIFE_OK = {
    "success": True,
    "result": {"success": True, "data": {
        "city": "Shanghai", "timezone": "Asia/Shanghai",
        "local_date": "2026-12-08", "utc_offset": 8,
        "local_time": "2026-12-08T17:00:00+08:00",
    }},
}

MAI_LIFE_DISABLED = {
    "success": False,
    "error": "location_sharing_disabled",
}

MAI_WEAVE_OK = {
    "success": True,
    "result": {
        "version": 1, "ready": True,
        "city": "大庆", "timezone": "Asia/Shanghai",
        "location": "卧室", "outdoor": False,
        "sleeping": False, "energy": 79.6, "stress": 9.8,
        "current": {"id": "p1", "title": "午后小憩，翻阅《诗经》",
                    "kind": "leisure", "location": "卧室"},
        "weather": {"temperature_2m": -5.2, "apparent_temperature": -9.9,
                    "weather_code": 3},
    },
}


def make_ctx(responses: dict[str, object]):
    """构造一个假的 ctx，api.call 按 api 名返回预设结果。"""

    class Logger:
        def info(self, *a, **k):
            pass

        def warning(self, *a, **k):
            pass

        def error(self, *a, **k):
            pass

        def debug(self, *a, **k):
            pass

    class Paths:
        def __init__(self, root):
            self.data_dir = str(root / "data")

    class API:
        def __init__(self):
            self.calls: list[str] = []

        async def call(self, name, version="", **kw):
            self.calls.append(name)
            if name not in responses:
                raise RuntimeError(f"未知插件 {name}")
            val = responses[name]
            if isinstance(val, Exception):
                raise val
            return val

    class Ctx:
        def __init__(self, root):
            self.paths = Paths(root)
            self.logger = Logger()
            self.api = API()

    return Ctx


async def main_async() -> int:
    from mw_link import linkage
    from mw_link.config import WardrobeConfig
    from mw_link.plugin import WardrobePlugin

    print("=" * 72)
    print("1. 解析：麦生活（业务字段在 data 层）")
    print("=" * 72)
    Ctx = make_ctx({linkage.MAI_LIFE_LOCATION_API: MAI_LIFE_OK})
    with tempfile.TemporaryDirectory() as tmp:
        ctx = Ctx(Path(tmp))
        loc = await linkage.fetch_mai_life_location(ctx)
    chk("city 解析正确", loc.city == "Shanghai", loc.city)
    chk("timezone 解析正确", loc.timezone == "Asia/Shanghai", loc.timezone)
    chk("local_date 解析正确", loc.local_date == "2026-12-08", loc.local_date)
    chk("usable=True", loc.usable is True)

    print()
    print("=" * 72)
    print("2. 解析：麦生活关闭分享")
    print("=" * 72)
    Ctx = make_ctx({linkage.MAI_LIFE_LOCATION_API: MAI_LIFE_DISABLED})
    with tempfile.TemporaryDirectory() as tmp:
        loc2 = await linkage.fetch_mai_life_location(Ctx(Path(tmp)))
    chk("usable=False", loc2.usable is False)
    chk("note 说明是用户关闭", "关闭" in loc2.note, loc2.note)

    print()
    print("=" * 72)
    print("3. 解析：麦织（业务字段平铺）")
    print("=" * 72)
    Ctx = make_ctx({linkage.MAI_WEAVE_STATUS_API: MAI_WEAVE_OK})
    with tempfile.TemporaryDirectory() as tmp:
        life = await linkage.fetch_mai_weave_status(Ctx(Path(tmp)))
    chk("ready=True", life.ready is True)
    chk("city=大庆", life.city == "大庆", life.city)
    chk("location=卧室", life.location == "卧室", life.location)
    chk("activity 来自 current.title",
        life.activity == "午后小憩，翻阅《诗经》", life.activity)
    chk("energy=79.6", life.energy == 79.6, str(life.energy))
    chk("天气可用", life.weather_available is True)
    chk("temp=-5.2", life.temp_now == -5.2, str(life.temp_now))
    chk("weather_code=3", life.weather_code == 3, str(life.weather_code))

    print()
    print("=" * 72)
    print("4. 降级：插件不存在 / 抛异常")
    print("=" * 72)
    Ctx = make_ctx({})  # 什么都没注册 → 调用会抛异常
    with tempfile.TemporaryDirectory() as tmp:
        loc3 = await linkage.fetch_mai_life_location(Ctx(Path(tmp)))
        life3 = await linkage.fetch_mai_weave_status(Ctx(Path(tmp)))
    chk("麦生活缺失时 usable=False", loc3.usable is False)
    chk("麦生活缺失时有 note", bool(loc3.note), loc3.note)
    chk("麦织缺失时 usable=False", life3.usable is False)
    chk("麦织缺失时有 note", bool(life3.note), life3.note)
    chk("不抛异常（能走到这里就是通过）", True)

    print()
    print("=" * 72)
    print("5. 提示词区块")
    print("=" * 72)
    Ctx = make_ctx({linkage.MAI_WEAVE_STATUS_API: MAI_WEAVE_OK})
    with tempfile.TemporaryDirectory() as tmp:
        life = await linkage.fetch_mai_weave_status(Ctx(Path(tmp)))
    block = linkage.world_block(life)
    chk("有内容", bool(block), f"{len(block)} 字符")
    chk("含城市", "大庆" in block)
    chk("含位置", "卧室" in block)
    chk("含活动", "午后小憩" in block)
    chk("空状态返回空串", linkage.world_block(None) == "")
    chk("不可用状态返回空串", linkage.world_block(linkage.LifeContext()) == "")

    print()
    print("=" * 72)
    print("6. 开关默认值")
    print("=" * 72)
    cfg = WardrobeConfig()
    lk = cfg.linkage
    chk("follow_mai_life 默认关", lk.follow_mai_life is False, str(lk.follow_mai_life))
    chk("follow_mai_weave 默认关", lk.follow_mai_weave is False)
    chk("share_outfit 默认关", lk.share_outfit is False)

    print()
    print("=" * 72)
    print("7. 开关关闭时完全不调用其他插件")
    print("=" * 72)
    Ctx = make_ctx({})
    with tempfile.TemporaryDirectory() as tmp:
        ctx = Ctx(Path(tmp))
        p = WardrobePlugin()
        p._ctx = ctx  # noqa: SLF001
        p._plugin_config_instance = WardrobeConfig()  # noqa: SLF001
        await p.on_load()
        calls = list(ctx.api.calls)
        await p.on_unload()
    chk("没有发起任何 api.call", calls == [], str(calls))
    chk("_life 为空", getattr(p, "_life", "missing") is None,
        str(getattr(p, "_life", "missing")))

    print()
    print("=" * 72)
    print("8. 开关打开时才调用")
    print("=" * 72)
    Ctx = make_ctx({
        linkage.MAI_LIFE_LOCATION_API: MAI_LIFE_OK,
        linkage.MAI_WEAVE_STATUS_API: MAI_WEAVE_OK,
    })
    with tempfile.TemporaryDirectory() as tmp:
        ctx = Ctx(Path(tmp))
        p2 = WardrobePlugin()
        p2._ctx = ctx  # noqa: SLF001
        cfg2 = WardrobeConfig()
        cfg2.linkage.follow_mai_life = True
        cfg2.linkage.follow_mai_weave = True
        p2._plugin_config_instance = cfg2  # noqa: SLF001
        await p2.on_load()
        calls = list(ctx.api.calls)
        life = getattr(p2, "_life", None)
        await p2.on_unload()
    chk("调用了两个接口", len(calls) == 2, str(calls))
    chk("_life 有数据", life is not None and life.usable is True,
        str(life.summary() if life else None))

    print()
    print("=" * 72)
    print("9. share_outfit 开关控制公开接口")
    print("=" * 72)

    async def call_public(share: bool) -> dict:
        Ctx2 = make_ctx({})
        with tempfile.TemporaryDirectory() as tmp:
            ctx2 = Ctx2(Path(tmp))
            pp = WardrobePlugin()
            pp._ctx = ctx2  # noqa: SLF001
            cc = WardrobeConfig()
            cc.linkage.share_outfit = share
            pp._plugin_config_instance = cc  # noqa: SLF001
            await pp.on_load()
            import datetime
            pp._ledger.save_outfit(  # noqa: SLF001
                day=datetime.date.today().isoformat(),
                payload={"outfit": {"top": {"name": "白衬衫", "color": "月白"}},
                         "reason": "", "styling": {}},
                weather="", decided_by="self",
            )
            r = await pp.get_today_outfit()
            await pp.on_unload()
            return r

    off = asyncio.run(call_public(False)) if False else await call_public(False)
    on = await call_public(True)
    chk("关闭时 available=False",
        (off.get("result") or {}).get("available") is False,
        str((off.get("result") or {}).get("available")))
    chk("开启时 available=True",
        (on.get("result") or {}).get("available") is True,
        str((on.get("result") or {}).get("available")))
    chk("开启时 items 非空", bool((on.get("result") or {}).get("items")),
        f"{len((on.get('result') or {}).get('items') or [])} 件")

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