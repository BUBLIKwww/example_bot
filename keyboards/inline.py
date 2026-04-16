from datetime import date, timedelta
from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from services.timeutil import fmt_date_compact, fmt_date_human


def main_menu_keyboard() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="✍️ Записаться", callback_data="menu:book"))
    b.row(InlineKeyboardButton(text="📅 Мои записи", callback_data="menu:my"))
    b.row(InlineKeyboardButton(text="👤 Профиль", callback_data="menu:profile"))
    b.row(InlineKeyboardButton(text="ℹ️ О нас", callback_data="menu:about"))
    return b.as_markup()


def bookings_empty_keyboard() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="✍️ Записаться", callback_data="menu:book"))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="menu:home"))
    return b.as_markup()


def back_home_keyboard() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="menu:home"))
    return b.as_markup()


def services_kb(services: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for s in services:
        label = f"{s.get('emoji') or '✨'} {s['name']}"
        b.row(InlineKeyboardButton(text=label, callback_data=f"svc:{s['id']}"))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="menu:home"))
    return b.as_markup()


def masters_kb(masters: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for m in masters:
        b.row(InlineKeyboardButton(text=f"👤 {m['name']}", callback_data=f"mst:{m['id']}"))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="menu:book_back"))
    return b.as_markup()


DATES_TOTAL_DAYS = 30
DATES_PER_PAGE = 7


def dates_kb(page: int = 0) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    today = date.today()
    start = page * DATES_PER_PAGE
    end = min(start + DATES_PER_PAGE, DATES_TOTAL_DAYS)

    for i in range(start, end, 2):
        row_btns: list[InlineKeyboardButton] = []
        for j in range(i, min(i + 2, end)):
            day = today + timedelta(days=j)
            row_btns.append(
                InlineKeyboardButton(
                    text=fmt_date_compact(day),
                    callback_data=f"dt:{day.isoformat()}",
                )
            )
        b.row(*row_btns)

    max_page = (DATES_TOTAL_DAYS - 1) // DATES_PER_PAGE
    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"dtpage:{page - 1}"))
    if page < max_page:
        nav.append(InlineKeyboardButton(text="➡️", callback_data=f"dtpage:{page + 1}"))
    if nav:
        b.row(*nav)

    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="menu:masters_back"))
    return b.as_markup()


def times_kb(slots: list[str]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for i in range(0, len(slots), 3):
        row_btns = [
            InlineKeyboardButton(text=s, callback_data=f"tm:{s}")
            for s in slots[i : i + 3]
        ]
        b.row(*row_btns)
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="menu:date_back"))
    return b.as_markup()


def confirm_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="✅ Записаться", callback_data="cf:yes"),
        InlineKeyboardButton(text="↩️ Изменить", callback_data="cf:no"),
    )
    return b.as_markup()


def booking_confirm_kb(booking_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="✅ Подтвердить визит", callback_data=f"bcf:{booking_id}"))
    b.row(InlineKeyboardButton(text="📅 Мои записи", callback_data="menu:my"))
    b.row(InlineKeyboardButton(text="↩️ Главное меню", callback_data="menu:home"))
    return b.as_markup()


def cancel_list_kb(
    bookings: list[tuple[int, str, str, str, str, str, str]],
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for bid, service, d, t, master_name, conf_status, status in bookings:
        short = f"{service[:16]}…" if len(service) > 16 else service
        d_show = fmt_date_human(date.fromisoformat(d))
        mshort = f"{master_name[:10]}…" if len(master_name) > 10 else master_name

        if status == "awaiting_payment":
            label = f"❌ {short} · {d_show} {t} · {mshort}"
            if len(label) > 64:
                label = label[:64]
            b.row(InlineKeyboardButton(text=label, callback_data=f"cn:{bid}"))
            continue

        if conf_status == "pending":
            cl = f"✅ Подтвердить · {short} · {d_show} {t}"
            if len(cl) > 64:
                cl = cl[:64]
            b.row(InlineKeyboardButton(text=cl, callback_data=f"bcf:{bid}"))

        label = f"❌ {short} · {d_show} {t} · {mshort}"
        if len(label) > 64:
            label = label[:64]
        b.row(InlineKeyboardButton(text=label, callback_data=f"cn:{bid}"))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="menu:home"))
    return b.as_markup()


def booking_denied_kb(show_my_bookings: bool = False) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if show_my_bookings:
        b.row(InlineKeyboardButton(text="📅 Мои записи", callback_data="menu:my"))
    b.row(InlineKeyboardButton(text="↩️ Главное меню", callback_data="menu:home"))
    return b.as_markup()


def reminder_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="📅 Мои записи", callback_data="menu:my"))
    b.row(InlineKeyboardButton(text="↩️ Главное меню", callback_data="menu:home"))
    return b.as_markup()


# ── Prepayment keyboards ──────────────────────────────────────


def prepayment_kb(booking_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="✅ Я оплатил", callback_data=f"pay_done:{booking_id}"))
    b.row(InlineKeyboardButton(text="❌ Отменить запись", callback_data=f"pay_cancel:{booking_id}"))
    return b.as_markup()


def prepayment_sent_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="📅 Мои записи", callback_data="menu:my"))
    b.row(InlineKeyboardButton(text="↩️ Главное меню", callback_data="menu:home"))
    return b.as_markup()


def prepayment_rejected_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="✍️ Записаться заново", callback_data="menu:book"))
    b.row(InlineKeyboardButton(text="↩️ Главное меню", callback_data="menu:home"))
    return b.as_markup()


# ── Waitlist keyboards ────────────────────────────────────────────


def waitlist_no_slots_kb(
    service_id: int, master_id: int, iso_date: str,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(
            text="🔔 Встать в лист ожидания",
            callback_data=f"wl_join:{service_id}:{master_id}:{iso_date}",
        )
    )
    b.row(InlineKeyboardButton(text="↩️ Выбрать другую дату", callback_data="menu:date_back"))
    b.row(InlineKeyboardButton(text="↩️ Главное меню", callback_data="menu:home"))
    return b.as_markup()


def waitlist_joined_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="↩️ Выбрать другую дату", callback_data="menu:date_back"))
    b.row(InlineKeyboardButton(text="↩️ Главное меню", callback_data="menu:home"))
    return b.as_markup()


def waitlist_offer_kb(entry_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="✅ Забрать слот", callback_data=f"wl_accept:{entry_id}"),
        InlineKeyboardButton(text="❌ Отказаться", callback_data=f"wl_decline:{entry_id}"),
    )
    return b.as_markup()


def waitlist_list_kb(
    entries: list[tuple[int, str]],
) -> InlineKeyboardMarkup:
    """entries: list of (entry_id, short_label)."""
    b = InlineKeyboardBuilder()
    for eid, label in entries:
        text = f"❌ {label}"
        if len(text) > 64:
            text = text[:64]
        b.row(InlineKeyboardButton(text=text, callback_data=f"wl_cancel:{eid}"))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="menu:my"))
    return b.as_markup()


def profile_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="✏️ Имя", callback_data="prf:edit_name"))
    b.row(InlineKeyboardButton(text="📞 Телефон", callback_data="prf:edit_phone"))
    b.row(InlineKeyboardButton(text="🎂 Дата рождения", callback_data="prf:edit_birth"))
    b.row(InlineKeyboardButton(text="💬 Комментарий", callback_data="prf:edit_comment"))
    b.row(InlineKeyboardButton(text="↩️ Назад", callback_data="menu:home"))
    return b.as_markup()


def profile_cancel_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="❌ Отмена", callback_data="prf:cancel"))
    return b.as_markup()


main_menu = main_menu_keyboard
