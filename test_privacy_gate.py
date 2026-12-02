# -*- coding: utf-8 -*-
"""隐私出口的静态守卫：所有 visibility.project() 调用必须传分渠道参数。

为什么需要这个测试：
v0.4.0 送审时，AI 审核发现「生成路径」的 project() 调用漏传了
group_pref / private_pref，而缓存路径传了。结果是：
总开关为 auto、但分渠道收窄为 hidden/count 时，
新生成的穿搭会按未收窄的 auto 档输出，绕过后台隐私设置。

根因是那次批量替换把两个参数插到了函数调用的**括号外**，
成了两个孤立的表达式语句——能编译通过，但参数根本没传进去。

因此这里用 AST 而不是文本匹配来检查：
文本匹配会被注释、字符串、错位括号骗过。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

W = Path(r"D:\Agent\Agent Workspace\DSH\projects\maibot\artifacts\wardrobe\mai-wardrobe")

FAILED = 0


def chk(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


def main() -> int:
    src_path = W / "plugin.py"
    src = src_path.read_text(encoding="utf-8")
    tree = ast.parse(src)

    print("=" * 68)
    print("所有 visibility.project() 调用必须传分渠道参数")
    print("=" * 68)

    sites: list[tuple[int, set[str]]] = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "project"):
            sites.append((node.lineno, {k.arg for k in node.keywords if k.arg}))

    chk("找到 project() 调用", len(sites) > 0, f"{len(sites)} 处")

    REQUIRED = {"group_pref", "private_pref"}
    for lineno, kws in sorted(sites):
        missing = REQUIRED - kws
        chk(f"  L{lineno} 传了全部分渠道参数",
            not missing,
            f"缺 {sorted(missing)}" if missing else "")

    print()
    print("=" * 68)
    print("不能有「裸表达式语句」残留（上次 bug 的形态）")
    print("=" * 68)
    # 上次的错误：group_pref=... / private_pref=... 单独成语句，在调用之外。
    # 这种语句在 AST 里是 Assign 或 Expr 且不在任何 Call 内。
    naked: list[int] = []
    for node in ast.walk(tree):
        # ast.Assign 的 target 是 Name, value 是 Call(str) —— 那是正常赋值
        # 我们要找的是「赋值目标名就是 group_pref/private_pref」的游离语句
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id in REQUIRED:
                    naked.append(node.lineno)
        # 也可能是 Expr(关键字参数被解析成别的东西)——保住底线即可

    chk("没有游离的 group_pref/private_pref 赋值语句",
        not naked, f"L{naked}" if naked else "")

    print()
    print("=" * 68)
    print("visibility.project 必须支持这两个参数（否则调用会 TypeError）")
    print("=" * 68)
    vis_src = (W / "visibility.py").read_text(encoding="utf-8")
    vis_tree = ast.parse(vis_src)
    proj = next(
        (n for n in ast.walk(vis_tree)
         if isinstance(n, ast.FunctionDef) and n.name == "project"),
        None,
    )
    chk("找到 project 定义", proj is not None)
    if proj is not None:
        params = {a.arg for a in proj.args.args} | {a.arg for a in proj.args.kwonlyargs}
        for p in REQUIRED:
            chk(f"  project() 接受 {p}", p in params, sorted(params) if p not in params else "")

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())