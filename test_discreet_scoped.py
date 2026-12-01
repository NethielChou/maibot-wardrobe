"""分渠道贴身层显示 + 干涉缓存失效 的回归测试。

用户要求：贴身层应该有「总开关 + 按聊天流（群聊/私聊）分别设置」，
参考适配器的设置方式。

规则：
1. 总开关是上界（never 直接全关）
2. 分渠道只能收窄，不能放宽
3. follow = 跟随总开关
4. 未知渠道永远最保守
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

HERE = Path(r"D:\Agent\Agent Workspace\DSH\projects\maibot\artifacts\wardrobe\mai-wardrobe")
sys.path.insert(0, str(HERE.parent))

_PKG = "mw_scoped"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_scoped import visibility  # noqa: E402
from mw_scoped.visibility import resolve_mode_scoped, project  # noqa: E402

FAILED = 0


def chk(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


OUTFIT = {
    "top": {"name": "白衬衫", "color": "白"},
    "shoes": {"name": "皮鞋", "color": "黑"},
    "panties": {"name": "蕾丝内裤", "color": "白"},
    "bra": {"name": "白色文胸", "color": "白"},
}


def main() -> int:
    print("=" * 66)
    print("A. 总开关默认行为（回归，与改前一致）")
    print("=" * 66)
    cases = [
        ("auto", "private", "full"),
        ("auto", "group", "count"),
        ("auto", "unknown", "off"),
        ("always", "group", "full"),
        ("count_only", "private", "count"),
        ("never", "private", "off"),
    ]
    for mode, chan, expect in cases:
        got = resolve_mode_scoped(mode, chan)
        chk(f"{mode}/{chan} → {expect}", got == expect, got)

    print()
    print("=" * 66)
    print("B. 分渠道设置：能收窄")
    print("=" * 66)
    # 总开关允许明细，群聊收窄成只报件数
    got = resolve_mode_scoped("always", "group", group_pref="count")
    chk("always + 群聊=count → count", got == "count", got)

    # 总开关允许明细，群聊完全不提
    got = resolve_mode_scoped("always", "group", group_pref="hidden")
    chk("always + 群聊=hidden → off", got == "off", got)

    # 私聊也收窄
    got = resolve_mode_scoped("auto", "private", private_pref="count")
    chk("auto + 私聊=count → count（原本 full）", got == "count", got)

    got = resolve_mode_scoped("auto", "private", private_pref="hidden")
    chk("auto + 私聊=hidden → off", got == "off", got)

    print()
    print("=" * 66)
    print("C. 分渠道设置：不能放宽（总开关是上界）")
    print("=" * 66)
    # 总开关只说件数，私聊聊想给明细 → 仍只给件数
    got = resolve_mode_scoped("count_only", "private", private_pref="detail")
    chk("count_only + 私聊=detail → 仍是 count", got == "count", got)

    # 总开关全关，私聊想给明细 → 仍全关
    got = resolve_mode_scoped("never", "private", private_pref="detail")
    chk("never + 私聊=detail → 仍是 off", got == "off", got)

    # 群聊本来 count，设 detail 也最多 count
    got = resolve_mode_scoped("auto", "group", group_pref="detail")
    chk("auto + 群聊=detail → 仍 count（auto 群聊本就是 count）", got == "count", got)

    print()
    print("=" * 66)
    print("D. follow = 跟随总开关")
    print("=" * 66)
    for mode, chan in (("auto", "private"), ("auto", "group"),
                       ("always", "group"), ("count_only", "private")):
        base = resolve_mode_scoped(mode, chan)
        got = resolve_mode_scoped(mode, chan, group_pref="follow", private_pref="follow")
        chk(f"{mode}/{chan} follow == base({base})", got == base, got)

    print()
    print("=" * 66)
    print("E. 未知渠道：跟随总开关（不额外放行分渠道设置）")
    print("=" * 66)
    # 原设计：always 时未知渠道也显示明细；auto 时未知渠道最保守。
    # 分渠道设置**不影响**未知渠道——它是逃生通道，不能被放大。
    got = resolve_mode_scoped("always", "unknown", group_pref="detail",
                              private_pref="detail")
    chk("always + unknown → full（原设计）", got == "full", got)

    got = resolve_mode_scoped("always", "unknown", group_pref="hidden",
                              private_pref="hidden")
    chk("always + unknown 设 hidden 也不受影响 → full", got == "full", got)

    got = resolve_mode_scoped("auto", "unknown")
    chk("auto + unknown → off（最保守）", got == "off", got)

    print()
    print("=" * 66)
    print("F. project() 端到端：分渠道生效")
    print("=" * 66)
    v = project(OUTFIT, mode="always", channel="group", group_pref="count")
    chk("群聊 count：无明细", v.discreet_items == [], str(len(v.discreet_items)))
    chk("群聊 count：有件数", v.discreet_count == 2, str(v.discreet_count))

    v = project(OUTFIT, mode="always", channel="group", group_pref="hidden")
    chk("群聊 hidden：off 档", v.effective_mode == "off", v.effective_mode)
    chk("群聊 hidden：件数也是 0", v.discreet_count == 0, str(v.discreet_count))

    v = project(OUTFIT, mode="always", channel="private", private_pref="detail")
    chk("私聊 detail：有明细", len(v.discreet_items) == 2, str(len(v.discreet_items)))

    v = project(OUTFIT, mode="auto", channel="private", private_pref="hidden")
    chk("私聊 hidden：off 档", v.effective_mode == "off", v.effective_mode)
    txt = str(v.reason) + str(v.styling)
    chk("私聊 hidden：slots 里无隐私槽", "panties" not in v.slots, str(list(v.slots)))

    print()
    print("=" * 66)
    print("G. 干涉后缓存失效（新增能力）")
    print("=" * 66)
    wd = __import__("mw_scoped.wardrobe", fromlist=["Ledger"])
    chk("Ledger 有 clear_outfit", hasattr(wd.Ledger, "clear_outfit"))
    src = (HERE / "plugin.py").read_text(encoding="utf-8")
    chk("干涉分支调用 clear_outfit", "self._ledger.clear_outfit()" in src)
    chk("解除干涉也调用 clear_outfit",
        src.count("self._ledger.clear_outfit()") >= 2,
        str(src.count("self._ledger.clear_outfit()")))
    chk("回复文案提示已作废", "已作废" in src or "作废" in src)

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())