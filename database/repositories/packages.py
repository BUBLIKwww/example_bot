import aiosqlite
from datetime import datetime, timezone
from typing import Any

from database.connection import DB_PATH
from domain.enums import ClientPackageStatus


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _today_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d")


# ── package templates ────────────────────────────────────────


async def list_all_templates() -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM packages ORDER BY active DESC, id"
        )
        return [dict(r) for r in await cur.fetchall()]


async def list_active_templates() -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM packages WHERE active = 1 ORDER BY id"
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_template(package_id: int) -> dict[str, Any] | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM packages WHERE id = ?", (package_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def create_template(
    name: str, sessions_total: int, valid_days: int | None = None,
) -> int:
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO packages (name, sessions_total, valid_days, active, created_at) "
            "VALUES (?, ?, ?, 1, ?)",
            (name, sessions_total, valid_days, now),
        )
        await db.commit()
        cur = await db.execute("SELECT last_insert_rowid()")
        return (await cur.fetchone())[0]


async def update_template_name(package_id: int, name: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE packages SET name = ? WHERE id = ?", (name, package_id),
        )
        await db.commit()


async def update_template_total_uses(package_id: int, total: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE packages SET sessions_total = ? WHERE id = ?", (total, package_id),
        )
        await db.commit()


async def set_template_active(package_id: int, active: bool) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE packages SET active = ? WHERE id = ?", (int(active), package_id),
        )
        await db.commit()


async def template_name_exists(name: str, exclude_id: int | None = None) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        if exclude_id:
            cur = await db.execute(
                "SELECT 1 FROM packages WHERE name = ? AND id != ? LIMIT 1",
                (name, exclude_id),
            )
        else:
            cur = await db.execute(
                "SELECT 1 FROM packages WHERE name = ? LIMIT 1", (name,),
            )
        return await cur.fetchone() is not None


# ── package ↔ services (template) ────────────────────────────


async def list_service_ids_for_package(package_id: int) -> set[int]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT service_id FROM package_services WHERE package_id = ?",
            (package_id,),
        )
        return {r[0] for r in await cur.fetchall()}


async def toggle_package_service(
    package_id: int, service_id: int, currently_assigned: bool,
) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        if currently_assigned:
            await db.execute(
                "DELETE FROM package_services WHERE package_id = ? AND service_id = ?",
                (package_id, service_id),
            )
        else:
            await db.execute(
                "INSERT OR IGNORE INTO package_services (package_id, service_id) VALUES (?, ?)",
                (package_id, service_id),
            )
        await db.commit()


# ── client packages ──────────────────────────────────────────


async def issue_to_client(
    client_id: int,
    package_id: int,
    total_uses: int,
    expires_at: str | None = None,
) -> int:
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO client_packages
               (client_id, package_id, remaining_uses, status, issued_at, expires_at)
               VALUES (?, ?, ?, 'active', ?, ?)""",
            (client_id, package_id, total_uses, now, expires_at),
        )
        await db.commit()
        cur = await db.execute("SELECT last_insert_rowid()")
        cp_id = (await cur.fetchone())[0]

        # snapshot services from template
        cur2 = await db.execute(
            "SELECT service_id FROM package_services WHERE package_id = ?",
            (package_id,),
        )
        svc_rows = await cur2.fetchall()
        for row in svc_rows:
            await db.execute(
                "INSERT INTO client_package_services (client_package_id, service_id) VALUES (?, ?)",
                (cp_id, row[0]),
            )
        await db.commit()
        return cp_id


async def list_client_packages(client_id: int) -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """SELECT cp.*, p.name AS package_name, p.sessions_total
               FROM client_packages cp
               JOIN packages p ON p.id = cp.package_id
               WHERE cp.client_id = ?
               ORDER BY
                   CASE cp.status
                       WHEN 'active' THEN 0
                       WHEN 'exhausted' THEN 1
                       WHEN 'expired' THEN 2
                       WHEN 'cancelled' THEN 3
                   END,
                   cp.issued_at DESC""",
            (client_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_client_package(cp_id: int) -> dict[str, Any] | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """SELECT cp.*, p.name AS package_name, p.sessions_total
               FROM client_packages cp
               JOIN packages p ON p.id = cp.package_id
               WHERE cp.id = ?""",
            (cp_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def list_client_package_service_ids(cp_id: int) -> set[int]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT service_id FROM client_package_services WHERE client_package_id = ?",
            (cp_id,),
        )
        return {r[0] for r in await cur.fetchall()}


async def count_active_client_packages(client_id: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM client_packages WHERE client_id = ? AND status = 'active'",
            (client_id,),
        )
        return (await cur.fetchone())[0]


async def expire_if_needed(cp_id: int) -> bool:
    """Check expiry on-the-fly. Returns True if status changed to expired."""
    today = _today_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """UPDATE client_packages
               SET status = 'expired'
               WHERE id = ? AND status = 'active'
                 AND expires_at IS NOT NULL AND expires_at < ?""",
            (cp_id, today),
        )
        await db.commit()
        return cur.rowcount > 0


async def use_package(cp_id: int, service_id: int | None = None) -> tuple[bool, str]:
    """Atomic: check→decrement→log→maybe exhaust. Returns (ok, message)."""
    now = _now_utc()
    today = _today_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT * FROM client_packages WHERE id = ?", (cp_id,),
        )
        row = await cur.fetchone()
        if not row:
            return False, "Пакет не найден"

        cols = [d[0] for d in cur.description]
        cp = dict(zip(cols, row))

        if cp["status"] != ClientPackageStatus.ACTIVE.value:
            return False, f"Пакет в статусе «{cp['status']}»"

        if cp["expires_at"] and cp["expires_at"] < today:
            await db.execute(
                "UPDATE client_packages SET status = 'expired' WHERE id = ?",
                (cp_id,),
            )
            await db.commit()
            return False, "Срок действия пакета истёк"

        if cp["remaining_uses"] <= 0:
            return False, "Использования исчерпаны"

        new_remaining = cp["remaining_uses"] - 1
        new_status = "exhausted" if new_remaining == 0 else "active"

        upd = await db.execute(
            """UPDATE client_packages
               SET remaining_uses = ?, status = ?
               WHERE id = ? AND remaining_uses = ? AND status = 'active'""",
            (new_remaining, new_status, cp_id, cp["remaining_uses"]),
        )
        if upd.rowcount == 0:
            await db.commit()
            return False, "Повторное нажатие или пакет уже изменён"

        await db.execute(
            """INSERT INTO package_usages
               (package_id, client_id, client_package_id, service_id, used_at)
               VALUES (?, ?, ?, ?, ?)""",
            (cp["package_id"], cp["client_id"], cp_id, service_id, now),
        )
        await db.commit()

        if new_status == "exhausted":
            return True, f"Списано. Пакет исчерпан (0/{cp['remaining_uses'] + new_remaining})"
        return True, f"Списано. Осталось: {new_remaining}"


async def cancel_client_package(cp_id: int) -> bool:
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """UPDATE client_packages
               SET status = 'cancelled', cancelled_at = ?
               WHERE id = ? AND status = 'active'""",
            (now, cp_id),
        )
        await db.commit()
        return cur.rowcount > 0
