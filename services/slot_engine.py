from datetime import date, datetime

from config import MIN_BOOKING_LEAD_MINUTES, SLOT_STEP_MINUTES
from database.repositories.bookings import list_active_intervals
from database.repositories.schedules import list_breaks_for_date, list_work_windows


def _time_to_minutes(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _minutes_to_time(m: int) -> str:
    m = m % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def _intervals_overlap(a0: int, a1: int, b0: int, b1: int) -> bool:
    return max(a0, b0) < min(a1, b1)


async def generate_available_slots(
    master_id: int,
    on_date: date,
    duration_minutes: int,
    exclude_booking_id: int | None = None,
) -> list[str]:
    """
    Свободные старты слотов (HH:MM) с шагом SLOT_STEP_MINUTES,
    без пересечений с перерывами и существующими записями.
    Для сегодняшней даты слоты в прошлом отбрасываются.
    """
    wd = on_date.weekday()
    windows = await list_work_windows(master_id, wd)
    if not windows:
        return []

    breaks_raw = await list_breaks_for_date(master_id, on_date)
    busy_breaks = [(_time_to_minutes(b["break_start"]), _time_to_minutes(b["break_end"])) for b in breaks_raw]

    date_str = on_date.isoformat()
    existing = await list_active_intervals(master_id, date_str, exclude_booking_id)
    busy_bookings = [(_time_to_minutes(s), _time_to_minutes(e)) for s, e in existing]

    busy = busy_breaks + busy_bookings
    step = SLOT_STEP_MINUTES

    now = datetime.now()
    is_today = on_date == now.date()
    now_minutes = now.hour * 60 + now.minute + MIN_BOOKING_LEAD_MINUTES if is_today else -1

    slots: list[str] = []

    for w_start, w_end in windows:
        ws, we = _time_to_minutes(w_start), _time_to_minutes(w_end)
        t = ws
        while t + duration_minutes <= we:
            te = t + duration_minutes
            if is_today and t <= now_minutes:
                t += step
                continue
            ok = True
            for b0, b1 in busy:
                if _intervals_overlap(t, te, b0, b1):
                    ok = False
                    break
            if ok:
                slots.append(_minutes_to_time(t))
            t += step

    return slots
