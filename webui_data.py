"""WebUI 页面的数据接口。

三个只读查询给自定义页面用（webui.json 里的 queries 绑定到这里）：

- ``webui_overview``  衣柜统计 + 穿着次数排行 + 今日摘要
- ``webui_outfit``    单日穿搭快照
- ``webui_history``   最近若干天的穿搭记录

设计纪律：
1. **只读**。页面不改衣柜、不改穿搭，避免页面与聊天两套写入口互相打架。
2. **隐私层要过 project()**。页面在启动器里打开，等价于「本机渠道」；
   仍走同一套 ``visibility.project()``，不新开出口。
3. 返回值必须 JSON 可序列化（宿主会做一次 JSON 校验）。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from .decision import DISCREET_SLOTS, SLOTS

# 衣柜概览里每类的展示顺序（与报告一致：先主穿搭，后装饰）
SLOT_ORDER = list(SLOTS.keys())

# 穿着次数排行默认取多少
DEFAULT_TOP = 5

# 受限渠道下，自由文本里出现隐私品名时替换成的占位词。
# 与 visibility._REDACTED 保持一致；这里单独定义是为了避免循环导入。
REDACTED = "（略）"


def _scrub(text: str, names: set[str]) -> str:
    """把自由文本里出现的隐私层品名替换掉。

    与 ``visibility._scrub()`` 同一策略：长名优先替换，避免短名把长名切碎。
    **页面必须和聊天看到同一套清理结果**——否则关掉明细后，
    「为什么这么搭」仍会把贴身物名字写在页面上。
    """

    out = str(text or "")
    if not out or not names:
        return out
    for name in sorted((n for n in names if n), key=len, reverse=True):
        if name in out:
            out = out.replace(name, REDACTED)
    return out


def _scrub_mapping(data: dict[str, Any], names: set[str]) -> dict[str, str]:
    """对 styling 这类 {key: 文本} 逐值清理，清空后的字段丢弃。"""

    out: dict[str, str] = {}
    for key, value in data.items():
        cleaned = _scrub(str(value or ""), names)
        if cleaned.strip():
            out[str(key)] = cleaned
    return out


def _discreet_names(outfit: dict[str, Any]) -> set[str]:
    """收集这次穿搭里所有隐私层单品的名字，用于清理自由文本。"""

    names: set[str] = set()
    for slot in DISCREET_SLOTS:
        value = outfit.get(slot)
        if not value:
            continue
        entries = value if isinstance(value, list) else [value]
        for entry in entries:
            if isinstance(entry, dict):
                name = str(entry.get("name") or "").strip()
                if name:
                    names.add(name)
    return names


def _wear_count(item: Any) -> int:
    """安全取穿着次数（老数据或异常值都归 0，不炸）。"""

    try:
        return max(0, int(getattr(item, "wear_count", 0) or 0))
    except (TypeError, ValueError):
        return 0


def _item_payload(item: Any, *, ordinal: int) -> dict[str, Any]:
    """单件衣柜记录的对外形态。不含内部 id 以外的任何敏感信息。"""

    return {
        "id": str(item.id),
        "name": str(item.name),
        "slot": str(item.slot),
        "slot_label": SLOTS.get(str(item.slot), (str(item.slot),))[0],
        "color": str(item.color),
        "detail": str(item.detail or ""),
        "wear_count": _wear_count(item),
        "first_worn": str(item.first_worn),
        "last_worn": str(item.last_worn),
        "signature": bool(item.signature),
        "source": str(item.source),
        "is_discreet": bool(item.is_discreet),
        "collected_at": str(getattr(item, "collected_at", "") or ""),
        "archived": bool(getattr(item, "archived", 0)),
        "ordinal": ordinal,
    }


def build_overview(
    items: list[Any],
    *,
    top_limit: int = DEFAULT_TOP,
    max_items: int = 500,
    pending: list[dict[str, Any]] | None = None,
    overrides: list[str] | None = None,
    today_payload: dict[str, Any] | None = None,
    today_weather: str = "",
    discreet_visible: bool = False,
) -> dict[str, Any]:
    """组装衣柜总览。

    Args:
        items: ``Ledger.list_items()`` 的结果
        top_limit: 穿着次数排行取前几名
        max_items: 衣柜上限（用于算占用率）
        pending: 待批准丢弃
        overrides: 生效中的管理员干涉
        today_payload: 今日 ``outfits.payload``（有 outfit / styling / reason）
        today_weather: 今日天气文本
        discreet_visible: 是否展示贴身层明细（页面是本机渠道，默认按配置来）
    """

    # ── 分类统计：隐私层单独归组，不混进普通分类 ──
    by_slot: dict[str, int] = {}
    discreet_total = 0
    for it in items:
        slot = str(it.slot)
        if slot in DISCREET_SLOTS:
            discreet_total += 1
            if not discreet_visible:
                continue
        by_slot[slot] = by_slot.get(slot, 0) + 1

    categories = []
    for slot in SLOT_ORDER:
        n = by_slot.get(slot, 0)
        if n == 0:
            continue
        label, multi, required, is_discreet = SLOTS[slot]
        categories.append({
            "slot": slot,
            "label": label,
            "count": n,
            "multi": bool(multi),
            "required": bool(required),
            "is_discreet": bool(is_discreet),
        })

    # ── 穿着次数排行（默认排除隐私层）──
    # 规则（对齐管理页设计）：
    # 1. **只列穿过的**：``wear_count > 0``，零穿着不进榜（礼物刚收到就是 0）；
    # 2. **排除已归档**（archived 不是当前在柜的单品）；
    # 3. 隐私层按 discreet_visible 决定是否参与。
    ranked_pool = [
        it for it in items
        if _wear_count(it) > 0
        and not bool(getattr(it, "archived", 0))
        and (discreet_visible or str(it.slot) not in DISCREET_SLOTS)
    ]
    ranked_pool.sort(key=lambda it: (-_wear_count(it), str(it.last_worn)))
    top = [
        _item_payload(it, ordinal=i + 1)
        for i, it in enumerate(ranked_pool[:max(1, top_limit)])
    ]
    # 给页面判断「是否还有更多」，避免它自己猜
    rank_total = len(ranked_pool)

    # ── 今日穿搭快照 ──
    today: dict[str, Any] = {"available": False}
    if today_payload:
        outfit = today_payload.get("outfit") or {}
        styling = today_payload.get("styling") or {}
        rows = []
        for slot in SLOT_ORDER:
            value = outfit.get(slot)
            if not value:
                continue
            entries = value if isinstance(value, list) else [value]
            names = [
                str(e.get("name") or "") for e in entries
                if isinstance(e, dict) and str(e.get("name") or "").strip()
            ]
            if not names:
                continue
            is_discreet = slot in DISCREET_SLOTS
            if is_discreet and not discreet_visible:
                continue
            rows.append({
                "slot": slot,
                "label": SLOTS[slot][0],
                "names": names,
                "is_discreet": is_discreet,
            })

        # 受限渠道：reason / styling 是模型自由写的，可能提到贴身物名字，
        # 必须与 visibility.project() 做同样清理。页面不能成为绕过出口。
        reason_text = str(today_payload.get("reason") or "")
        styling_out = {str(k): str(v) for k, v in styling.items() if str(v or "").strip()}
        if not discreet_visible:
            hidden = _discreet_names(outfit)
            reason_text = _scrub(reason_text, hidden)
            styling_out = _scrub_mapping(styling_out, hidden)

        today = {
            "available": True,
            "weather": today_weather,
            "reason": reason_text,
            "rows": rows,
            "styling": styling_out,
        }

    total = len(items)
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "total": total,
        "max_items": int(max_items),
        "usage_ratio": round(total / max_items, 4) if max_items > 0 else 0.0,
        "categories": categories,
        "discreet": {
            "visible": bool(discreet_visible),
            "count": discreet_total,
        },
        "top": top,
        "top_total": rank_total,
        "today": today,
        "pending": list(pending or []),
        "overrides": list(overrides or []),
    }


def build_outfit(
    day: str,
    payload: dict[str, Any] | None,
    *,
    weather: str = "",
    decided_by: str = "",
    discreet_visible: bool = False,
) -> dict[str, Any]:
    """单日穿搭快照。"""

    if not payload:
        return {"day": day, "available": False}

    outfit = payload.get("outfit") or {}
    styling = payload.get("styling") or {}
    rows = []
    for slot in SLOT_ORDER:
        value = outfit.get(slot)
        if not value:
            continue
        entries = value if isinstance(value, list) else [value]
        items = [
            {
                "name": str(e.get("name") or ""),
                "color": str(e.get("color") or ""),
                "detail": str(e.get("detail") or ""),
            }
            for e in entries
            if isinstance(e, dict) and str(e.get("name") or "").strip()
        ]
        if not items:
            continue
        is_discreet = slot in DISCREET_SLOTS
        if is_discreet and not discreet_visible:
            continue
        rows.append({
            "slot": slot,
            "label": SLOTS[slot][0],
            "items": items,
            "is_discreet": is_discreet,
        })

    # 受限渠道下的自由文本清理（与 build_overview 同策略）
    reason_text = str(payload.get("reason") or "")
    styling_out = {str(k): str(v) for k, v in styling.items() if str(v or "").strip()}
    if not discreet_visible:
        hidden = _discreet_names(outfit)
        reason_text = _scrub(reason_text, hidden)
        styling_out = _scrub_mapping(styling_out, hidden)
        # 明细行里的品名本身已被跳过，但 detail 字段也可能提到别件
        for row in rows:
            for item in row["items"]:
                item["detail"] = _scrub(item["detail"], hidden)

    return {
        "day": day,
        "available": True,
        "weather": weather,
        "decided_by": decided_by,
        "reason": reason_text,
        "rows": rows,
        "styling": styling_out,
    }


def build_history(
    outfits: list[Any],
    *,
    days: int = 14,
    discreet_visible: bool = False,
) -> dict[str, Any]:
    """最近若干天穿搭记录（按日期倒序）。"""

    entries = []
    for row in outfits[:max(1, days)]:
        payload = getattr(row, "payload", None) or {}
        outfit = payload.get("outfit") or {}
        styling = payload.get("styling") or {}
        names: list[str] = []
        discreet_hidden = 0
        for slot in SLOT_ORDER:
            value = outfit.get(slot)
            if not value:
                continue
            entries_v = value if isinstance(value, list) else [value]
            slot_names = [
                str(e.get("name") or "") for e in entries_v
                if isinstance(e, dict) and str(e.get("name") or "").strip()
            ]
            if slot in DISCREET_SLOTS and not discreet_visible:
                discreet_hidden += len(slot_names)
                continue
            names.extend(slot_names)

        # 受限渠道：同样是自由文本，同样要清理
        reason_text = str(payload.get("reason") or "")
        styling_out = {str(k): str(v) for k, v in styling.items() if str(v or "").strip()}
        if not discreet_visible:
            hidden = _discreet_names(outfit)
            reason_text = _scrub(reason_text, hidden)
            styling_out = _scrub_mapping(styling_out, hidden)

        entries.append({
            "day": str(getattr(row, "date", "")),
            "weather": str(getattr(row, "weather", "") or ""),
            "decided_by": str(getattr(row, "decided_by", "") or ""),
            "reason": reason_text,
            "names": names,
            "styling": styling_out,
            "discreet_hidden": discreet_hidden,
        })

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "days": days,
        "count": len(entries),
        "discreet_visible": bool(discreet_visible),
        "entries": entries,
    }


def normalize_day(value: str) -> str:
    """把页面传进来的日期规整成 YYYY-MM-DD；非法则回退到今天。"""

    text = str(value or "").strip()
    if not text:
        return date.today().isoformat()
    try:
        return datetime.strptime(text, "%Y-%m-%d").date().isoformat()
    except ValueError:
        return date.today().isoformat()


def clamp_int(value: Any, *, default: int, low: int, high: int) -> int:
    """把页面传入的整数参数夹到合法区间。"""

    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, n))


def day_range(days: int) -> list[str]:
    """最近 N 天的日期（含今天），倒序。仅用于前端提示。"""

    today = date.today()
    return [(today - timedelta(days=i)).isoformat() for i in range(max(1, days))]