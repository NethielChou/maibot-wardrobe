# -*- coding: utf-8 -*-
"""on_load 冒烟测试：真正跑一遍生命周期，而不是只导入模块。

这是 v0.4.3 崩溃的直接教训——
之前 28 项测试全部导入模块调函数，从不触发 on_load，
所以 `self._world` 这种「只在使用时炸」的 bug 完全躲过了检查。

本测试用假的 ctx / paths / config 搭一个最小运行环境，
真正 await on_load()，确保整个初始化路径不抛异常。
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
import types
from pathlib import Path

W = Path(r"D:\Agent\Agent Workspace\DSH\projects\maibot\artifacts\wardrobe\mai-wardrobe")
sys.path.insert(0, str(W.parent))

_PKG = "mw_load"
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

    def debug(self, *a, **k):
        pass


class FakePaths:
    def __init__(self, root: Path):
        self.data_dir = str(root / "data")
        self.plugin_dir = str(root)


class FakeCtx:
    """最小可用的 PluginContext 替身。"""

    def __init__(self, root: Path):
        self.paths = FakePaths(root)
        self.logger = FakeLogger()
        self.persona = None
        self.send = None

    async def call(self, *a, **k):
        return {"success": True, "result": ""}


class FakeConfig:
    """按插件的配置模型构造真实实例（不是假对象）。"""

    @staticmethod
    def build():
        from mw_load.config import WardrobeConfig
        try:
            return WardrobeConfig()
        except Exception:  # noqa: BLE001
            # 有些 pydantic 版本需要显式传入
            return WardrobeConfig.model_validate({})


async def main_async() -> int:
    from mw_load.plugin import WardrobePlugin

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        plugin = WardrobePlugin()

        # 注入运行环境（模拟 Runner 做的事）
        plugin._ctx = FakeCtx(root)  # noqa: SLF001
        plugin._plugin_config_instance = FakeConfig.build()  # noqa: SLF001

        print("=" * 68)
        print("真正执行 on_load()")
        print("=" * 68)
        try:
            await plugin.on_load()
            chk("on_load 未抛异常", True)
        except Exception as exc:  # noqa: BLE001
            chk("on_load 未抛异常", False, f"{type(exc).__name__}: {exc}")
            return 1

        print()
        print("=" * 68)
        print("初始化后的状态")
        print("=" * 68)
        chk("_ledger 已创建", getattr(plugin, "_ledger", None) is not None)
        chk("_weather 已创建", getattr(plugin, "_weather", None) is not None)
        chk("_sense 已创建", getattr(plugin, "_sense", None) is not None)
        # 本次 bug 的核心：确保没有残留的 _world 依赖
        chk("无 _world 属性依赖（v0.4.3 崩溃点）",
            not hasattr(plugin, "_world"),
            "属性已移除" if not hasattr(plugin, "_world") else "仍存在")

        # 数据库真的落地了
        db = root / "data" / "wardrobe.db"
        chk("wardrobe.db 已创建", db.exists(), str(db))

        print()
        print("=" * 68)
        print("卸载")
        print("=" * 68)
        try:
            await plugin.on_unload()
            chk("on_unload 未抛异常", True)
        except Exception as exc:  # noqa: BLE001
            chk("on_unload 未抛异常", False, f"{type(exc).__name__}: {exc}")

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 生命周期完整跑通")
    return 0


def main() -> int:
    return asyncio.run(main_async())


if __name__ == "__main__":
    raise SystemExit(main())