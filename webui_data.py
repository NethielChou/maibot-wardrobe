"""启动器总览、单日穿搭和历史的只读视图。"""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

from . import visibility
from .decision import SLOTS
from .wardrobe import Item

SLOT_ORDER = list(SLOTS)
DEFAULT_TOP = 5


def operator_mode(setting: str) -> str:
    return {"always": "full", "auto": "full", "count_only": "count"}.get(setting, "off")


def visible_id(key: str, mode: str) -> str:
    # 正式生成的 ID 本身就是槽位前缀加散列。老账本也可能直接用描述作 ID。
    if mode == "full" or re.fullmatch(r"[a-z]{1,3}_[0-9a-f]{12}", key):
        return key
    return "web_" + hashlib.sha256(key.encode("utf8")).hexdigest()


def inventory_item(item: Any, mode: str) -> Any | None:
    if mode == "full":
        return item
    slot = str(item.slot)
    if visibility.is_sensitive_item(slot, item):
        return None
    fields = visibility.safe_item_fields(slot, item)
    source = getattr(item, "source", "")
    return Item(
        id=visible_id(str(item.id), mode), slot=slot,
        name=fields["name"], color=fields["color"], detail=fields["detail"],
        source=source if source in {"worn", "given", "bought"} else "",
        wear_count=_wear_count(item), signature=bool(getattr(item, "signature", 0)),
        archived=bool(getattr(item, "archived", 0)),
        first_worn=getattr(item, "first_worn", ""), last_worn=getattr(item, "last_worn", ""),
        collected_at=getattr(item, "collected_at", ""),
    )


def pending_items(items: list[Any], pending: list[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
    if mode == "full":
        return list(pending)
    by_id = {str(item.id): item for item in items}
    result = []
    for row in pending:
        raw = by_id.get(str(row.get("item_id", "")))
        shown = inventory_item(raw, mode) if raw else None
        if shown is not None:
            result.append({"id": row["id"], "item_id": shown.id, "item_name": shown.name,
                           "slot": shown.slot, "created_at": row.get("created_at", "")})
    return result


def _wear_count(item: Any) -> int:
    try:
        return max(0, int(getattr(item, "wear_count", 0) or 0))
    except (TypeError, ValueError):
        return 0


def _item_payload(item: Any, ordinal: int) -> dict[str, Any]:
    return {
        "id": str(item.id), "name": str(item.name), "slot": str(item.slot),
        "slot_label": SLOTS.get(item.slot, (item.slot,))[0],
        "color": str(item.color), "detail": str(item.detail or ""),
        "wear_count": _wear_count(item), "first_worn": str(item.first_worn),
        "last_worn": str(item.last_worn), "signature": bool(item.signature),
        "source": str(item.source), "is_discreet": bool(item.is_discreet),
        "collected_at": str(item.collected_at or ""), "archived": bool(item.archived),
        "ordinal": ordinal,
    }


def build_outfit(day: str, payload: dict[str, Any] | None, *, weather: str = "",
                 decided_by: str = "", mode: str = "off") -> dict[str, Any]:
    if not payload:
        return {"day": day, "available": False}
    view = visibility.project_for_mode(
        payload.get("outfit") or {}, effective=mode, reason=payload.get("reason") or "",
        styling=payload.get("styling") or {},
    )
    slots = {}
    for slot, value in view.slots.items():
        slots[slot] = list(value) if isinstance(value, list) else [value]
    for entry in view.discreet_items:
        slots.setdefault(entry["slot"], []).append(entry)
    rows = []
    for slot in SLOT_ORDER:
        entries = slots.get(slot) or []
        if entries:
            rows.append({
                "slot": slot, "label": SLOTS[slot][0], "is_discreet": bool(SLOTS[slot][3]),
                "items": [{key: str(entry.get(key) or "") for key in ("name", "color", "detail")}
                          for entry in entries],
            })
    if not rows and not (mode == "count" and view.discreet_count):
        return {"day": day, "available": False}
    return {
        "day": day, "available": True, "weather": weather, "decided_by": decided_by,
        "reason": view.reason, "rows": rows, "styling": view.styling,
        "discreet_hidden": view.discreet_count if mode == "count" else 0,
    }


def build_overview(items: list[Any], *, top_limit: int = DEFAULT_TOP, max_items: int = 500,
                   pending: list[dict[str, Any]] | None = None, overrides: list[str] | None = None,
                   today_payload: dict[str, Any] | None = None, today_weather: str = "",
                   mode: str = "off") -> dict[str, Any]:
    shown = [row for it in items if (row := inventory_item(it, mode)) is not None]
    counts = Counter(it.slot for it in shown)
    categories = [
        {"slot": slot, "label": label, "count": counts[slot], "multi": bool(multi),
         "required": bool(required), "is_discreet": bool(is_private)}
        for slot, (label, multi, required, is_private) in SLOTS.items() if counts[slot]
    ]
    ranked = sorted((it for it in shown if _wear_count(it) and not it.archived),
                    key=lambda it: (-_wear_count(it), str(it.last_worn)))
    snapshot = build_outfit("", today_payload, weather=today_weather, mode=mode)
    today = {"available": False}
    if snapshot["available"]:
        today = {k: snapshot[k] for k in ("available", "weather", "reason", "styling")}
        today["rows"] = [{"slot": r["slot"], "label": r["label"],
                          "is_discreet": r["is_discreet"],
                          "names": [i["name"] for i in r["items"]]} for r in snapshot["rows"]]
    hidden = sum(visibility.is_sensitive_item(str(it.slot), it) for it in items) if mode in ("count", "full") else 0
    total = len(shown) + (hidden if mode == "count" else 0)
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "total": total, "max_items": int(max_items),
        "usage_ratio": round(total / max_items, 4) if max_items > 0 else 0.0,
        "categories": categories, "discreet": {"visible": mode == "full", "count": hidden},
        "top": [_item_payload(it, i + 1) for i, it in enumerate(ranked[:max(1, top_limit)])],
        "top_total": len(ranked), "today": today,
        "pending": pending_items(items, pending or [], mode),
        "overrides": list(overrides or []) if mode == "full" else [],
    }


def build_history(outfits: list[Any], *, days: int = 14, mode: str = "off") -> dict[str, Any]:
    entries = []
    for outfit in outfits:
        view = build_outfit(str(outfit.date), outfit.payload, weather=outfit.weather,
                            decided_by=outfit.decided_by, mode=mode)
        if not view["available"]:
            continue
        entry = {k: view[k] for k in ("day", "weather", "decided_by", "reason", "styling", "discreet_hidden")}
        entry["names"] = [it["name"] for row in view["rows"] for it in row["items"]]
        entries.append(entry)
        if len(entries) >= days:
            break
    return {"generated_at": datetime.now().isoformat(timespec="seconds"), "days": days,
            "count": len(entries), "discreet_visible": mode == "full", "entries": entries}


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
