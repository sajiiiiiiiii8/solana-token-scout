"""SQLite price alerts, one row per chat and mint."""

import os
import sqlite3
from datetime import datetime, timezone

from bot.models import Watch


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class WatchStore:
    def __init__(self, path: str):
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        try:
            self._conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS watches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                mint TEXT NOT NULL,
                threshold_pct REAL NOT NULL,
                anchor_price REAL,
                symbol TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_alerted_at TEXT,
                mode TEXT NOT NULL DEFAULT 'percent',
                direction TEXT,
                target_price REAL,
                status TEXT NOT NULL DEFAULT 'active',
                UNIQUE (chat_id, mint)
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_state (
                chat_id INTEGER PRIMARY KEY,
                pending_kind TEXT,
                pending_payload TEXT,
                message_id INTEGER,
                updated_at TEXT NOT NULL
            )
            """
        )
        self._migrate()
        self._conn.commit()

    def _migrate(self) -> None:
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(watches)")}
        alters = {
            "mode": "ALTER TABLE watches ADD COLUMN mode TEXT NOT NULL DEFAULT 'percent'",
            "direction": "ALTER TABLE watches ADD COLUMN direction TEXT",
            "target_price": "ALTER TABLE watches ADD COLUMN target_price REAL",
            "status": "ALTER TABLE watches ADD COLUMN status TEXT NOT NULL DEFAULT 'active'",
        }
        for name, sql in alters.items():
            if name not in columns:
                self._conn.execute(sql)

    def close(self) -> None:
        self._conn.close()

    def upsert(
        self,
        chat_id: int,
        mint: str,
        threshold: float,
        symbol: str | None,
        anchor: float | None,
    ) -> Watch:
        now = _now()
        self._conn.execute(
            """
            INSERT INTO watches (
                chat_id, mint, threshold_pct, anchor_price, symbol, created_at, updated_at, last_alerted_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
            ON CONFLICT(chat_id, mint) DO UPDATE SET
                threshold_pct = excluded.threshold_pct,
                anchor_price = excluded.anchor_price,
                symbol = COALESCE(excluded.symbol, watches.symbol),
                updated_at = excluded.updated_at,
                last_alerted_at = NULL
            """,
            (chat_id, mint, threshold, anchor, symbol, now, now),
        )
        self._conn.commit()
        row = self.get(chat_id, mint)
        if row is None:
            raise RuntimeError("watch was not stored")
        return row

    def get(self, chat_id: int, mint: str) -> Watch | None:
        cursor = self._conn.execute(
            "SELECT * FROM watches WHERE chat_id = ? AND mint = ?",
            (chat_id, mint),
        )
        row = cursor.fetchone()
        return _watch(row) if row else None

    def delete(self, chat_id: int, mint: str) -> bool:
        cursor = self._conn.execute(
            "DELETE FROM watches WHERE chat_id = ? AND mint = ?",
            (chat_id, mint),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def delete_id(self, chat_id: int, watch_id: int) -> bool:
        cursor = self._conn.execute(
            "DELETE FROM watches WHERE chat_id = ? AND id = ?",
            (chat_id, watch_id),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def delete_chat(self, chat_id: int) -> None:
        self._conn.execute("DELETE FROM watches WHERE chat_id = ?", (chat_id,))
        self._conn.commit()

    def list_for_chat(self, chat_id: int) -> list[Watch]:
        cursor = self._conn.execute(
            "SELECT * FROM watches WHERE chat_id = ? ORDER BY created_at, id",
            (chat_id,),
        )
        return [_watch(row) for row in cursor.fetchall()]

    def all_watches(self) -> list[Watch]:
        cursor = self._conn.execute("SELECT * FROM watches ORDER BY id")
        return [_watch(row) for row in cursor.fetchall()]

    def set_anchor(self, watch_id: int, price: float) -> None:
        self._conn.execute(
            "UPDATE watches SET anchor_price = ?, updated_at = ? WHERE id = ?",
            (price, _now(), watch_id),
        )
        self._conn.commit()

    def count_active(self, chat_id: int) -> int:
        cursor = self._conn.execute(
            "SELECT COUNT(*) FROM watches WHERE chat_id = ? AND status = 'active'",
            (chat_id,),
        )
        return int(cursor.fetchone()[0])

    def add_target(
        self,
        chat_id: int,
        mint: str,
        symbol: str | None,
        direction: str,
        target_price: float,
    ) -> Watch:
        now = _now()
        existing = self.get(chat_id, mint)
        if existing is None:
            self._conn.execute(
                """
                INSERT INTO watches (
                    chat_id, mint, threshold_pct, anchor_price, symbol, created_at, updated_at,
                    last_alerted_at, mode, direction, target_price, status
                ) VALUES (?, ?, 0, NULL, ?, ?, ?, NULL, 'target', ?, ?, 'active')
                """,
                (chat_id, mint, symbol, now, now, direction, target_price),
            )
        else:
            self._conn.execute(
                """
                UPDATE watches
                SET symbol = COALESCE(?, symbol), updated_at = ?, mode = 'target',
                    direction = ?, target_price = ?, status = 'active', last_alerted_at = NULL,
                    anchor_price = NULL
                WHERE chat_id = ? AND mint = ?
                """,
                (symbol, now, direction, target_price, chat_id, mint),
            )
        self._conn.commit()
        row = self.get(chat_id, mint)
        if row is None:
            raise RuntimeError("target alert was not stored")
        return row

    def mark_triggered(self, watch_id: int) -> None:
        now = _now()
        self._conn.execute(
            """
            UPDATE watches
            SET status = 'triggered', last_alerted_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (now, now, watch_id),
        )
        self._conn.commit()

    def save_chat_state(self, chat_id: int, kind: str, message_id: int | None, payload: str) -> None:
        self._conn.execute(
            """
            INSERT INTO chat_state (chat_id, pending_kind, pending_payload, message_id, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                pending_kind = excluded.pending_kind,
                pending_payload = excluded.pending_payload,
                message_id = excluded.message_id,
                updated_at = excluded.updated_at
            """,
            (chat_id, kind, payload, message_id, _now()),
        )
        self._conn.commit()

    def take_chat_state(self, chat_id: int) -> tuple[str, int | None, str] | None:
        cursor = self._conn.execute(
            "SELECT pending_kind, message_id, pending_payload FROM chat_state WHERE chat_id = ?",
            (chat_id,),
        )
        row = cursor.fetchone()
        if row is None or not row["pending_kind"]:
            return None
        self._conn.execute("DELETE FROM chat_state WHERE chat_id = ?", (chat_id,))
        self._conn.commit()
        return row["pending_kind"], row["message_id"], row["pending_payload"] or ""

    def mark_alert(self, watch_id: int, price: float) -> None:
        now = _now()
        self._conn.execute(
            """
            UPDATE watches
            SET anchor_price = ?, last_alerted_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (price, now, now, watch_id),
        )
        self._conn.commit()


def _watch(row: sqlite3.Row) -> Watch:
    return Watch(
        id=row["id"],
        chat_id=row["chat_id"],
        mint=row["mint"],
        threshold_pct=row["threshold_pct"],
        anchor_price=row["anchor_price"],
        symbol=row["symbol"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        last_alerted_at=row["last_alerted_at"],
        mode=row["mode"] if "mode" in row.keys() else "percent",
        direction=row["direction"] if "direction" in row.keys() else None,
        target_price=row["target_price"] if "target_price" in row.keys() else None,
        status=row["status"] if "status" in row.keys() else "active",
    )
