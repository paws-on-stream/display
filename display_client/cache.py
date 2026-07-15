import sqlite3
from collections.abc import Iterable
from pathlib import Path

from display_client.types import DisplayMessage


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

    def clear_messages(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM cached_messages")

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
