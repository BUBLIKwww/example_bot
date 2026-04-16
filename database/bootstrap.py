import logging
import shutil
from datetime import datetime

import aiosqlite

from database.connection import DB_PATH
from database.legacy import import_legacy_rows, rename_flat_bookings_to_legacy_if_needed
from database.schema import SCHEMA_SQL
from database.seed import seed_if_empty

log = logging.getLogger(__name__)

REQUIRED_TABLES = (
    "clients",
    "masters",
    "services",
    "master_services",
    "master_schedules",
    "master_breaks",
    "bookings",
    "booking_history",
)


def _backup_db() -> None:
    if not DB_PATH.exists():
        return
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = DB_PATH.with_name(f"bookings_backup_{ts}.db")
    shutil.copy2(DB_PATH, dest)
    log.info("Backup created: %s", dest)


async def apply_schema() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(SCHEMA_SQL)
        await db.commit()


async def _smoke_check() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
        existing = {row[0] for row in await cur.fetchall()}

    missing = [t for t in REQUIRED_TABLES if t not in existing]
    if missing:
        raise RuntimeError(
            f"Smoke-check failed: missing tables: {', '.join(missing)}"
        )

    async with aiosqlite.connect(DB_PATH) as db:
        for table in REQUIRED_TABLES:
            try:
                await db.execute(f"SELECT 1 FROM [{table}] LIMIT 1")
            except Exception as exc:
                raise RuntimeError(
                    f"Smoke-check failed: table '{table}' exists but is not readable: {exc}"
                ) from exc

    log.info("Smoke-check OK, %d tables verified", len(REQUIRED_TABLES))


async def _migrate_columns() -> None:
    """Idempotent ADD COLUMN migrations (safe to re-run)."""
    alter_statements = [
        "ALTER TABLE no_show_stats ADD COLUMN no_show_count INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE no_show_stats ADD COLUMN cancelled_late_count INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE blacklist ADD COLUMN removed_at TEXT",
        "ALTER TABLE clients ADD COLUMN birth_date TEXT",
        # waitlist — stage 4.1
        "ALTER TABLE waitlist ADD COLUMN telegram_user_id INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE waitlist ADD COLUMN desired_date TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE waitlist ADD COLUMN offered_start_time TEXT",
        "ALTER TABLE waitlist ADD COLUMN offered_end_time TEXT",
        "ALTER TABLE waitlist ADD COLUMN offered_at TEXT",
        "ALTER TABLE waitlist ADD COLUMN expires_at TEXT",
        "ALTER TABLE waitlist ADD COLUMN accepted_at TEXT",
        "ALTER TABLE waitlist ADD COLUMN cancelled_at TEXT",
    ]
    async with aiosqlite.connect(DB_PATH) as db:
        for stmt in alter_statements:
            try:
                await db.execute(stmt)
            except Exception:
                pass
        await db.commit()


async def _migrate_waitlist_data() -> None:
    """Copy preferred_date → desired_date for rows migrated from old schema."""
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            await db.execute(
                """UPDATE waitlist
                   SET desired_date = preferred_date
                   WHERE (desired_date IS NULL OR desired_date = '')
                     AND preferred_date IS NOT NULL AND preferred_date != ''"""
            )
            await db.commit()
        except Exception:
            pass


async def _create_post_migrate_indexes() -> None:
    """Indexes that depend on columns added by _migrate_columns."""
    stmts = [
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_waitlist_unique_active
           ON waitlist (client_id, service_id, master_id, desired_date)
           WHERE status IN ('active', 'offered')""",
    ]
    async with aiosqlite.connect(DB_PATH) as db:
        for stmt in stmts:
            try:
                await db.execute(stmt)
            except Exception:
                pass
        await db.commit()


async def _migrate_booking_slot_index() -> None:
    """Recreate the slot uniqueness index to include awaiting_payment."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name='idx_bookings_master_slot_active'"
        )
        row = await cur.fetchone()
        if row and "awaiting_payment" not in (row[0] or ""):
            await db.execute("DROP INDEX IF EXISTS idx_bookings_master_slot_active")
            await db.execute(
                """CREATE UNIQUE INDEX idx_bookings_master_slot_active
                   ON bookings (master_id, booking_date, start_time)
                   WHERE status IN ('awaiting_payment', 'pending_confirmation', 'confirmed')"""
            )
            await db.commit()
            log.info("Recreated idx_bookings_master_slot_active with awaiting_payment")


async def _migrate_packages() -> None:
    """Add-only migrations for packages stage 4.3."""
    alter_statements = [
        "ALTER TABLE packages ADD COLUMN created_at TEXT",
        "ALTER TABLE package_usages ADD COLUMN client_package_id INTEGER REFERENCES client_packages(id) ON DELETE CASCADE",
        "ALTER TABLE package_usages ADD COLUMN service_id INTEGER REFERENCES services(id) ON DELETE SET NULL",
    ]
    async with aiosqlite.connect(DB_PATH) as db:
        for stmt in alter_statements:
            try:
                await db.execute(stmt)
            except Exception:
                pass
        await db.commit()


async def _migrate_loyalty() -> None:
    """Add balance_after to loyalty_transactions (nullable for legacy rows)."""
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            await db.execute(
                "ALTER TABLE loyalty_transactions ADD COLUMN balance_after INTEGER",
            )
            await db.commit()
        except Exception:
            pass


async def init_db() -> None:
    had_legacy = await rename_flat_bookings_to_legacy_if_needed()

    if had_legacy:
        _backup_db()

    await apply_schema()          # 1. CREATE TABLE IF NOT EXISTS (no new-column indexes)
    await _migrate_columns()      # 2. ADD COLUMN for old tables
    await _migrate_waitlist_data()  # 3. preferred_date → desired_date
    await _create_post_migrate_indexes()  # 4. indexes that need new columns
    await _migrate_booking_slot_index()   # 5. add awaiting_payment to slot uniqueness
    await _migrate_packages()             # 6. packages stage 4.3 columns
    await _migrate_loyalty()              # 7. loyalty balance_after (nullable)
    await seed_if_empty()

    if had_legacy:
        try:
            await import_legacy_rows()
        except Exception as exc:
            log.error("Legacy migration failed: %s", exc, exc_info=True)
            raise RuntimeError(
                f"Legacy migration failed (backup saved near {DB_PATH}): {exc}"
            ) from exc

    await _smoke_check()
