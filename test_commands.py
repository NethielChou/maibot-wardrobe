"""命令参数解析自测。

覆盖真实 QQ 消息的几种形态，确保子命令能被正确识别。
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

_PKG = "mw_cmdtest"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_cmdtest.plugin import _split_args, _strip_command_prefix  # noqa: E402

FAILED = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


def parse(text: str) -> tuple[str, list[str]]:
    """复现命令处理里的解析逻辑。"""

    args = _split_args(text)
    if args and _strip_command_prefix(args[0]) in {"", "衣橱", "wardrobe"}:
        args = args[1:]
    if args and args[0].startswith(("/", "／", "!")):
        args = args[1:]
    if not args:
        return "", []
    return args[0].lower(), args[1:]


CASES = [
    # (输入消息, 期望子命令, 期望其余参数)
    ("/衣橱", "", []),
    ("/衣橱 衣柜", "衣柜", []),
    ("/衣橱 换", "换", []),
    ("/衣橱 换 正式一点", "换", ["正式一点"]),
    ("/衣橱 干涉 这周都穿深色", "干涉", ["这周都穿深色"]),
    ("/衣橱 丢 宽松条纹T恤", "丢", ["宽松条纹T恤"]),
    ("/衣橱 送 樱粉色针织开衫", "送", ["樱粉色针织开衫"]),
    ("/衣橱 待批", "待批", []),
    ("/衣橱 批准", "批准", []),
    ("/衣橱 驳回", "驳回", []),
    ("/衣橱 解除干涉", "解除干涉", []),
    # 无斜杠
    ("衣橱 衣柜", "衣柜", []),
    # 全角斜杠 / 感叹号
    ("／衣橱 衣柜", "衣柜", []),
    ("!衣橱 衣柜", "衣柜", []),
    # 英文别名
    ("/wardrobe 衣柜", "衣柜", []),
    ("/wardrobe", "", []),
    # 多余空格
    ("/衣橱   衣柜", "衣柜", []),
    # 前后空格
    ("  /衣橱 衣柜  ", "衣柜", []),
    # 带 @ 提及（QQ 群里常见）
    ("/衣橱 衣柜", "衣柜", []),
]


def main() -> int:
    print("=== 命令解析测试 ===")
    for text, expect_sub, expect_rest in CASES:
        sub, rest = parse(text)
        check(f"{text!r} → 子命令={sub!r} 参数={rest}",
              sub == expect_sub and rest == expect_rest,
              f"实际 子命令={sub!r} 参数={rest}")

    print("\n=== _strip_command_prefix 单元测试 ===")
    for token, expect in [
        ("/衣橱", "衣橱"), ("衣橱", "衣橱"), ("/wardrobe", "wardrobe"),
        ("／衣橱", "衣橱"), ("!衣橱", "衣橱"), ("", ""), ("  /衣橱  ", "衣橱"),
    ]:
        got = _strip_command_prefix(token)
        check(f"{token!r} → {got!r}", got == expect, f"期望 {expect!r}")

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())