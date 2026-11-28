"""管理员权限判定自测。

覆盖三个来源：is_local_operator、本机平台（WebUI/控制台）、管理员 QQ 号。
重点回归：WebUI 内置聊天室的 platform 是 ``internal``，宿主的
``is_local_operator`` 只认 ``bot_console``，因此必须靠本机平台集合兜住。
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

_PKG = "mw_perms"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_perms.config import NotifySection  # noqa: E402

FAILED = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


def allowed(cfg: NotifySection, *, platform: str, user_id: str, local_op: bool) -> bool:
    """复刻 Plugin._command_allowed 的判定顺序。"""

    if local_op and cfg.local_operator_is_admin:
        return True
    platform_key = str(platform or "").strip().lower()
    if platform_key and cfg.local_operator_is_admin:
        if platform_key in cfg.local_platforms():
            return True
    user_text = str(user_id or "").strip()
    if not user_text:
        return False
    return user_text in cfg.admin_user_ids()


def main() -> int:
    cfg = NotifySection(private_user_ids="874101517")

    print("=== 1. WebUI 内置聊天室（platform=internal, user=owner）===")
    check("默认配置下 WebUI 是管理员",
          allowed(cfg, platform="internal", user_id="owner", local_op=False) is True,
          "这是本次修复的核心目标")
    check("关掉开关后 WebUI 不是管理员",
          allowed(NotifySection(private_user_ids="874101517", local_operator_is_admin=False),
                  platform="internal", user_id="owner", local_op=False) is False,
          "可配置回落为纯 QQ 号")

    print("\n=== 2. bot_console 控制台（is_local_operator=True）===")
    check("控制台是管理员",
          allowed(cfg, platform="bot_console", user_id="local_operator", local_op=True) is True)
    check("控制台只靠 local_operator 也够",
          allowed(cfg, platform="unknown_platform", user_id="", local_op=True) is True)

    print("\n=== 3. 真实 QQ 群/私聊（platform=qq）===")
    check("管理员 QQ 号是管理员",
          allowed(cfg, platform="qq", user_id="874101517", local_op=False) is True)
    check("普通群友不是管理员",
          allowed(cfg, platform="qq", user_id="123456", local_op=False) is False,
          "真实 QQ 里普通用户应被拒")
    check("空 user_id 不是管理员",
          allowed(cfg, platform="qq", user_id="", local_op=False) is False)

    print("\n=== 4. 其它本机平台 ===")
    for plat in ("webui", "maisaka_cli"):
        check(f"{plat} 是管理员",
              allowed(cfg, platform=plat, user_id="x", local_op=False) is True)
    check("大小写不敏感：INTERNAL 也认",
          allowed(cfg, platform="INTERNAL", user_id="x", local_op=False) is True)

    print("\n=== 5. 本机平台列表是内部常量，用户不可配 ===")
    # 平台标识不再暴露成配置项（用户看了也不知道干什么），但判定行为不变
    check("NotifySection 不再有 webui_platforms 字段",
       "webui_platforms" not in NotifySection.model_fields)
    check("local_platforms() 仍返回内部常量",
       cfg.local_platforms() == {"internal", "webui", "bot_console", "maisaka_cli"},
       f"{sorted(cfg.local_platforms())}")
    check("关掉开关后 internal 不再放行",
       allowed(NotifySection(private_user_ids="", local_operator_is_admin=False),
               platform="internal", user_id="owner", local_op=False) is False)

    print("\n=== 6. 多 QQ 号解析 ===")
    multi = NotifySection(private_user_ids="111, 222 333")
    check("逗号/空格混合解析", multi.admin_user_ids() == {"111", "222", "333"},
          f"实际 {sorted(multi.admin_user_ids())}")
    check("空配置解析为空集", NotifySection(private_user_ids="").admin_user_ids() == set())

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())