"""本轮修复的回归测试。

覆盖用户报的 5 个问题 + Codex 指出的 2 个 bug：
1. 换装不进：工具权限拿不到 is_local_operator → _ai_write_allowed
2. 隐私泄漏：webui_data 的 reason/styling 未清理 → 已修
3. 图标不显示：超过宿主 512 KB 上限 → 压缩
4. 跟随麦生活时区/城市
5. 虚拟地点 + 自定义天气
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

HERE = Path(r"D:\Agent\Agent Workspace\DSH\projects\maibot\artifacts\wardrobe\mai-wardrobe")
sys.path.insert(0, str(HERE.parent))

_PKG = "mw_fix"
if _PKG not in sys.modules:
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(HERE)]  # type: ignore[attr-defined]
    sys.modules[_PKG] = pkg

from mw_fix import webui_data  # noqa: E402
from mw_fix.config import NotifySection, WeatherSection  # noqa: E402
from mw_fix.weather import Weather  # noqa: E402

FAILED = 0


def chk(label: str, cond: bool, extra: str = "") -> None:
    global FAILED
    if not cond:
        FAILED += 1
    print(f"{'✓' if cond else '✗'} {label}" + (f"   {extra}" if extra else ""))


PAYLOAD = {
    "outfit": {
        "top": {"name": "白衬衫", "color": "白"},
        "shoes": {"name": "圆头皮鞋", "color": "黑"},
        "panties": {"name": "珍珠蕾丝内裤", "color": "白"},
        "intimate": [{"name": "黑色吊带袜夹", "color": "黑"}],
    },
    "styling": {
        "hair": "低双马尾",
        "scent": "和珍珠蕾丝内裤同款的皂香",
    },
    "reason": "因为今天穿了珍珠蕾丝内裤和黑色吊带袜夹所以搭白衬衫",
}
NAMES = ["珍珠蕾丝内裤", "黑色吊带袜夹"]


class Row:
    date = "2026-11-29"
    weather = "杭州 · 冬 晴"
    decided_by = "self"
    payload = PAYLOAD


def main() -> int:
    print("=" * 68)
    print("问题2 / Codex P1：WebUI 页面不得绕过隐私设置")
    print("=" * 68)

    for label, obj in (
        ("overview(隐藏)", webui_data.build_overview([], today_payload=PAYLOAD,
                                                   discreet_visible=False)),
        ("outfit(隐藏)", webui_data.build_outfit("2026-11-29", PAYLOAD,
                                                discreet_visible=False)),
        ("history(隐藏)", webui_data.build_history([Row()], days=7,
                                                  discreet_visible=False)),
    ):
        blob = json.dumps(obj, ensure_ascii=False)
        leaked = [n for n in NAMES if n in blob]
        chk(f"{label} 无隐私品名", not leaked, f"泄漏={leaked}")

    # 可见时应当保留原文
    vis = webui_data.build_overview([], today_payload=PAYLOAD, discreet_visible=True)
    chk("可见时 reason 保留原文", vis["today"]["reason"] == PAYLOAD["reason"])
    chk("可见时 styling 保留原文",
        vis["today"]["styling"].get("scent") == PAYLOAD["styling"]["scent"])

    # 无隐私层时不该误伤
    plain = {"outfit": {"top": {"name": "白衬衫", "color": "白"}},
             "styling": {"hair": "马尾"}, "reason": "今天想去图书馆"}
    d = webui_data.build_overview([], today_payload=plain, discreet_visible=False)
    chk("无隐私层时不误伤 reason", d["today"]["reason"] == "今天想去图书馆",
        d["today"]["reason"])

    print()
    print("=" * 68)
    print("问题4/5：虚拟地点与自定义天气")
    print("=" * 68)

    ws = WeatherSection()
    chk("有 location_mode 字段", hasattr(ws, "location_mode"), ws.location_mode)
    chk("默认 real", ws.location_mode == "real")
    chk("有 virtual_place", hasattr(ws, "virtual_place"))
    chk("有 virtual_weather", hasattr(ws, "virtual_weather"))
    chk("有 virtual_season", hasattr(ws, "virtual_season"), ws.virtual_season)
    chk("virtual_season 默认 auto（不能是空串）", ws.virtual_season == "auto")

    # 虚拟天气对象行为
    vw = Weather(city="雾隐谷", place="雾隐谷", virtual=True,
                 virtual_text="常年飘着细雨，空气里有铁锈味", season="秋")
    chk("虚拟天气 label 用描述", vw.label == "常年飘着细雨，空气里有铁锈味", vw.label)
    chk("虚拟天气 as_text 含地点", "雾隐谷" in vw.as_text(), vw.as_text())
    chk("虚拟天气不做冷判断", vw.cold is False)
    chk("虚拟天气不做热判断", vw.hot is False)
    chk("虚拟天气不做雨判断", vw.rain is False)
    chk("虚拟天气不做温差判断", vw.big_swing is False)

    prompt = vw.as_prompt(None)
    chk("虚拟天气提示词含地点", "雾隐谷" in prompt, prompt[:80])
    chk("虚拟天气提示词含描述", "铁锈味" in prompt)
    chk("虚拟天气提示词说明是虚构", "虚构" in prompt or "不必套用现实常识" in prompt)

    # 真实天气不受影响
    rw = Weather(city="杭州", temp_now=2.0, temp_max=5.0, temp_min=-1.0,
                 code=71, precip_prob=80)
    chk("真实天气仍判冷", rw.cold is True)
    chk("真实天气仍判雪", rw.snow is True)
    chk("真实天气仍判雨", rw.rain is True)

    print()
    print("=" * 68)
    print("问题1：工具权限（AI 自主换装）")
    print("=" * 68)

    src = (HERE / "plugin.py").read_text(encoding="utf-8")
    chk("有 _ai_write_allowed 方法", "def _ai_write_allowed" in src)
    chk("tool_wear 用 _ai_write_allowed",
        "self._ai_write_allowed(group_id=group_id, user_id=user_id," in src)
    chk("保留 _write_allowed 给命令用", "def _write_allowed" in src)
    chk("命令仍走 _command_allowed", "self._command_allowed(" in src)

    gen = (HERE / "config.py").read_text(encoding="utf-8")
    chk("有 ai_autonomy 配置", "ai_autonomy" in gen)
    chk("默认 free", 'default="free"' in gen)

    # 模拟权限判定
    def ai_allowed(cfg_notify, cfg_gen, *, group_id, user_id, platform, local_op=False):
        platform_key = str(platform or "").strip().lower()
        if local_op or (platform_key and platform_key in cfg_notify.local_platforms()):
            return True
        if not str(group_id or "").strip():
            return True
        if str(getattr(cfg_gen, "ai_autonomy", "free")) == "free":
            return True
        return bool(user_id) and user_id in cfg_notify.admin_user_ids()

    notify = NotifySection(private_user_ids="874101517")
    gen_cfg = types.SimpleNamespace(ai_autonomy="free")
    chk("群聊 free 模式：普通群友也能让她换",
        ai_allowed(notify, gen_cfg, group_id="1019820494", user_id="999",
                   platform="qq") is True)
    chk("私聊：允许",
        ai_allowed(notify, gen_cfg, group_id="", user_id="999", platform="qq") is True)
    chk("WebUI：允许",
        ai_allowed(notify, gen_cfg, group_id="", user_id="owner",
                   platform="internal") is True)

    gen_strict = types.SimpleNamespace(ai_autonomy="admin_only")
    chk("群聊 admin_only：普通群友被拒",
        ai_allowed(notify, gen_strict, group_id="1019820494", user_id="999",
                   platform="qq") is False)
    chk("群聊 admin_only：管理员放行",
        ai_allowed(notify, gen_strict, group_id="1019820494", user_id="874101517",
                   platform="qq") is True)

    print()
    print("=" * 68)
    print("问题3：图标体积（宿主上限 512 KB）")
    print("=" * 68)

    icon = HERE / "assets" / "icon.png"
    size = icon.stat().st_size
    chk(f"icon.png 存在", icon.exists())
    chk(f"icon.png 小于 512 KB", size < 512 * 1024, f"{size/1024:.0f} KB")
    try:
        from PIL import Image
        im = Image.open(icon)
        chk("仍是正方形", im.size[0] == im.size[1], str(im.size))
        chk("尺寸 >= 256", im.size[0] >= 256, str(im.size))
    except Exception as e:  # noqa: BLE001
        chk("可读", False, str(e))

    print()
    if FAILED:
        print(f"❌ {FAILED} 项未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())