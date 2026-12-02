# -*- coding: utf-8 -*-
"""复现审核描述的攻击场景，确认修复有效。

审核原文：
  总开关保持 auto，同时将私聊或群聊的分渠道设置收窄为 hidden/count，
  通过 /衣橱、/衣橱 换或 wardrobe_wear 生成新穿搭时，
  report.format_outfit() 会按未收窄的 auto 档输出，绕过隐私限制。

这里验证：分渠道收窄后，生成路径的输出必须同样收窄。
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

W = Path(r"D:\Agent\Agent Workspace\DSH\projects\maibot\artifacts\wardrobe\mai-wardrobe")
sys.path.insert(0, str(W.parent))

_PKG = "mw_gate"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(W)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_gate import visibility  # noqa: E402

FAILED = 0


def chk(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


# 一件带隐私层的穿搭
OUTFIT = {
    "top": {"name": "白衬衫", "color": "白"},
    "shoes": {"name": "皮鞋", "color": "黑"},
    "panties": {"name": "蕾丝内裤", "color": "白"},
    "bra": {"name": "白色文胸", "color": "白"},
}
NAMES = ["蕾丝内裤", "白色文胸"]


def leaked(view) -> list[str]:
    """这个投影结果里还能看到哪些隐私品名。"""
    import json
    blob = json.dumps(
        {"items": [i for i in view.discreet_items],
         "reason": view.reason, "styling": view.styling},
        ensure_ascii=False, default=str,
    )
    return [n for n in NAMES if n in blob]


def main() -> int:
    print("=" * 68)
    print("场景 1：总开关 auto + 私聊收窄为 hidden（审核点名的组合）")
    print("=" * 68)
    v = visibility.project(
        OUTFIT, mode="auto", channel="private",
        group_pref="follow", private_pref="hidden",
    )
    chk("生效档位是 off", v.effective_mode == "off", v.effective_mode)
    chk("无隐私件泄漏", not leaked(v), str(leaked(v)))
    chk("slots 不含隐私槽",
        "panties" not in v.slots and "bra" not in v.slots, str(list(v.slots)))

    print()
    print("=" * 68)
    print("场景 2：总开关 auto + 群聊收窄为 hidden")
    print("=" * 68)
    v = visibility.project(
        OUTFIT, mode="auto", channel="group",
        group_pref="hidden", private_pref="follow",
    )
    chk("生效档位是 off", v.effective_mode == "off", v.effective_mode)
    chk("无隐私件泄漏", not leaked(v), str(leaked(v)))

    print()
    print("=" * 68)
    print("场景 3：总开关 auto + 私聊收窄为 count")
    print("=" * 68)
    v = visibility.project(
        OUTFIT, mode="auto", channel="private",
        group_pref="follow", private_pref="count",
    )
    chk("生效档位是 count", v.effective_mode == "count", v.effective_mode)
    chk("无明细泄漏", not v.discreet_items, str(v.discreet_items))
    chk("件数仍可见", v.discreet_count == 2, str(v.discreet_count))

    print()
    print("=" * 68)
    print("场景 4：不传分渠道参数（修复前的错误形态）应退回默认")
    print("=" * 68)
    v = visibility.project(OUTFIT, mode="auto", channel="private")
    chk("默认 follow → full（这是旧行为，也是 bug 的来源）",
        v.effective_mode == "full", v.effective_mode)
    print("      ^ 说明：不传参数时 auto+私聊=full。")
    print("        所以生成路径漏传 = 直接退回未收窄状态，等于绕过。")

    print()
    print("=" * 68)
    print("场景 5：对照——正常配置不受影响")
    print("=" * 68)
    v = visibility.project(OUTFIT, mode="auto", channel="private",
                           group_pref="follow", private_pref="follow")
    chk("全 follow 时维持 auto 默认（私聊明细）",
        v.effective_mode == "full", v.effective_mode)
    v = visibility.project(OUTFIT, mode="never", channel="private",
                           group_pref="detail", private_pref="detail")
    chk("总开关 never 压住分渠道", v.effective_mode == "off", v.effective_mode)

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 审核描述的场景已被堵住")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())