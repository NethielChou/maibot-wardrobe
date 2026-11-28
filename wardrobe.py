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

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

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
    created_at   TEXT NOT NULL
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
    created_at   TEXT NOT NULL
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
        return Item(
            id=row["id"], name=row["name"], slot=row["slot"], color=row["color"],
            detail=row["detail"], first_worn=row["first_worn"], last_worn=row["last_worn"],
            wear_count=row["wear_count"], signature=row["signature"],
            source=row["source"], is_discreet=row["is_discreet"], created_at=row["created_at"],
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
    ) -> None:
        """穿了一件：没有就新建，有就更新穿着次数与日期。"""

        now = _now()
        today = _today()
        with self._tx() as conn:
            row = conn.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO items (id, name, slot, color, detail, first_worn, last_worn,"
                    " wear_count, signature, source, is_discreet, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?, ?)",
                    (item_id, name, slot, color, detail, today, today,
                     source, 1 if is_discreet else 0, now),
                )
            else:
                conn.execute(
                    "UPDATE items SET last_worn = ?, wear_count = wear_count + 1,"
                    " name = ?, color = ?, detail = CASE WHEN ? <> '' THEN ? ELSE detail END"
                    " WHERE id = ?",
                    (today, name, color, detail, detail, item_id),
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
            cur = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
            return cur.rowcount > 0

    def mark_signature(self, item_id: str, flag: bool = True) -> None:
        with self._tx() as conn:
            conn.execute("UPDATE items SET signature = ? WHERE id = ?",
                         (1 if flag else 0, item_id))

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

    def get_outfit(self, day: str = "") -> Outfit | None:
        day = day or _today()
        row = self._conn.execute("SELECT * FROM outfits WHERE date = ?", (day,)).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(row["payload"])
        except ValueError:
            payload = {}
        return Outfit(date=row["date"], payload=payload, weather=row["weather"],
                      decided_by=row["decided_by"], created_at=row["created_at"])

    def save_outfit(self, *, day: str, payload: dict[str, Any], weather: str,
                    decided_by: str = "self") -> None:
        with self._tx() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO outfits (date, payload, weather, decided_by, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (day, json.dumps(payload, ensure_ascii=False), weather, decided_by, _now()),
            )

    def recent_outfits(self, limit: int = 7) -> list[Outfit]:
        rows = self._conn.execute(
            "SELECT * FROM outfits ORDER BY date DESC LIMIT ?", (limit,)
        ).fetchall()
        out: list[Outfit] = []
        for row in rows:
            try:
                payload = json.loads(row["payload"])
            except ValueError:
                payload = {}
            out.append(Outfit(date=row["date"], payload=payload, weather=row["weather"],
                              decided_by=row["decided_by"], created_at=row["created_at"]))
        return out

    # ────────── 干涉 ──────────

    def add_override(self, *, instruction: str, created_by: str,
                     scope: str = "global", target: str = "", days: int = 0) -> int:
        expires = (datetime.now() + timedelta(days=days)).isoformat(timespec="seconds") if days > 0 else None
        with self._tx() as conn:
            cur = conn.execute(
                "INSERT INTO overrides (scope, target, instruction, expires_at, created_by, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (scope, target, instruction, expires, created_by, _now()),
            )
            return int(cur.lastrowid or 0)

    def active_overrides(self) -> list[str]:
        """当前生效的干涉指令。"""

        now = _now()
        rows = self._conn.execute(
            "SELECT instruction, expires_at FROM overrides WHERE expires_at IS NULL OR expires_at > ?"
            " ORDER BY id DESC",
            (now,),
        ).fetchall()
        return [r["instruction"] for r in rows]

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