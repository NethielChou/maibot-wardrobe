# -*- coding: utf-8 -*-
"""生命周期守卫（修正版）：检查 on_load 里引用的 self 属性是否存在。

关键排除项：
  1. `ctx` / `config` —— SDK 基类 MaiBotPlugin 提供的 @property
  2. 方法名 —— self._refresh_persona() 之类是调用，不是属性访问
  3. 类变量 / @property 装饰的方法

只检查「既不是基类 property、也不是本类方法」的纯属性。
"""

from __future__ import annotations

import ast
from pathlib import Path

W = Path(r"D:\Agent\Agent Workspace\DSH\projects\maibot\artifacts\wardrobe\mai-wardrobe")

# SDK 基类 MaiBotPlugin 提供的成员（@property 与公开方法）
SDK_PROVIDED = {
    "ctx", "config", "logger", "paths",
    "get_config_model", "has_config_model", "on_load", "on_unload",
    "set_plugin_config", "get_plugin_config",
    "get_components", "get_desktop_pet_button_states",
    "get_config_widgets", "on_config_updated",
}

FAILED = 0


def chk(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


def attr_name(node: ast.AST) -> str | None:
    if (isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"):
        return node.attr
    return None


def main() -> int:
    tree = ast.parse((W / "plugin.py").read_text(encoding="utf-8"))

    cls = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            bases = [ast.unparse(b) for b in node.bases] if hasattr(ast, "unparse") else []
            if any("MaiBotPlugin" in b for b in bases):
                cls = node
                break
    chk("找到主插件类", cls is not None, cls.name if cls else "")
    if cls is None:
        return 1

    # 本类定义的方法名（含 @property）
    methods = {
        n.name for n in cls.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    # @property 方法也算可读成员
    properties = set()
    for n in cls.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in n.decorator_list:
                dn = d.id if isinstance(d, ast.Name) else (
                    d.attr if isinstance(d, ast.Attribute) else "")
                if dn == "property":
                    properties.add(n.name)

    # 被赋值的实例属性（含 ClassVar——类级属性通过 self 读也是合法的）
    assigned: set[str] = set()
    for node in cls.body:
        # 类体里的直接赋值语句（ClassVar / 普通类属性）
        targets: list[ast.AST] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        for t in targets:
            a = attr_name(t)
            if a:
                assigned.add(a)
            elif isinstance(t, ast.Name):
                # 类体里的 `_FOO: ClassVar[...] = ...` 是普通 Name 赋值
                assigned.add(t.id)

    # 方法内部赋值的实例属性
    for node in ast.walk(cls):
        targets = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        for t in targets:
            a = attr_name(t)
            if a:
                assigned.add(a)
        if isinstance(node, ast.AugAssign):
            a = attr_name(node.target)
            if a:
                assigned.add(a)

    known = assigned | methods | properties | SDK_PROVIDED
    print(f"      已赋值属性 {len(assigned)} / 本类方法 {len(methods)} / "
          f"property {len(properties)} / SDK 提供 {len(SDK_PROVIDED)}")

    print()
    print("=" * 72)
    print("生命周期方法里读取的 self 成员")
    print("=" * 72)
    for mname in ("on_load", "on_unload"):
        method = next((n for n in cls.body
                       if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                       and n.name == mname), None)
        if method is None:
            continue
        read: dict[str, int] = {}
        for node in ast.walk(method):
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                a = attr_name(node)
                if a and a not in read:
                    read[a] = node.lineno
        bad = {k: v for k, v in read.items() if k not in known}
        chk(f"  {mname}() 引用的成员都已定义", not bad,
            f"缺失 {sorted(bad)}" if bad else f"检查 {len(read)} 个")
        for name, lineno in sorted(bad.items(), key=lambda x: x[1]):
            print(f"      ❌ L{lineno}: self.{name}")

    print()
    print("=" * 72)
    print("全类范围扫描")
    print("=" * 72)
    all_read: dict[str, int] = {}
    for node in ast.walk(cls):
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            a = attr_name(node)
            if a and a not in all_read:
                all_read[a] = node.lineno
    unknown = {k: v for k, v in all_read.items() if k not in known}
    chk("全类无未定义 self 成员", not unknown,
        f"疑似 {sorted(unknown)}" if unknown else f"{len(all_read)} 个读取全部有源")
    for name, lineno in sorted(unknown.items(), key=lambda x: x[1]):
        print(f"      ❌ L{lineno}: self.{name}")

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 生命周期引用全部有定义")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())