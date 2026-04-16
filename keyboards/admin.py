from datetime import date, timedelta

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from services.timeutil import fmt_date_compact

WEEKDAY_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
WEEKDAY_FULL = [
    "Понедельник", "Вторник", "Среда", "Четверг",
    "Пятница", "Суббота", "Воскресенье",
]


def admin_main_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="📅 Записи", callback_data="adm:bookings"))
    b.row(InlineKeyboardButton(text="👩‍💼 Мастера", callback_data="adm:masters"))
    b.row(InlineKeyboardButton(text="💆 Услуги", callback_data="adm:services"))
    b.row(InlineKeyboardButton(text="🚫 Blacklist", callback_data="adm:bl"))
    b.row(InlineKeyboardButton(text="⚠️ No-show", callback_data="adm:noshow"))
    b.row(InlineKeyboardButton(text="🎟 Пакеты", callback_data="adm:packages"))
    b.row(InlineKeyboardButton(text="📊 Статистика", callback_data="adm:stats"))
    b.row(InlineKeyboardButton(text="↩️ Выйти", callback_data="adm:exit"))
    return b.as_markup()


def admin_back_kb(target: str = "adm:menu") -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data=target))
    return b.as_markup()


# ---- bookings: mode selector ----


def admin_bookings_mode_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="📅 По дням", callback_data="adm:bk_dates"))
    b.row(InlineKeyboardButton(text="📋 По периоду", callback_data="adm:bk_range"))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:menu"))
    return b.as_markup()


# ---- bookings: busy dates ----


def admin_busy_dates_kb(busy_dates: list[dict]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for entry in busy_dates:
        day = date.fromisoformat(entry["booking_date"])
        label = f"{fmt_date_compact(day)} — {entry['cnt']}"
        b.row(InlineKeyboardButton(
            text=label, callback_data=f"adm:dt:{entry['booking_date']}.0.a",
        ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:bookings"))
    return b.as_markup()


# ---- bookings: range picker ----


def admin_range_picker_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for days in (7, 14, 28):
        b.row(InlineKeyboardButton(
            text=f"📋 {days} дней",
            callback_data=f"adm:rng:R{days}.0.a",
        ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:bookings"))
    return b.as_markup()


# ---- bookings: list for date ----

_STATUS_ICON = {
    "awaiting_payment": "💳",
    "confirmed": "✅",
    "pending_confirmation": "⏳",
    "completed": "✔️",
    "no_show": "⚠️",
    "cancelled": "🚫",
}

_STATUS_FILTER_LABELS = {
    "a": "Все статусы",
    "w": "💳 Ожидает оплаты",
    "p": "⏳ Ожидание",
    "c": "✅ Подтверждённые",
    "d": "✔️ Выполненные",
    "x": "🚫 Отменённые",
    "n": "⚠️ No-show",
}


def admin_bookings_kb(
    bookings: list[dict],
    ctx: str,
    master_name: str | None,
    status_code: str,
    has_cancelled: bool = False,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    parts = ctx.split(".")
    dt, mid = parts[0], parts[1]

    m_label = f"👩‍💼 {master_name} ▾" if master_name else "👩‍💼 Все мастера ▾"
    s_label = f"📌 {_STATUS_FILTER_LABELS.get(status_code, 'Все')} ▾"
    b.row(
        InlineKeyboardButton(text=m_label, callback_data=f"adm:bfm:{dt}.{status_code}"),
        InlineKeyboardButton(text=s_label, callback_data=f"adm:bfs:{dt}.{mid}"),
    )

    for bk in bookings:
        icon = _STATUS_ICON.get(bk["status"], "")
        client = bk.get("client_name") or bk.get("client_username") or ""
        label = (
            f"{icon} {bk['start_time']} · "
            f"{bk['service_name'][:14]} · "
            f"{bk['master_name'][:8]} · "
            f"{client[:8]}"
        )
        b.row(InlineKeyboardButton(
            text=label, callback_data=f"adm:bk:{bk['id']}.{ctx}",
        ))
    if has_cancelled:
        b.row(InlineKeyboardButton(
            text="🧹 Очистить отменённые", callback_data=f"adm:clnup:{ctx}",
        ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:bk_dates"))
    return b.as_markup()


def _back_to_list_cb(ctx: str) -> str:
    if ctx.startswith("R"):
        return f"adm:rng:{ctx}"
    return f"adm:dt:{ctx}"


def admin_cleanup_confirm_kb(ctx: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="✅ Подтвердить удаление", callback_data=f"adm:clnup_ok:{ctx}",
    ))
    b.row(InlineKeyboardButton(
        text="↩️ Назад", callback_data=_back_to_list_cb(ctx),
    ))
    return b.as_markup()


def admin_booking_actions_kb(
    booking_id: int, status: str, ctx: str, client_id: int,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if status == "awaiting_payment":
        b.row(InlineKeyboardButton(
            text="✅ Подтвердить оплату",
            callback_data=f"adm:pay_ok:{booking_id}.{ctx}",
        ))
        b.row(InlineKeyboardButton(
            text="❌ Отклонить оплату",
            callback_data=f"adm:pay_no:{booking_id}.{ctx}",
        ))
        b.row(InlineKeyboardButton(
            text="❌ Отменить",
            callback_data=f"adm:bk_cancel:{booking_id}.{ctx}",
        ))
    elif status in ("confirmed", "pending_confirmation"):
        b.row(InlineKeyboardButton(
            text="🔁 Перенести",
            callback_data=f"adm:rs:{booking_id}.{ctx}",
        ))
        b.row(InlineKeyboardButton(
            text="✅ Выполнено",
            callback_data=f"adm:bk_done:{booking_id}.{ctx}",
        ))
        b.row(InlineKeyboardButton(
            text="❌ Отменить",
            callback_data=f"adm:bk_cancel:{booking_id}.{ctx}",
        ))
        b.row(InlineKeyboardButton(
            text="⚠️ No-show",
            callback_data=f"adm:bk_noshow:{booking_id}.{ctx}",
        ))
    b.row(InlineKeyboardButton(
        text="👤 Клиент",
        callback_data=f"adm:cl:{client_id}.bk:{booking_id}.{ctx}",
    ))
    b.row(InlineKeyboardButton(
        text="↩️ Назад", callback_data=_back_to_list_cb(ctx),
    ))
    return b.as_markup()


def admin_payment_review_kb(booking_id: int, client_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="✅ Подтвердить оплату",
        callback_data=f"adm:pay_ok:{booking_id}",
    ))
    b.row(InlineKeyboardButton(
        text="❌ Отклонить оплату",
        callback_data=f"adm:pay_no:{booking_id}",
    ))
    b.row(InlineKeyboardButton(
        text="👤 Клиент",
        callback_data=f"adm:cl:{client_id}.pay:{booking_id}",
    ))
    return b.as_markup()


def admin_master_filter_kb(
    target_date: str, status_code: str, masters: list[dict],
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="Все мастера",
        callback_data=f"adm:dt:{target_date}.0.{status_code}",
    ))
    for m in masters:
        b.row(InlineKeyboardButton(
            text=m["name"],
            callback_data=f"adm:dt:{target_date}.{m['id']}.{status_code}",
        ))
    b.row(InlineKeyboardButton(
        text="↩️ Назад",
        callback_data=f"adm:dt:{target_date}.0.{status_code}",
    ))
    return b.as_markup()


def admin_status_filter_kb(
    target_date: str, master_id: int,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for code, label in _STATUS_FILTER_LABELS.items():
        b.row(InlineKeyboardButton(
            text=label,
            callback_data=f"adm:dt:{target_date}.{master_id}.{code}",
        ))
    b.row(InlineKeyboardButton(
        text="↩️ Назад",
        callback_data=f"adm:dt:{target_date}.{master_id}.a",
    ))
    return b.as_markup()


# ---- range mode keyboards ----


def admin_range_bookings_kb(
    bookings: list[dict],
    ctx: str,
    master_name: str | None,
    status_code: str,
    has_cancelled: bool = False,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    parts = ctx.split(".")
    rng, mid = parts[0], parts[1]

    m_label = f"👩‍💼 {master_name} ▾" if master_name else "👩‍💼 Все мастера ▾"
    s_label = f"📌 {_STATUS_FILTER_LABELS.get(status_code, 'Все')} ▾"
    b.row(
        InlineKeyboardButton(text=m_label, callback_data=f"adm:rfm:{rng}.{status_code}"),
        InlineKeyboardButton(text=s_label, callback_data=f"adm:rfs:{rng}.{mid}"),
    )

    for bk in bookings:
        icon = _STATUS_ICON.get(bk["status"], "")
        d = date.fromisoformat(bk["booking_date"])
        dd = f"{d.day} {_MONTH_SHORT[d.month]}"
        client = bk.get("client_name") or bk.get("client_username") or ""
        label = (
            f"{icon} {dd} · {bk['start_time']} · "
            f"{bk['service_name'][:10]} · "
            f"{bk['master_name'][:6]} · "
            f"{client[:6]}"
        )
        b.row(InlineKeyboardButton(
            text=label, callback_data=f"adm:bk:{bk['id']}.{ctx}",
        ))
    if has_cancelled:
        b.row(InlineKeyboardButton(
            text="🧹 Очистить отменённые", callback_data=f"adm:clnup:{ctx}",
        ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:bk_range"))
    return b.as_markup()


def admin_range_master_filter_kb(
    rng: str, status_code: str, masters: list[dict],
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="Все мастера",
        callback_data=f"adm:rng:{rng}.0.{status_code}",
    ))
    for m in masters:
        b.row(InlineKeyboardButton(
            text=m["name"],
            callback_data=f"adm:rng:{rng}.{m['id']}.{status_code}",
        ))
    b.row(InlineKeyboardButton(
        text="↩️ Назад",
        callback_data=f"adm:rng:{rng}.0.{status_code}",
    ))
    return b.as_markup()


def admin_range_status_filter_kb(
    rng: str, master_id: int,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for code, label in _STATUS_FILTER_LABELS.items():
        b.row(InlineKeyboardButton(
            text=label,
            callback_data=f"adm:rng:{rng}.{master_id}.{code}",
        ))
    b.row(InlineKeyboardButton(
        text="↩️ Назад",
        callback_data=f"adm:rng:{rng}.{master_id}.a",
    ))
    return b.as_markup()


_MONTH_SHORT = {
    1: "янв", 2: "фев", 3: "мар", 4: "апр",
    5: "май", 6: "июн", 7: "июл", 8: "авг",
    9: "сен", 10: "окт", 11: "ноя", 12: "дек",
}


# ---- reschedule ----

_RS_DATES_PER_PAGE = 7
_RS_DATES_TOTAL = 30


def admin_reschedule_dates_kb(page: int = 0) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    today = date.today()
    start = page * _RS_DATES_PER_PAGE
    end = min(start + _RS_DATES_PER_PAGE, _RS_DATES_TOTAL)
    for i in range(start, end, 2):
        row_btns = []
        for j in range(i, min(i + 2, end)):
            day = today + timedelta(days=j)
            row_btns.append(InlineKeyboardButton(
                text=fmt_date_compact(day),
                callback_data=f"adm:rs_dt:{day.isoformat()}",
            ))
        b.row(*row_btns)
    max_page = (_RS_DATES_TOTAL - 1) // _RS_DATES_PER_PAGE
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"adm:rs_pg:{page - 1}"))
    if page < max_page:
        nav.append(InlineKeyboardButton(text="➡️", callback_data=f"adm:rs_pg:{page + 1}"))
    if nav:
        b.row(*nav)
    b.row(InlineKeyboardButton(text="❌ Отмена", callback_data="adm:rs_cancel"))
    return b.as_markup()


def admin_reschedule_times_kb(slots: list[str]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for i in range(0, len(slots), 3):
        row_btns = [
            InlineKeyboardButton(text=s, callback_data=f"adm:rs_tm:{s}")
            for s in slots[i:i + 3]
        ]
        b.row(*row_btns)
    b.row(InlineKeyboardButton(text="↩️ К датам", callback_data="adm:rs_back_dates"))
    return b.as_markup()


def admin_reschedule_confirm_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="✅ Подтвердить перенос", callback_data="adm:rs_ok"))
    b.row(InlineKeyboardButton(text="↩️ Изменить время", callback_data="adm:rs_back_times"))
    b.row(InlineKeyboardButton(text="❌ Отмена", callback_data="adm:rs_cancel"))
    return b.as_markup()


# ---- client card ----


def admin_client_card_kb(
    client_id: int, src: str, is_blacklisted: bool, back_cb: str,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="📅 Активные записи",
        callback_data=f"adm:cl_act:{client_id}.{src}",
    ))
    b.row(InlineKeyboardButton(
        text="🕘 История записей",
        callback_data=f"adm:cl_hist:{client_id}.{src}",
    ))
    b.row(InlineKeyboardButton(
        text="🎟 Пакеты клиента",
        callback_data=f"adm:cl_pkg:{client_id}.{src}",
    ))
    b.row(InlineKeyboardButton(
        text="➕ Начислить бонусы",
        callback_data=f"adm:cl_loy_add:{client_id}.{src}",
    ))
    b.row(InlineKeyboardButton(
        text="➖ Списать бонусы",
        callback_data=f"adm:cl_loy_sub:{client_id}.{src}",
    ))
    b.row(InlineKeyboardButton(
        text="📜 История бонусов",
        callback_data=f"adm:cl_loy_hist:{client_id}.{src}",
    ))
    if is_blacklisted:
        b.row(InlineKeyboardButton(
            text="✅ Снять с blacklist",
            callback_data=f"adm:cl_bl_rm:{client_id}.{src}",
        ))
    else:
        b.row(InlineKeyboardButton(
            text="🚫 В blacklist",
            callback_data=f"adm:cl_bl_add:{client_id}.{src}",
        ))
    b.row(InlineKeyboardButton(
        text="⚠️ No-show +1",
        callback_data=f"adm:cl_ns:{client_id}.{src}",
    ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data=back_cb))
    return b.as_markup()


def admin_client_ns_confirm_kb(
    client_id: int, src: str,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="✅ Подтвердить no-show",
        callback_data=f"adm:cl_ns_ok:{client_id}.{src}",
    ))
    b.row(InlineKeyboardButton(
        text="↩️ Назад",
        callback_data=f"adm:cl:{client_id}.{src}",
    ))
    return b.as_markup()


def admin_ns_info_kb(client_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="👤 Карточка клиента",
        callback_data=f"adm:cl:{client_id}.ns",
    ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:noshow"))
    return b.as_markup()


# ---- masters ----

def admin_masters_kb(masters: list[dict]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for m in masters:
        icon = "🟢" if m["active"] else "⏸"
        b.row(InlineKeyboardButton(
            text=f"{icon} {m['name']}",
            callback_data=f"adm:m_info:{m['id']}",
        ))
    b.row(InlineKeyboardButton(text="➕ Добавить мастера", callback_data="adm:m_add"))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:menu"))
    return b.as_markup()


def admin_master_card_kb(master_id: int, active: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="🛠 Услуги", callback_data=f"adm:m_svc:{master_id}"))
    b.row(InlineKeyboardButton(text="🕒 Расписание", callback_data=f"adm:m_sch:{master_id}"))
    b.row(InlineKeyboardButton(text="☕ Перерывы", callback_data=f"adm:m_brk:{master_id}"))
    b.row(InlineKeyboardButton(text="🔢 Sort order", callback_data=f"adm:m_sort:{master_id}"))
    if active:
        b.row(InlineKeyboardButton(
            text="⏸ Деактивировать", callback_data=f"adm:m_off:{master_id}",
        ))
    else:
        b.row(InlineKeyboardButton(
            text="▶️ Активировать", callback_data=f"adm:m_on:{master_id}",
        ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:masters"))
    return b.as_markup()


def admin_master_services_kb(
    master_id: int,
    all_services: list[dict],
    assigned_ids: set[int],
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for s in all_services:
        icon = "✅" if s["id"] in assigned_ids else "➕"
        b.row(InlineKeyboardButton(
            text=f"{icon} {s['name'][:30]}",
            callback_data=f"adm:m_svc_t:{master_id}:{s['id']}",
        ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data=f"adm:m_info:{master_id}"))
    return b.as_markup()


def admin_master_schedule_kb(
    master_id: int, schedule: list[dict],
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    by_wd = {s["weekday"]: s for s in schedule}
    for wd in range(7):
        s = by_wd.get(wd)
        if s:
            label = f"{WEEKDAY_SHORT[wd]}: {s['work_start']}–{s['work_end']}"
        else:
            label = f"{WEEKDAY_SHORT[wd]}: выходной"
        b.row(InlineKeyboardButton(
            text=label, callback_data=f"adm:m_sch_d:{master_id}:{wd}",
        ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data=f"adm:m_info:{master_id}"))
    return b.as_markup()


def admin_master_schedule_day_kb(
    master_id: int, weekday: int, has_schedule: bool,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="✏️ Изменить время",
        callback_data=f"adm:m_sch_e:{master_id}:{weekday}",
    ))
    if has_schedule:
        b.row(InlineKeyboardButton(
            text="🗑 Сделать выходным",
            callback_data=f"adm:m_sch_x:{master_id}:{weekday}",
        ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data=f"adm:m_sch:{master_id}"))
    return b.as_markup()


def admin_master_breaks_kb(
    master_id: int, breaks: list[dict],
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for br in breaks:
        wd_name = WEEKDAY_SHORT[br["weekday"]]
        label = f"🗑 {wd_name} {br['break_start']}–{br['break_end']}"
        b.row(InlineKeyboardButton(
            text=label, callback_data=f"adm:m_brk_d:{br['id']}:{master_id}",
        ))
    b.row(InlineKeyboardButton(
        text="➕ Добавить перерыв", callback_data=f"adm:m_brk_a:{master_id}",
    ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data=f"adm:m_info:{master_id}"))
    return b.as_markup()


def admin_weekday_picker_kb(
    master_id: int, working_weekdays: set[int],
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for wd in range(7):
        if wd in working_weekdays:
            b.row(InlineKeyboardButton(
                text=WEEKDAY_SHORT[wd],
                callback_data=f"adm:m_brk_w:{master_id}:{wd}",
            ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data=f"adm:m_brk:{master_id}"))
    return b.as_markup()


def admin_cancel_fsm_kb(back_to: str = "adm:masters") -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="❌ Отмена", callback_data=back_to))
    return b.as_markup()


def admin_skip_sort_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="Пропустить", callback_data="adm:skip_sort"))
    b.row(InlineKeyboardButton(text="❌ Отмена", callback_data="adm:masters"))
    return b.as_markup()


# ---- services catalog ----


def admin_services_kb(services: list[dict]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for s in services:
        icon = "🟢" if s["active"] else "⏸"
        emoji = s.get("emoji") or "💆"
        label = f"{icon} {emoji} {s['name'][:22]} · {s['duration_minutes']} мин"
        b.row(InlineKeyboardButton(
            text=label, callback_data=f"adm:svc_info:{s['id']}",
        ))
    b.row(InlineKeyboardButton(text="➕ Добавить услугу", callback_data="adm:svc_add"))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:menu"))
    return b.as_markup()


def admin_service_card_kb(service_id: int, active: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="✏️ Изменить название",
        callback_data=f"adm:svc_ename:{service_id}",
    ))
    b.row(InlineKeyboardButton(
        text="⏱ Изменить длительность",
        callback_data=f"adm:svc_edur:{service_id}",
    ))
    if active:
        b.row(InlineKeyboardButton(
            text="⏸ Деактивировать",
            callback_data=f"adm:svc_off:{service_id}",
        ))
    else:
        b.row(InlineKeyboardButton(
            text="▶️ Активировать",
            callback_data=f"adm:svc_on:{service_id}",
        ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:services"))
    return b.as_markup()


# ---- blacklist ----

def admin_blacklist_kb(entries: list[dict]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for e in entries:
        name = e.get("client_name") or e.get("username") or str(e["telegram_user_id"])
        label = f"🚫 {name[:30]}"
        b.row(InlineKeyboardButton(
            text=label, callback_data=f"adm:bl_info:{e['telegram_user_id']}",
        ))
    b.row(InlineKeyboardButton(text="➕ Добавить в blacklist", callback_data="adm:bl_add"))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:menu"))
    return b.as_markup()


def admin_bl_entry_kb(telegram_user_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="✅ Разблокировать", callback_data=f"adm:bl_rm:{telegram_user_id}",
    ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:bl"))
    return b.as_markup()


# ---- no-show ----

def admin_noshow_kb(entries: list[dict]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for e in entries:
        name = e.get("client_name") or e.get("username") or str(e["telegram_user_id"])
        label = f"⚠️ {name[:24]} — {e['no_show_count']} ns"
        b.row(InlineKeyboardButton(
            text=label, callback_data=f"adm:ns_info:{e['client_id']}",
        ))
    b.row(InlineKeyboardButton(text="➕ Отметить no-show", callback_data="adm:ns_add"))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:menu"))
    return b.as_markup()


# ---- packages ----

_CP_STATUS_ICON = {
    "active": "🟢",
    "exhausted": "✔️",
    "expired": "⏰",
    "cancelled": "🚫",
}


def admin_packages_kb(packages: list[dict]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for p in packages:
        icon = "🟢" if p["active"] else "⏸"
        b.row(InlineKeyboardButton(
            text=f"{icon} {p['name']} · {p['sessions_total']} исп.",
            callback_data=f"adm:pkg_info:{p['id']}",
        ))
    b.row(InlineKeyboardButton(text="➕ Создать пакет", callback_data="adm:pkg_add"))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:menu"))
    return b.as_markup()


def admin_package_card_kb(package_id: int, active: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="✏️ Название", callback_data=f"adm:pkg_ename:{package_id}",
    ))
    b.row(InlineKeyboardButton(
        text="🔢 Кол-во использований", callback_data=f"adm:pkg_euses:{package_id}",
    ))
    b.row(InlineKeyboardButton(
        text="🛠 Услуги", callback_data=f"adm:pkg_svc:{package_id}",
    ))
    if active:
        b.row(InlineKeyboardButton(
            text="⏸ Деактивировать", callback_data=f"adm:pkg_off:{package_id}",
        ))
    else:
        b.row(InlineKeyboardButton(
            text="▶️ Активировать", callback_data=f"adm:pkg_on:{package_id}",
        ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="adm:packages"))
    return b.as_markup()


def admin_package_services_kb(
    package_id: int, all_services: list[dict], assigned_ids: set[int],
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for s in all_services:
        icon = "✅" if s["id"] in assigned_ids else "➕"
        b.row(InlineKeyboardButton(
            text=f"{icon} {s['name'][:30]}",
            callback_data=f"adm:pkg_svc_t:{package_id}:{s['id']}",
        ))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data=f"adm:pkg_info:{package_id}"))
    return b.as_markup()


def admin_client_packages_kb(
    client_id: int, packages: list[dict], src: str,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for cp in packages:
        icon = _CP_STATUS_ICON.get(cp["status"], "")
        label = f"{icon} {cp['package_name'][:16]} · {cp['remaining_uses']}/{cp['sessions_total']}"
        b.row(InlineKeyboardButton(
            text=label,
            callback_data=f"adm:cpkg:{cp['id']}.{client_id}.{src}",
        ))
    b.row(InlineKeyboardButton(
        text="➕ Выдать пакет",
        callback_data=f"adm:cpkg_add:{client_id}.{src}",
    ))
    b.row(InlineKeyboardButton(
        text="↩️ Назад", callback_data=f"adm:cl:{client_id}.{src}",
    ))
    return b.as_markup()


def admin_issue_package_kb(
    client_id: int, templates: list[dict], src: str,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for t in templates:
        vd = f" · {t['valid_days']}д" if t.get("valid_days") else ""
        b.row(InlineKeyboardButton(
            text=f"🎟 {t['name']} · {t['sessions_total']} исп.{vd}",
            callback_data=f"adm:cpkg_pick:{t['id']}.{client_id}.{src}",
        ))
    b.row(InlineKeyboardButton(
        text="↩️ Назад",
        callback_data=f"adm:cl_pkg:{client_id}.{src}",
    ))
    return b.as_markup()


def admin_client_package_card_kb(
    cp_id: int, client_id: int, status: str, src: str,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if status == "active":
        b.row(InlineKeyboardButton(
            text="➖ Списать использование",
            callback_data=f"adm:cpkg_use:{cp_id}.{client_id}.{src}",
        ))
        b.row(InlineKeyboardButton(
            text="❌ Отменить пакет",
            callback_data=f"adm:cpkg_cancel:{cp_id}.{client_id}.{src}",
        ))
    b.row(InlineKeyboardButton(
        text="↩️ Назад",
        callback_data=f"adm:cl_pkg:{client_id}.{src}",
    ))
    return b.as_markup()
