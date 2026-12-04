# -*- coding: utf-8 -*-
"""精确排查隐私出口（修正版）。

上一版误报的原因：
1. format_outfit(view, ...) 的 view 已经过 project()，隐私已在 project 内处理，
   不需要再传 discreet
2. resolve_mode_scoped 内部调用裸 resolve_mode 是对的（算基础上界）

真正的判断标准：
- 凡是**直接接收原始 items/outfit 并自行决定可见度**的调用，必须用 scoped
- 凡是接收**已投影的 ViewOutfit** 的调用，不用管（project 已处理）
"""

from __future__ import annotations

import ast
import sys
import types
from pathlib import Path

W = Path(r"D:\Agent\Agent Workspace\DSH\projects\maibot\artifacts\wardrobe\mai-wardrobe")

FAILED = 0


def chk(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


def main() -> int:
    print("=" * 72)
    print("1. resolve_mode 的裸调用（必须只出现在 scoped 内部）")
    print("=" * 72)
    for fname in ("plugin.py", "visibility.py", "report.py", "webui_data.py",
                  "webui_manage.py"):
        p = W / fname
        if not p.exists():
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            name = f.id if isinstance(f, ast.Name) else (
                f.attr if isinstance(f, ast.Attribute) else None)
            if name != "resolve_mode":
                continue
            # visibility.py 里的定义内调用是合法的
            if fname == "visibility.py":
                chk(f"  {fname} L{node.lineno} 裸 resolve_mode（scoped 内部）", True)
                continue
            chk(f"  {fname} L{node.lineno} 裸 resolve_mode", False,
                "应改用 resolve_mode_scoped")

    print()
    print("=" * 72)
    print("2. format_wardrobe 的 discreet 必须来自 scoped")
    print("=" * 72)
    # format_wardrobe 直接吃 items 列表，必须外部传入正确的 discreet
    for fname in ("plugin.py",):
        tree = ast.parse((W / fname).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else None
            if name != "format_wardrobe":
                continue
            kws = {k.arg: k.value for k in node.keywords if k.arg}
            if "discreet" not in kws:
                chk(f"  {fname} L{node.lineno} format_wardrobe 无 discreet", False)
                continue
            src = ast.unparse(kws["discreet"])
            ok = "resolve_mode_scoped" in src
            chk(f"  {fname} L{node.lineno} discreet 来自 scoped", ok,
                src[:50] if not ok else "")

    print()
    print("=" * 72)
    print("3. project() 的调用必须传 group_pref / private_pref")
    print("=" * 72)
    tree = ast.parse((W / "plugin.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if not (isinstance(f, ast.Attribute) and f.attr == "project"):
            continue
        kws = {k.arg for k in node.keywords if k.arg}
        missing = {"group_pref", "private_pref"} - kws
        chk(f"  L{node.lineno} project 传了分渠道参数", not missing,
            f"缺 {sorted(missing)}" if missing else "")

    print()
    print("=" * 72)
    print("4. 攻击场景复现：/衣橱 衣柜 与 wardrobe_list")
    print("=" * 72)
    import sys
    sys.path.insert(0, str(W.parent))
    pkg_name = "mw_exit"
    if pkg_name not in sys.modules:
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [str(W)]  # type: ignore[attr-defined]
        sys.modules[pkg_name] = pkg
    from mw_exit import visibility  # noqa: E402

    # 审核描述：总开关 auto + 私聊 hidden
    # 修复前 resolve_mode("auto","private") = "full" → 泄漏
    # 修复后 resolve_mode_scoped(..., private_pref="hidden") = "off"
    before = visibility.resolve_mode("auto", "private")
    after = visibility.resolve_mode_scoped(
        "auto", "private", group_pref="follow", private_pref="hidden")
    chk("裸 resolve_mode 返回 full（这是漏洞来源）", before == "full", before)
    chk("scoped 返回 off（修复生效）", after == "off", after)

    after2 = visibility.resolve_mode_scoped(
        "auto", "private", group_pref="follow", private_pref="count")
    chk("私聊 count 时 scoped 返回 count", after2 == "count", after2)

    after3 = visibility.resolve_mode_scoped(
        "auto", "group", group_pref="hidden", private_pref="follow")
    chk("群聊 hidden 时 scoped 返回 off", after3 == "off", after3)

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 所有隐私出口都正确")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())