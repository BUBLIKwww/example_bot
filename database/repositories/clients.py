import aiosqlite
from datetime import datetime, timezone

from database.connection import DB_PATH

_CLIENT_COLS = (
    "id, telegram_user_id, username, full_name, "
    "phone, birth_date, notes"
)

_EDITABLE_FIELDS = {"full_name", "phone", "birth_date", "notes"}


async def upsert_client(
    telegram_user_id: int,
    username: str | None,
    full_name: str | None,
) -> int:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT id, full_name FROM clients WHERE telegram_user_id = ?",
            (telegram_user_id,),
        )
        row = await cur.fetchone()
        if row:
            existing_name = row[1]
            new_name = existing_name if existing_name else full_name
            await db.execute(
                """
                UPDATE clients SET username = ?, full_name = ?, updated_at = ?
                WHERE id = ?
                """,
                (username, new_name, now, row[0]),
            )
            await db.commit()
            return row[0]
        await db.execute(
            """
            INSERT INTO clients (telegram_user_id, username, full_name, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (telegram_user_id, username, full_name, now, now),
        )
        await db.commit()
        cur = await db.execute("SELECT last_insert_rowid()")
        return (await cur.fetchone())[0]


async def get_client_by_telegram_id(telegram_user_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"SELECT {_CLIENT_COLS} FROM clients WHERE telegram_user_id = ?",
            (telegram_user_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_client_by_id(client_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"SELECT {_CLIENT_COLS} FROM clients WHERE id = ?",
            (client_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def update_client_field(client_id: int, field: str, value: str | None) -> bool:
    if field not in _EDITABLE_FIELDS:
        return False
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            f"UPDATE clients SET [{field}] = ?, updated_at = ? WHERE id = ?",
            (value, now, client_id),
        )
        await db.commit()
        return cur.rowcount > 0
