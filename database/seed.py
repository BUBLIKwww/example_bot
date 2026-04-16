import aiosqlite
from datetime import datetime, timezone

from database.connection import DB_PATH


async def seed_if_empty() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM services")
        if (await cur.fetchone())[0] > 0:
            return

        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        services = [
            (1, "Экспресс-стрижка", 30, "✂️", "Быстрая стрижка без мытья.", "haircut.jpg", 1),
            (2, "Окрашивание", 90, "🎨", "Сложное окрашивание и уход.", "coloring.jpg", 2),
            (3, "Маникюр", 45, "💅", "Классический маникюр.", "manicure.jpg", 3),
            (4, "Консультация", 60, "💬", "Подбор услуг и ухода.", "consultation.jpg", 4),
        ]
        for sid, name, dur, emoji, desc, photo, so in services:
            await db.execute(
                """
                INSERT INTO services (id, name, duration_minutes, emoji, description, photo_filename, active, sort_order)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (sid, name, dur, emoji, desc, photo, so),
            )

        masters = [(1, "Анна", 1), (2, "Мария", 2)]
        for mid, name, so in masters:
            await db.execute(
                "INSERT INTO masters (id, name, active, sort_order) VALUES (?, ?, 1, ?)",
                (mid, name, so),
            )

        for m in (1, 2):
            for s in (1, 2, 3, 4):
                await db.execute(
                    "INSERT OR IGNORE INTO master_services (master_id, service_id) VALUES (?, ?)",
                    (m, s),
                )

        # Расписание: пн–пт 9–18, сб 10–15; мастер 2: вт–сб 10–19, вс выходной
        # weekday: 0=Пн ... 6=Вс
        for wd in range(0, 5):
            await db.execute(
                """
                INSERT INTO master_schedules (master_id, weekday, work_start, work_end, active)
                VALUES (1, ?, '09:00', '18:00', 1)
                """,
                (wd,),
            )
            await db.execute(
                """
                INSERT INTO master_breaks (master_id, weekday, break_date, break_start, break_end, active)
                VALUES (1, ?, NULL, '13:00', '14:00', 1)
                """,
                (wd,),
            )
        await db.execute(
            """
            INSERT INTO master_schedules (master_id, weekday, work_start, work_end, active)
            VALUES (1, 5, '10:00', '15:00', 1)
            """
        )
        await db.execute(
            """
            INSERT INTO master_breaks (master_id, weekday, break_date, break_start, break_end, active)
            VALUES (1, 5, NULL, '13:00', '14:00', 1)
            """
        )

        for wd in range(1, 6):
            await db.execute(
                """
                INSERT INTO master_schedules (master_id, weekday, work_start, work_end, active)
                VALUES (2, ?, '10:00', '19:00', 1)
                """,
                (wd,),
            )
            await db.execute(
                """
                INSERT INTO master_breaks (master_id, weekday, break_date, break_start, break_end, active)
                VALUES (2, ?, NULL, '14:00', '15:00', 1)
                """,
                (wd,),
            )

        await db.commit()
