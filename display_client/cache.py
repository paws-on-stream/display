import sqlite3
import time
from collections.abc import Iterable
from pathlib import Path

from display_client.models import DisplayMessage


class MessageCache:
    def __init__(self, db_path: Path, max_items: int = 50):
        self.db_path = db_path
        self.max_items = max_items
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cached_messages (
                    message_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    content TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    media_url TEXT NOT NULL,
                    sticker_emoji TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    displayed INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_display_acks (
                    message_id TEXT PRIMARY KEY,
                    duration_actual INTEGER NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt_at REAL NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            columns = {
                row[1]
                for row in conn.execute(
                    "PRAGMA table_info(pending_display_acks)"
                ).fetchall()
            }
            if "next_attempt_at" not in columns:
                conn.execute(
                    """
                    ALTER TABLE pending_display_acks
                    ADD COLUMN next_attempt_at REAL NOT NULL DEFAULT 0
                    """
                )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt_at REAL NOT NULL DEFAULT 0
                )
                """
            )

    def upsert_messages(self, messages: Iterable[DisplayMessage]) -> None:
        with self._connect() as conn:
            for msg in messages:
                conn.execute(
                    """
                    INSERT INTO cached_messages (
                        message_id, display_name, content, media_type, media_url,
                        sticker_emoji, created_at, displayed
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                    ON CONFLICT(message_id) DO UPDATE SET
                        display_name=excluded.display_name,
                        content=excluded.content,
                        media_type=excluded.media_type,
                        media_url=excluded.media_url,
                        sticker_emoji=excluded.sticker_emoji,
                        created_at=excluded.created_at
                    """,
                    (
                        msg.message_id,
                        msg.display_name,
                        msg.content,
                        msg.media_type,
                        msg.media_url,
                        msg.sticker_emoji,
                        msg.created_at.isoformat(),
                    ),
                )
            self._trim(conn)

    def get_recent(self, limit: int = 50) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT message_id, display_name, content, media_type, media_url,
                       sticker_emoji, created_at, displayed
                FROM cached_messages
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            {
                "id": row[0],
                "display_name": row[1],
                "content": row[2],
                "media_type": row[3],
                "media_url": row[4],
                "sticker_emoji": row[5],
                "created_at": row[6],
                "displayed": bool(row[7]),
            }
            for row in rows
        ]

    def mark_displayed(self, message_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE cached_messages SET displayed=1 WHERE message_id=?",
                (message_id,),
            )
            conn.execute(
                "DELETE FROM pending_display_acks WHERE message_id=?",
                (message_id,),
            )

    def queue_display_ack(self, message_id: str, duration_actual: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO pending_display_acks (message_id, duration_actual)
                VALUES (?, ?)
                ON CONFLICT(message_id) DO UPDATE SET
                    duration_actual=excluded.duration_actual
                """,
                (message_id, max(0, int(duration_actual))),
            )

    def get_pending_display_acks(self, limit: int = 20) -> list[tuple[str, int]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT message_id, duration_actual
                FROM pending_display_acks
                WHERE next_attempt_at <= ?
                ORDER BY created_at, message_id
                LIMIT ?
                """,
                (time.time(), max(1, limit)),
            ).fetchall()
        return [(str(row[0]), int(row[1])) for row in rows]

    def record_display_ack_failure(self, message_id: str) -> None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT attempts FROM pending_display_acks WHERE message_id=?",
                (message_id,),
            ).fetchone()
            attempts = int(row[0]) + 1 if row else 1
            delay = min(60, 2 ** min(attempts, 5))
            conn.execute(
                """
                UPDATE pending_display_acks
                SET attempts=?, next_attempt_at=?
                WHERE message_id=?
                """,
                (attempts, time.time() + delay, message_id),
            )

    def clear_messages(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM cached_messages")
            conn.execute("DELETE FROM pending_display_acks")

    def queue_event(self, event_type: str, occurred_at: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO pending_events (event_type, occurred_at) VALUES (?, ?)",
                (event_type, occurred_at),
            )

    def get_pending_events(self, limit: int = 10) -> list[tuple[int, str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, event_type, occurred_at
                FROM pending_events
                WHERE next_attempt_at <= ?
                ORDER BY id
                LIMIT ?
                """,
                (time.time(), max(1, limit)),
            ).fetchall()
        return [(int(row[0]), str(row[1]), str(row[2])) for row in rows]

    def mark_event_sent(self, event_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM pending_events WHERE id=?", (event_id,))

    def record_event_failure(self, event_id: int) -> None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT attempts FROM pending_events WHERE id=?",
                (event_id,),
            ).fetchone()
            attempts = int(row[0]) + 1 if row else 1
            delay = min(60, 2 ** min(attempts, 5))
            conn.execute(
                """
                UPDATE pending_events
                SET attempts=?, next_attempt_at=?
                WHERE id=?
                """,
                (attempts, time.time() + delay, event_id),
            )

    def set_state(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO state (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (key, value),
            )

    def get_state(self, key: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM state WHERE key=?",
                (key,),
            ).fetchone()
        return row[0] if row else None

    def _trim(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            DELETE FROM cached_messages
            WHERE message_id NOT IN (
                SELECT message_id FROM cached_messages
                ORDER BY created_at DESC
                LIMIT ?
            )
            """,
            (self.max_items,),
        )


class MediaCache:
    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def clear(self) -> None:
        for file_path in self.base_dir.glob("*"):
            if file_path.is_file():
                file_path.unlink(missing_ok=True)
