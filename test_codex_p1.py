"""Codex 复核 P1 三项修复的回归测试。

P1-1 群内展示：受限渠道下 reason / styling 不能带出隐私层品名
P1-2 换装权限：命令与写工具共用同一套管理员判定
P1-3 主搭互斥：四种半套组合必须在写快照前被拒绝
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

_PKG = "mw_p1"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_p1.decision import check  # noqa: E402
from mw_p1.report import format_outfit  # noqa: E402
from mw_p1.visibility import project  # noqa: E402

FAILED = 0


def ok(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


BASE = {"panties": {"name": "内裤", "color": "白"}, "shoes": {"name": "鞋", "color": "黑"}}


def main() -> int:
    print("=" * 70)
    print("P1-3 主搭互斥：四种半套组合必须被拒")
    print("=" * 70)

    legal = {
        "top+bottom": {"top": {"name": "T", "color": "白"}, "bottom": {"name": "裤", "color": "黑"}},
        "onepiece": {"onepiece": {"name": "裙", "color": "粉"}},
        "set": {"set": {"name": "套装", "color": "蓝"}},
        "top+bottom+outer": {
            "top": {"name": "T", "color": "白"}, "bottom": {"name": "裤", "color": "黑"},
            "outer": {"name": "外套", "color": "灰"},
        },
        "onepiece+outer": {
            "onepiece": {"name": "裙", "color": "粉"}, "outer": {"name": "外套", "color": "灰"},
        },
    }
    for label, extra in legal.items():
        o = dict(BASE); o.update(extra)
        r = check(o, weather=None, enforce_weather=False)
        ok(f"合法 {label}", r.ok is True, f"{r.errors}")

    illegal = {
        "onepiece+top": {"onepiece": {"name": "裙", "color": "粉"}, "top": {"name": "T", "color": "白"}},
        "onepiece+bottom": {"onepiece": {"name": "裙", "color": "粉"}, "bottom": {"name": "裤", "color": "黑"}},
        "set+top": {"set": {"name": "套装", "color": "蓝"}, "top": {"name": "T", "color": "白"}},
        "set+bottom": {"set": {"name": "套装", "color": "蓝"}, "bottom": {"name": "裤", "color": "黑"}},
        "onepiece+set": {"onepiece": {"name": "裙", "color": "粉"}, "set": {"name": "套装", "color": "蓝"}},
        "onepiece+top+bottom": {
            "onepiece": {"name": "裙", "color": "粉"}, "top": {"name": "T", "color": "白"},
            "bottom": {"name": "裤", "color": "黑"},
        },
    }
    for label, extra in illegal.items():
        o = dict(BASE); o.update(extra)
        r = check(o, weather=None, enforce_weather=False)
        ok(f"非法 {label} 被拒", r.ok is False, f"错误={r.errors}")

    # 每个部位都可穿可不穿（用户明确要求）：只穿上衣或只穿下装都合法。
    # 注意这里**不叠加 BASE**，否则测的就不是「只有 top」了。
    for label, only in (
        ("只有top", {"top": {"name": "T", "color": "白"}}),
        ("只有bottom", {"bottom": {"name": "裤", "color": "黑"}}),
        ("完全真空", {}),
    ):
        r = check(only, weather=None, enforce_weather=False)
        ok(f"合法 {label}（部位可空）", r.ok is True, f"{r.errors}")

    print()
    print("=" * 70)
    print("P1-1 受限渠道下 reason / styling 不得泄漏隐私品名")
    print("=" * 70)

    OUTFIT = {
        "top": {"name": "白衬衫", "color": "白"},
        "bottom": {"name": "黑裙", "color": "黑"},
        "shoes": {"name": "皮鞋", "color": "黑"},
        "panties": {"name": "珍珠蕾丝内裤", "color": "白"},
        "intimate": [{"name": "黑色吊带袜夹", "color": "黑"}],
    }
    NAMES = ["珍珠蕾丝内裤", "黑色吊带袜夹"]
    REASON = "因为今天穿了珍珠蕾丝内裤和黑色吊带袜夹所以搭白衬衫"
    STY = {"hair": "低双马尾", "scent": "和珍珠蕾丝内裤同款的皂香"}

    # 群聊：auto → count
    v = project(OUTFIT, reason=REASON, mode="auto", channel="group", styling=STY)
    txt = format_outfit(v)
    leaked = [n for n in NAMES if n in txt]
    ok("群聊 auto：文字无隐私品名", not leaked, f"泄漏={leaked}")
    ok("群聊 auto：卡片 reason 已清理", not any(n in v.reason for n in NAMES),
       repr(v.reason))
    ok("群聊 auto：styling 已清理",
       not any(n in v.styling.get("scent", "") for n in NAMES), v.styling)
    ok("群聊 auto：只保留可见单品，不传原手记", v.reason == "" and "衬衫" in v.visible_names(), repr(v))

    from mw_p1.cards import build_html

    other = dict(OUTFIT)
    other["top"] = dict(other["top"], detail="另一段内部备注")
    other["panties"] = {"name": "另一件测试衣物"}
    alt = project(other, reason="另一段手记", mode="auto", channel="group",
                  styling={"scent": "另一种香调"})
    ok("相同件数时，隐藏变化不影响聊天文本", format_outfit(v) == format_outfit(alt))
    ok("相同件数时，隐藏变化不影响图片渲染输入", build_html(v) == build_html(alt))

    # count_only
    v2 = project(OUTFIT, reason=REASON, mode="count_only", channel="private", styling=STY)
    ok("count_only：reason 已清理", not any(n in v2.reason for n in NAMES), repr(v2.reason))
    ok("count_only：styling 已清理",
       not any(n in v2.styling.get("scent", "") for n in NAMES), v2.styling)

    # never
    v3 = project(OUTFIT, reason=REASON, mode="never", channel="private", styling=STY)
    ok("never：reason 已清理", not any(n in v3.reason for n in NAMES), repr(v3.reason))

    # full：后台明确允许展示明细，保留原文
    v4 = project(OUTFIT, reason=REASON, mode="always", channel="private", styling=STY)
    ok("full 档保留 reason 原文（允许展示）", v4.reason == REASON)

    # 无隐私记录的结果字段与同一受限视图一致
    plain = {"top": {"name": "白衬衫", "color": "白"}, "bottom": {"name": "黑裙", "color": "黑"},
             "shoes": {"name": "皮鞋", "color": "黑"}}
    v5 = project(plain, reason="今天想去图书馆", mode="auto", channel="group")
    ok("无隐私层时仍采用同一受限手记策略", v5.reason == "", repr(v5.reason))

    # 包含多种隐私名称的整段描述一律不进入受限视图
    trick = {
        "top": {"name": "T", "color": "白"}, "bottom": {"name": "裤", "color": "黑"},
        "shoes": {"name": "鞋", "color": "黑"},
        "panties": {"name": "内裤", "color": "白"},
        "intimate": [{"name": "蕾丝内裤", "color": "白"}],
    }
    v6 = project(trick, reason="穿了蕾丝内裤", mode="auto", channel="group")
    ok("受限视图无私密原文",
       "蕾丝内裤" not in v6.reason and "内裤" not in v6.reason, repr(v6.reason))

    print()
    print("=" * 70)
    print("P1-2 换装权限：命令与写工具共用同一判定")
    print("=" * 70)

    src = (HERE / "plugin.py").read_text(encoding="utf-8")

    # 静态断言：换装分支必须先判 admin
    wear_idx = src.find('if sub in {"换", "wear", "change"}:')
    ok("找到换装分支", wear_idx > 0)
    if wear_idx > 0:
        block = src[wear_idx:wear_idx + 700]
        ok("换装分支内有 admin 判定", "if not admin:" in block, block[:200].replace("\n", " "))

    # _write_allowed 改为走 _command_allowed
    ok("_write_allowed 委托 _command_allowed",
       "_command_allowed(" in src[src.find("def _write_allowed"):src.find("def _write_allowed") + 700])
    ok("_write_allowed 接受 platform 参数",
       "platform: str = \"\"" in src[src.find("def _write_allowed"):src.find("def _write_allowed") + 400])
    ok("_write_allowed 接受 is_local_operator 参数",
       "is_local_operator: bool = False" in src[src.find("def _write_allowed"):src.find("def _write_allowed") + 500])

    # 工具调用点已传 platform
    ok("tool_wear 传入 platform",
       'platform=str(kwargs.get("platform") or "")' in src)
    ok("tool_discard 传入 platform",
       src.count('platform=str(kwargs.get("platform") or "")') >= 2)

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
