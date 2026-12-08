"""衣柜仓储（SQLite）。

对齐本机 `mai-futures-sim/ledger.py` 的做法：
- 单文件 SQLite（stdlib），WAL 模式；
- 每个写操作在一个事务内完成；
- 路径由 `ctx.paths.data_dir` 决定，不写到插件目录外。

三张主表 + 一张待批准表：
    items          衣柜：穿过的每一件单品
    outfits        每日穿搭完整快照（按 date 主键天然去重）
    overrides      管理员干涉
    pending_discard 待批准的丢弃（仅 mode=admin 时使用）
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterator

from .visibility import is_sensitive_item

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    slot         TEXT NOT NULL,
    color        TEXT NOT NULL,
    detail       TEXT NOT NULL DEFAULT '',
    first_worn   TEXT NOT NULL,
    last_worn    TEXT NOT NULL,
    wear_count   INTEGER NOT NULL DEFAULT 1,
    signature    INTEGER NOT NULL DEFAULT 0,
    source       TEXT NOT NULL DEFAULT 'worn',
    is_discreet  INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    collected_at TEXT NOT NULL DEFAULT '',
    archived     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_items_slot ON items(slot);
CREATE INDEX IF NOT EXISTS idx_items_last_worn ON items(last_worn);

CREATE TABLE IF NOT EXISTS outfits (
    date         TEXT PRIMARY KEY,
    payload      TEXT NOT NULL,
    weather      TEXT NOT NULL DEFAULT '',
    decided_by   TEXT NOT NULL DEFAULT 'self',
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS overrides (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    scope        TEXT NOT NULL,
    target       TEXT NOT NULL DEFAULT '',
    instruction  TEXT NOT NULL,
    expires_at   TEXT,
    created_by   TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    strict       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pending_discard (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id      TEXT NOT NULL,
    item_name    TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key          TEXT PRIMARY KEY,
    value        TEXT NOT NULL
);
"""


def _ensure_item_columns(conn: sqlite3.Connection) -> None:
    """老库补 collected_at / archived 两列。"""

    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(items)").fetchall()}
    except sqlite3.Error:
        return
    for name, ddl in (
        ("collected_at", "ALTER TABLE items ADD COLUMN collected_at TEXT NOT NULL DEFAULT ''"),
        ("archived", "ALTER TABLE items ADD COLUMN archived INTEGER NOT NULL DEFAULT 0"),
    ):
        if cols and name not in cols:
            try:
                conn.execute(ddl)
                conn.commit()
            except sqlite3.Error:
                pass


def _ensure_override_columns(conn: sqlite3.Connection) -> None:
    """老库补 strict 列（SQLite 不支持 IF NOT EXISTS 加列，只能先查）。

    旧版本的 overrides 表没有 strict 列；读之前必须先补齐，
    否则会因 ``no such column`` 直接抛错。
    """

    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(overrides)").fetchall()}
    except sqlite3.Error:
        return
    if cols and "strict" not in cols:
        try:
            conn.execute(
                "ALTER TABLE overrides ADD COLUMN strict INTEGER NOT NULL DEFAULT 0"
            )
            conn.commit()
        except sqlite3.Error:
            pass


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _today() -> str:
    return date.today().isoformat()


@dataclass
class Item:
    """衣柜里的一件单品。"""

    id: str
    name: str
    slot: str
    color: str
    detail: str = ""
    first_worn: str = ""
    last_worn: str = ""
    wear_count: int = 1
    signature: int = 0
    source: str = "worn"          # worn / given / bought
    is_discreet: int = 0
    created_at: str = ""
    collected_at: str = ""        # 收下/首次入库日期
    archived: int = 0             # 1 = 已归档（移出日常衣柜，可恢复）


@dataclass
class Outfit:
    """一天的穿搭记录。"""

    date: str
    payload: dict[str, Any] = field(default_factory=dict)
    weather: str = ""
    decided_by: str = "self"
    created_at: str = ""


class Ledger:
    """衣柜账本。所有读写都从这里走。"""

    def __init__(self, db_path: str | Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self._path), timeout=10.0)
        self._conn.row_factory = sqlite3.Row
        # WAL：读写不互相阻塞，且崩溃后可恢复
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    @property
    def path(self) -> Path:
        return self._path

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001 - 关闭失败不影响退出
            pass

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        """一个写操作一个事务；异常自动回滚。"""

        try:
            yield self._conn
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    # ────────── 单品 ──────────

    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> Item:
        # 老库可能没有新列，用 keys() 判断后取默认值
        keys = set(row.keys())
        return Item(
            id=row["id"], name=row["name"], slot=row["slot"], color=row["color"],
            detail=row["detail"], first_worn=row["first_worn"], last_worn=row["last_worn"],
            wear_count=row["wear_count"], signature=row["signature"],
            source=row["source"], is_discreet=row["is_discreet"], created_at=row["created_at"],
            collected_at=(row["collected_at"] if "collected_at" in keys else "") or "",
            archived=int(row["archived"]) if "archived" in keys else 0,
        )

    def upsert_item(
        self,
        *,
        item_id: str,
        name: str,
        slot: str,
        color: str,
        detail: str = "",
        source: str = "worn",
        is_discreet: bool = False,
        initial_wear: int | None = None,
    ) -> None:
        """穿了一件：没有就新建，有就更新穿着次数与日期。

        Args:
            initial_wear: 新建时的初始穿着次数。``None`` 表示按来源推断：
                ``given``（收下的礼物）**记 0 次**——收到礼物本身不是"穿过"；
                其它来源记 1 次。
        """

        now = _now()
        today = _today()
        with self._tx() as conn:
            if not is_discreet:
                is_discreet = is_sensitive_item(slot, {"name": name, "source": source}) or bool(
                    conn.execute("SELECT 1 FROM meta WHERE key=?", (self._privacy_key(slot, name),)).fetchone()
                )
            row = conn.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone()
            if row is None:
                if initial_wear is None:
                    # 收下的礼物记 0 次：还没实际穿过
                    initial_wear = 0 if source == "given" else 1
                _ensure_item_columns(conn)
                conn.execute(
                    "INSERT INTO items (id, name, slot, color, detail, first_worn, last_worn,"
                    " wear_count, signature, source, is_discreet, created_at,"
                    " collected_at, archived)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, 0)",
                    (item_id, name, slot, color, detail, today, today,
                     int(initial_wear), source, 1 if is_discreet else 0, now, today),
                )
            else:
                conn.execute(
                    "UPDATE items SET last_worn = ?, wear_count = wear_count + 1,"
                    " name = ?, color = ?, detail = CASE WHEN ? <> '' THEN ? ELSE detail END,"
                    " is_discreet = MAX(is_discreet, ?)"
                    " WHERE id = ?",
                    (today, name, color, detail, detail, int(is_discreet), item_id),
                )

    def get_item(self, item_id: str) -> Item | None:
        row = self._conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return self._row_to_item(row) if row else None

    def list_items(self, *, slot: str = "") -> list[Item]:
        if slot:
            rows = self._conn.execute(
                "SELECT * FROM items WHERE slot = ? ORDER BY wear_count DESC, last_worn DESC",
                (slot,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM items ORDER BY slot, wear_count DESC, last_worn DESC"
            ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def item_count(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) AS n FROM items").fetchone()
        return int(row["n"]) if row else 0

    def delete_item(self, item_id: str) -> bool:
        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT name, slot, source, is_discreet FROM items WHERE id=?", (item_id,)).fetchone()
            if row and is_sensitive_item(row["slot"], dict(row)):
                # 老快照仍引用此单品。只保存分类记录的摘要键，随删除一起提交。
                conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES (?, '1')",
                             (self._privacy_key(row["slot"], row["name"]),))
            cur = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
            return cur.rowcount > 0

    def mark_signature(self, item_id: str, flag: bool = True) -> None:
        with self._tx() as conn:
            conn.execute("UPDATE items SET signature = ? WHERE id = ?",
                         (1 if flag else 0, item_id))

    def set_archived(self, item_id: str, archived: bool = True) -> bool:
        """把单件移入/移出归档。归档品不再进排行榜与日常列表，但可恢复。"""

        _ensure_item_columns(self._conn)
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE items SET archived = ? WHERE id = ?",
                (1 if archived else 0, item_id),
            )
            return cur.rowcount > 0

    def list_archived(self) -> list[Item]:
        """已归档的单品。"""

        _ensure_item_columns(self._conn)
        rows = self._conn.execute(
            "SELECT * FROM items WHERE archived = 1 ORDER BY last_worn DESC"
        ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def list_active(self, *, slot: str = "") -> list[Item]:
        """在柜单品（排除归档）。"""

        _ensure_item_columns(self._conn)
        if slot:
            rows = self._conn.execute(
                "SELECT * FROM items WHERE archived = 0 AND slot = ?"
                " ORDER BY wear_count DESC, last_worn DESC",
                (slot,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM items WHERE archived = 0"
                " ORDER BY slot, wear_count DESC, last_worn DESC"
            ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def count_archived(self) -> int:
        _ensure_item_columns(self._conn)
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM items WHERE archived = 1"
        ).fetchone()
        return int(row["n"] if row else 0)

    def outfits_using(self, item_name: str, *, slot: str = "", item_id: str = "", limit: int = 20,
                     allow_entry: Callable[[str, Any], bool] | None = None) -> list[dict[str, Any]]:
        """哪些日期的穿搭用过这个品名的单品。

        设计单要求：动一件衣服之前，主人要知道它正被哪些搭配使用。
        名字是唯一跨 ``outfits.payload`` 与 ``items`` 的连接键
        （payload 里存的是快照，不含 item_id），所以按名字匹配。

        有快照 ID 时用 ID，旧快照按部位和名称关联。先筛可见记录，再限制条数。
        """

        target = str(item_name or "").strip()
        if not target:
            return []
        rows = self._conn.execute(
            "SELECT date, payload, weather, decided_by FROM outfits"
            " ORDER BY date DESC"
        )
        protected = self._protected_item_keys()
        hits: list[dict[str, Any]] = []
        for row in rows:
            try:
                payload = json.loads(row["payload"] or "{}")
            except (ValueError, TypeError):
                continue
            payload = self._mark_snapshot(payload, protected)
            outfit = payload.get("outfit") or {}
            found_slot = ""
            for entry_slot, value in outfit.items():
                if slot and entry_slot != slot:
                    continue
                entries = value if isinstance(value, list) else [value]
                for entry in entries:
                    if not isinstance(entry, dict) or (allow_entry and not allow_entry(entry_slot, entry)):
                        continue
                    ref = entry.get("item_id") or entry.get("id")
                    matches = ref == item_id if ref and item_id else str(entry.get("name") or "").strip() == target
                    if matches:
                        found_slot = entry_slot
                        break
                if found_slot:
                    break
            if found_slot:
                hits.append({
                    "date": str(row["date"]),
                    "slot": found_slot,
                    "weather": str(row["weather"] or ""),
                    "decided_by": str(row["decided_by"] or ""),
                    "reason": str(payload.get("reason") or ""),
                })
                if len(hits) >= limit:
                    break
        return hits

    def recent_names(self, limit: int = 40) -> list[str]:
        """最近穿过的单品名（喂给生成提示词，保持风格连续）。"""

        rows = self._conn.execute(
            "SELECT name FROM items ORDER BY last_worn DESC, wear_count DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [r["name"] for r in rows]

    # ────────── 淘汰 ──────────

    def trim_to(self, target: int, *, protect_given: bool = True) -> list[Item]:
        """超出容量时淘汰：穿得少 + 久没穿 的先丢。

        Returns:
            被淘汰的单品列表（用于日志与告知）。
        """

        total = self.item_count()
        if total <= target:
            return []

        rows = self._conn.execute("SELECT * FROM items").fetchall()
        candidates: list[tuple[float, sqlite3.Row]] = []
        for row in rows:
            if row["signature"]:
                continue
            if protect_given and row["source"] == "given":
                continue
            try:
                last = datetime.fromisoformat(row["last_worn"]).date()
                days = (date.today() - last).days
            except (ValueError, TypeError):
                days = 9999
            score = float(row["wear_count"]) * 3.0 - days * 0.1
            candidates.append((score, row))

        candidates.sort(key=lambda x: x[0])
        need = total - target
        removed: list[Item] = []
        for _, row in candidates[:need]:
            if self.delete_item(row["id"]):
                removed.append(self._row_to_item(row))
        return removed

    # ────────── 穿搭 ──────────

    @staticmethod
    def _privacy_key(slot: str, name: str) -> str:
        key = json.dumps([slot, name.strip()], ensure_ascii=False).encode("utf-8")
        return "privacy_item:" + hashlib.sha256(key).hexdigest()

    def _protected_item_keys(self) -> set[str]:
        """旧版快照不带来源和敏感标记。相同槽位、名称的任一库存行受限即保护。"""
        rows = self._conn.execute(
            "SELECT slot, name, source, is_discreet FROM items WHERE is_discreet != 0 OR source = 'given'"
        )
        keys = {self._privacy_key(r["slot"], r["name"]) for r in rows if is_sensitive_item(r["slot"], dict(r))}
        keys.update(row["key"] for row in self._conn.execute("SELECT key FROM meta WHERE key GLOB 'privacy_item:*'"))
        return keys

    @classmethod
    def _mark_snapshot(cls, payload: Any, protected: set[str]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            return {}
        if not isinstance(payload.get("outfit", {}), dict):
            return {**payload, "outfit": {}}
        if "outfit" not in payload:
            return payload
        if not protected:
            return payload
        outfit = {}
        for slot, value in payload["outfit"].items():
            marked = []
            for entry in value if isinstance(value, list) else [value]:
                if isinstance(entry, dict) and cls._privacy_key(slot, str(entry.get("name") or "")) in protected:
                    entry = {**entry, "is_discreet": True}
                marked.append(entry)
            outfit[slot] = marked if isinstance(value, list) else marked[0]
        return {**payload, "outfit": outfit}

    def get_outfit(self, day: str = "") -> Outfit | None:
        day = day or _today()
        row = self._conn.execute("SELECT * FROM outfits WHERE date = ?", (day,)).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(row["payload"])
        except ValueError:
            payload = {}
        payload = self._mark_snapshot(payload, self._protected_item_keys())
        return Outfit(date=row["date"], payload=payload, weather=row["weather"],
                      decided_by=row["decided_by"], created_at=row["created_at"])

    def clear_outfit(self, day: str = "") -> bool:
        """删除某天的穿搭记录，让下次读取时重新生成。

        用于「管理员改了干涉要求」这种场景：旧穿搭已不符合新要求，
        继续缓存着会让用户以为干涉没生效。
        """

        target = day or _today()
        with self._tx() as conn:
            cur = conn.execute("DELETE FROM outfits WHERE date = ?", (target,))
            return cur.rowcount > 0

    def save_outfit(self, *, day: str, payload: dict[str, Any], weather: str,
                    decided_by: str = "self") -> dict[str, Any]:
        payload = self._mark_snapshot(payload, self._protected_item_keys())
        with self._tx() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO outfits (date, payload, weather, decided_by, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (day, json.dumps(payload, ensure_ascii=False), weather, decided_by, _now()),
            )
        return payload

    def recent_outfits(self, limit: int = 7, *, since: str = "", through: str = "9999-12-31") -> list[Outfit]:
        rows = self._conn.execute(
            "SELECT * FROM outfits WHERE date BETWEEN ? AND ? ORDER BY date DESC LIMIT ?",
            (since, through, limit),
        ).fetchall()
        protected = self._protected_item_keys()
        out: list[Outfit] = []
        for row in rows:
            try:
                payload = json.loads(row["payload"])
            except ValueError:
                payload = {}
            payload = self._mark_snapshot(payload, protected)
            out.append(Outfit(date=row["date"], payload=payload, weather=row["weather"],
                              decided_by=row["decided_by"], created_at=row["created_at"]))
        return out

    # ────────── 干涉 ──────────

    def add_override(self, *, instruction: str, created_by: str,
                     scope: str = "global", target: str = "", days: int = 0,
                     strict: bool = False) -> int:
        """新增一条干涉。

        Args:
            strict: True = 硬约束（管理员下达，生成时强制校验）；
                    False = 软建议（只是提示词里的参考）。
        """

        expires = (datetime.now() + timedelta(days=days)).isoformat(timespec="seconds") if days > 0 else None
        with self._tx() as conn:
            _ensure_override_columns(conn)
            cur = conn.execute(
                "INSERT INTO overrides (scope, target, instruction, expires_at,"
                " created_by, created_at, strict)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (scope, target, instruction, expires, created_by, _now(), 1 if strict else 0),
            )
            return int(cur.lastrowid or 0)

    def active_overrides(self) -> list[str]:
        """当前生效的干涉指令（只要文本，供提示词用）。"""

        return [o["instruction"] for o in self.active_override_rows()]

    def active_override_rows(self) -> list[dict[str, Any]]:
        """当前生效的干涉（带 strict 标记）。"""

        now = _now()
        _ensure_override_columns(self._conn)
        rows = self._conn.execute(
            "SELECT instruction, expires_at, strict FROM overrides"
            " WHERE expires_at IS NULL OR expires_at > ? ORDER BY id DESC",
            (now,),
        ).fetchall()
        return [
            {
                "instruction": str(r["instruction"]),
                "strict": bool(r["strict"]),
            }
            for r in rows
        ]

    def strict_overrides(self) -> list[str]:
        """只返回**硬约束**级别的干涉，用于生成时强制校验。"""

        return [o["instruction"] for o in self.active_override_rows() if o["strict"]]

    @staticmethod
    def _desk_rule(row: sqlite3.Row) -> dict[str, Any]:
        rule = dict(row)
        rule["strict"] = bool(rule["strict"])
        rule["version"] = hashlib.sha256(json.dumps(rule, sort_keys=True).encode()).hexdigest()
        return rule

    def desk_rules(self) -> list[dict[str, Any]]:
        _ensure_override_columns(self._conn)
        rows = self._conn.execute(
            "SELECT id, instruction, strict, expires_at FROM overrides "
            "WHERE expires_at IS NULL OR expires_at > ? ORDER BY id DESC", (_now(),)
        )
        return [self._desk_rule(row) for row in rows]

    def change_rule(self, rule_id: int, expected: str, content: tuple[str, bool, str | None] | None) -> None:
        """Compare against what the operator saw and invalidate today's outfit in the same transaction."""
        _ensure_override_columns(self._conn)
        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if rule_id:
                row = conn.execute(
                    "SELECT id, instruction, strict, expires_at FROM overrides WHERE id=? "
                    "AND (expires_at IS NULL OR expires_at > ?)", (rule_id, _now())
                ).fetchone()
                if row is None or self._desk_rule(row)["version"] != expected:
                    raise ValueError("要求已变更或已失效，请刷新后再操作")
            if content is None:
                if rule_id < 1:
                    raise ValueError("请选择要删除的要求")
                conn.execute("DELETE FROM overrides WHERE id=?", (rule_id,))
            else:
                instruction, strict, until = content
                if until and until <= _now():
                    raise ValueError("截止时间须晚于当前时间")
                if rule_id:
                    if (row["instruction"], bool(row["strict"]), row["expires_at"]) == content:
                        return
                    conn.execute("UPDATE overrides SET instruction=?, strict=?, expires_at=? WHERE id=?",
                                 (instruction, int(strict), until, rule_id))
                else:
                    if conn.execute("SELECT id FROM overrides WHERE scope='global' AND target='' "
                                    "AND instruction=? AND strict=? AND expires_at IS ?",
                                    (instruction, int(strict), until)).fetchone():
                        return
                    conn.execute("INSERT INTO overrides(scope,target,instruction,strict,expires_at,created_by,created_at) "
                                 "VALUES('global','',?,?,?,'webui',?)", (instruction, int(strict), until, _now()))
            conn.execute("DELETE FROM outfits WHERE date=?", (_today(),))

    def desk_pending(self, hidden_slots: tuple[str, ...]) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT p.id,p.item_id,i.name AS item_name,p.created_at,i.slot "
            "FROM pending_discard p JOIN items i ON i.id=p.item_id ORDER BY p.id"
        )
        return [dict(row) for row in rows if row["slot"] not in hidden_slots]

    def decide_pending(self, request_id: int, approve: bool, hidden_slots: tuple[str, ...],
                       allow_item: Callable[[str, Any], bool] | None = None) -> dict[str, str]:
        """Recheck visibility and protection under the same write lock as the decision."""
        _ensure_item_columns(self._conn)
        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT p.item_id,i.slot,i.name,i.is_discreet,i.source,i.detail FROM pending_discard p JOIN items i "
                               "ON i.id=p.item_id WHERE p.id=?", (request_id,)).fetchone()
            if row is None or row["slot"] in hidden_slots or (allow_item and not allow_item(row["slot"], dict(row))):
                raise ValueError("申请不可用或已处理")
            if approve:
                locked = conn.execute("SELECT value FROM meta WHERE key='locked_ids'").fetchone()
                if locked and row["item_id"] in locked[0].split(","):
                    raise ValueError("这件单品已锁定，请先解锁")
                conn.execute("UPDATE items SET archived=1 WHERE id=?", (row["item_id"],))
            conn.execute("DELETE FROM pending_discard WHERE id=?", (request_id,))
            return {"item_id": row["item_id"], "item_name": row["name"]}

    def clear_overrides(self) -> int:
        with self._tx() as conn:
            cur = conn.execute("DELETE FROM overrides")
            return cur.rowcount

    # ────────── 待批准丢弃 ──────────

    def add_pending_discard(self, *, item_id: str, item_name: str, requested_by: str) -> int:
        with self._tx() as conn:
            exists = conn.execute(
                "SELECT id FROM pending_discard WHERE item_id = ?", (item_id,)
            ).fetchone()
            if exists:
                return int(exists["id"])
            cur = conn.execute(
                "INSERT INTO pending_discard (item_id, item_name, requested_by, created_at)"
                " VALUES (?, ?, ?, ?)",
                (item_id, item_name, requested_by, _now()),
            )
            return int(cur.lastrowid or 0)

    def list_pending(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM pending_discard ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def pop_pending(self, item_id: str = "") -> list[dict[str, Any]]:
        """取出并清空待批准项；指定 item_id 时只取那一项。"""

        if item_id:
            rows = self._conn.execute(
                "SELECT * FROM pending_discard WHERE item_id = ?", (item_id,)
            ).fetchall()
            items = [dict(r) for r in rows]
            with self._tx() as conn:
                conn.execute("DELETE FROM pending_discard WHERE item_id = ?", (item_id,))
            return items
        rows = self._conn.execute("SELECT * FROM pending_discard ORDER BY id").fetchall()
        items = [dict(r) for r in rows]
        with self._tx() as conn:
            conn.execute("DELETE FROM pending_discard")
        return items

    # ────────── meta ──────────

    def get_meta(self, key: str, default: str = "") -> str:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self._tx() as conn:
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))
