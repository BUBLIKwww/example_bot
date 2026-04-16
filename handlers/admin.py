import logging
import re
from datetime import date, datetime, timedelta

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from config import ADMIN_ID, LOYALTY_ENABLED, LOYALTY_REWARD_PER_COMPLETED_BOOKING
from database.repositories import (
    blacklist as bl_repo,
    bookings as bk_repo,
    clients as cl_repo,
    loyalty as loy_repo,
    masters as m_repo,
    no_show as ns_repo,
    packages as pkg_repo,
    schedules as sch_repo,
    services as svc_repo,
)
from domain.enums import BookingStatus, LoyaltyReason
from keyboards.admin import (
    WEEKDAY_FULL,
    WEEKDAY_SHORT,
    _back_to_list_cb,
    admin_back_kb,
    admin_blacklist_kb,
    admin_bl_entry_kb,
    admin_booking_actions_kb,
    admin_bookings_kb,
    admin_bookings_mode_kb,
    admin_busy_dates_kb,
    admin_cancel_fsm_kb,
    admin_cleanup_confirm_kb,
    admin_client_package_card_kb,
    admin_client_packages_kb,
    admin_issue_package_kb,
    admin_main_kb,
    admin_master_breaks_kb,
    admin_master_card_kb,
    admin_master_filter_kb,
    admin_master_schedule_day_kb,
    admin_master_schedule_kb,
    admin_master_services_kb,
    admin_masters_kb,
    admin_noshow_kb,
    admin_ns_info_kb,
    admin_package_card_kb,
    admin_package_services_kb,
    admin_packages_kb,
    admin_client_card_kb,
    admin_client_ns_confirm_kb,
    admin_range_bookings_kb,
    admin_range_master_filter_kb,
    admin_range_picker_kb,
    admin_range_status_filter_kb,
    admin_reschedule_confirm_kb,
    admin_reschedule_dates_kb,
    admin_reschedule_times_kb,
    admin_skip_sort_kb,
    admin_service_card_kb,
    admin_services_kb,
    admin_status_filter_kb,
    admin_weekday_picker_kb,
)
from keyboards.inline import booking_confirm_kb, prepayment_rejected_kb
from services.slot_engine import generate_available_slots
from services.timeutil import add_minutes_to_time_str, fmt_date_human
from texts.ru import (
    BOOKING_RESCHEDULED_USER,
    LOYALTY_REASON_LABELS,
    PREPAYMENT_CONFIRMED_USER,
    PREPAYMENT_REJECTED_USER,
)

log = logging.getLogger(__name__)

router = Router()


# ── helpers ──────────────────────────────────────────────────


def _is_admin(user_id: int) -> bool:
    return ADMIN_ID and user_id == ADMIN_ID


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _client_display(name: str | None, username: str | None, tg_id: int) -> str:
    if name:
        return name
    if username:
        return f"@{username}"
    return str(tg_id)


# ── FSM states ───────────────────────────────────────────────


class AdminStates(StatesGroup):
    adding_master_name = State()
    adding_master_sort = State()
    blacklist_add_id = State()
    noshow_add_id = State()
    schedule_start_time = State()
    schedule_end_time = State()
    break_start_time = State()
    break_end_time = State()
    editing_sort_order = State()
    reschedule_date = State()
    reschedule_time = State()
    adding_service_name = State()
    adding_service_duration = State()
    editing_service_name = State()
    editing_service_duration = State()
    adding_package_name = State()
    adding_package_uses = State()
    editing_package_name = State()
    editing_package_uses = State()
    loyalty_add_amount = State()
    loyalty_sub_amount = State()


_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def _parse_time(text: str) -> str | None:
    m = _TIME_RE.match(text.strip())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        return None
    return f"{h:02d}:{mi:02d}"


def _time_to_minutes(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


async def _build_master_card(master_id: int):
    """Return (text, keyboard) or None."""
    m = await m_repo.get_master_by_id(master_id)
    if not m:
        return None

    all_services = await svc_repo.list_active_services()
    assigned_ids = await svc_repo.list_service_ids_for_master(master_id)
    assigned_names = [s["name"] for s in all_services if s["id"] in assigned_ids]

    schedule = await sch_repo.list_weekly_schedule(master_id)
    breaks = await sch_repo.list_breaks_for_master(master_id)

    status = "🟢 активен" if m["active"] else "⏸ неактивен"
    svc_text = ", ".join(assigned_names) if assigned_names else "не назначены"
    working_days = [WEEKDAY_SHORT[s["weekday"]] for s in schedule]
    sch_text = ", ".join(working_days) if working_days else "не настроено"

    text = (
        f"👩‍💼 <b>{m['name']}</b>\n\n"
        f"Статус: {status}\n"
        f"Sort order: {m['sort_order']}\n"
        f"Услуги: {svc_text}\n"
        f"Расписание: {sch_text}\n"
        f"Перерывы: {len(breaks)} шт."
    )
    kb = admin_master_card_kb(master_id, bool(m["active"]))
    return text, kb


# ── entry point ──────────────────────────────────────────────


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        await message.answer("⛔ Нет доступа.")
        return
    await state.clear()
    await message.answer("🔧 <b>Админ-панель</b>", reply_markup=admin_main_kb(), parse_mode="HTML")


@router.callback_query(F.data == "adm:menu")
async def cb_admin_menu(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    await call.message.edit_text(
        "🔧 <b>Админ-панель</b>", reply_markup=admin_main_kb(), parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data == "adm:exit")
async def cb_admin_exit(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("Вы вышли из админки.")
    await call.answer()


# ══════════════════════════════════════════════════════════════
# BOOKINGS — date picker + filters + list + actions
# ══════════════════════════════════════════════════════════════

_ST_CODE_TO_VALUE = {
    "a": None, "w": "awaiting_payment", "p": "pending_confirmation",
    "c": "confirmed", "d": "completed", "x": "cancelled", "n": "no_show",
}
_ST_LABEL = {
    "a": "Все", "w": "💳 оплата", "p": "⏳ ожидание", "c": "✅ confirmed",
    "d": "✔️ completed", "x": "🚫 cancelled", "n": "⚠️ no-show",
}


def _pack_ctx(target_date: str, mid: int = 0, st: str = "a") -> str:
    return f"{target_date}.{mid}.{st}"


def _unpack_ctx(ctx: str) -> tuple[str, int, str]:
    p = ctx.split(".")
    return p[0], int(p[1]), p[2]


def _parse_bk_payload(payload: str) -> tuple[int, str]:
    """Parse '{booking_id}.{ctx}' → (booking_id, ctx)."""
    dot = payload.index(".")
    return int(payload[:dot]), payload[dot + 1:]


# ── bookings mode selector ────────────────────────────────────


@router.callback_query(F.data == "adm:bookings")
async def cb_bookings_mode(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await call.message.edit_text(
        "📅 <b>Записи</b>\n\nВыберите режим просмотра:",
        reply_markup=admin_bookings_mode_kb(),
        parse_mode="HTML",
    )
    await call.answer()


# ── busy dates ───────────────────────────────────────────────


@router.callback_query(F.data == "adm:bk_dates")
async def cb_bookings_dates(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    today = _today()
    date_to = (date.today() + timedelta(days=29)).isoformat()
    busy = await bk_repo.list_busy_dates(today, date_to)
    if not busy:
        await call.message.edit_text(
            "📅 На ближайшие 30 дней записей нет.",
            reply_markup=admin_back_kb("adm:bookings"),
            parse_mode="HTML",
        )
    else:
        await call.message.edit_text(
            "📅 <b>Выберите дату</b>",
            reply_markup=admin_busy_dates_kb(busy),
            parse_mode="HTML",
        )
    await call.answer()


# ── filter pickers ───────────────────────────────────────────


@router.callback_query(F.data.startswith("adm:bfm:"))
async def cb_filter_master(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    raw = call.data.split(":")[2]
    dt, st = raw.split(".", 1)
    status_value = _ST_CODE_TO_VALUE.get(st)
    masters = await bk_repo.list_masters_for_date(dt, status=status_value)
    human_d = fmt_date_human(date.fromisoformat(dt))
    await call.message.edit_text(
        f"👩‍💼 Фильтр по мастеру\n📅 {human_d}",
        reply_markup=admin_master_filter_kb(dt, st, masters),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:bfs:"))
async def cb_filter_status(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    raw = call.data.split(":")[2]
    dt, mid = raw.split(".", 1)
    human = fmt_date_human(date.fromisoformat(dt))
    await call.message.edit_text(
        f"📌 Фильтр по статусу\n📅 {human}",
        reply_markup=admin_status_filter_kb(dt, int(mid)),
        parse_mode="HTML",
    )
    await call.answer()


# ── range mode ────────────────────────────────────────────────


def _range_dates(rng: str) -> tuple[str, str]:
    days = int(rng[1:])
    today = date.today()
    return today.isoformat(), (today + timedelta(days=days - 1)).isoformat()


@router.callback_query(F.data == "adm:bk_range")
async def cb_range_picker(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await call.message.edit_text(
        "📋 <b>По периоду</b>\n\nВыберите диапазон:",
        reply_markup=admin_range_picker_kb(),
        parse_mode="HTML",
    )
    await call.answer()


async def _show_bookings_for_range(call: CallbackQuery, ctx: str):
    rng, mid, st = _unpack_ctx(ctx)
    status_value = _ST_CODE_TO_VALUE.get(st)
    date_from, date_to = _range_dates(rng)
    bookings = await bk_repo.list_bookings_for_range(
        date_from, date_to, master_id=mid or None, status=status_value,
    )
    total = await bk_repo.count_bookings_for_range(date_from, date_to)
    days = int(rng[1:])

    master_name = None
    if mid:
        m = await m_repo.get_master_by_id(mid)
        master_name = m["name"] if m else f"#{mid}"

    has_filter = bool(mid) or st != "a"
    if bookings:
        if has_filter:
            header = f"📋 <b>{days} дней</b> — показано: {len(bookings)} из {total}"
        else:
            header = f"📋 <b>{days} дней</b> — записей: {total}"
    elif has_filter:
        header = (
            f"📋 <b>{days} дней</b> — всего: {total}\n\n"
            "По выбранным фильтрам записей нет."
        )
    else:
        header = f"📋 <b>{days} дней</b>\n\nЗаписей нет."

    if has_filter:
        f_master = f"👩‍💼 {master_name}" if master_name else "👩‍💼 Все"
        f_status = f"📌 {_ST_LABEL.get(st, 'Все')}"
        header += f"\n{f_master} · {f_status}"

    has_cancelled = any(bk["status"] == "cancelled" for bk in bookings)

    await call.message.edit_text(
        header,
        reply_markup=admin_range_bookings_kb(
            bookings, ctx, master_name, st, has_cancelled=has_cancelled,
        ),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("adm:rng:"))
async def cb_range_bookings(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    ctx = call.data.split(":", 2)[2]
    await _show_bookings_for_range(call, ctx)
    await call.answer()


@router.callback_query(F.data.startswith("adm:rfm:"))
async def cb_range_filter_master(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    raw = call.data.split(":")[2]
    rng, st = raw.split(".", 1)
    status_value = _ST_CODE_TO_VALUE.get(st)
    date_from, date_to = _range_dates(rng)
    masters = await bk_repo.list_masters_for_range(date_from, date_to, status=status_value)
    days = int(rng[1:])
    await call.message.edit_text(
        f"👩‍💼 Фильтр по мастеру\n📋 {days} дней",
        reply_markup=admin_range_master_filter_kb(rng, st, masters),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:rfs:"))
async def cb_range_filter_status(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    raw = call.data.split(":")[2]
    rng, mid = raw.split(".", 1)
    days = int(rng[1:])
    await call.message.edit_text(
        f"📌 Фильтр по статусу\n📋 {days} дней",
        reply_markup=admin_range_status_filter_kb(rng, int(mid)),
        parse_mode="HTML",
    )
    await call.answer()


# ── unified back-to-list dispatcher ──────────────────────────


async def _show_bookings_list(call: CallbackQuery, ctx: str):
    if ctx.startswith("R"):
        await _show_bookings_for_range(call, ctx)
    else:
        await _show_bookings_for_date(call, ctx)


# ── bookings for date (with filters) ────────────────────────


async def _show_bookings_for_date(call: CallbackQuery, ctx: str):
    target_date, mid, st = _unpack_ctx(ctx)
    status_value = _ST_CODE_TO_VALUE.get(st)
    bookings = await bk_repo.list_bookings_for_date(
        target_date, master_id=mid or None, status=status_value,
    )
    total = await bk_repo.count_bookings_for_date(target_date)
    human = fmt_date_human(date.fromisoformat(target_date))

    master_name = None
    if mid:
        m = await m_repo.get_master_by_id(mid)
        master_name = m["name"] if m else f"#{mid}"

    has_filter = bool(mid) or st != "a"
    if bookings:
        if has_filter:
            header = f"📅 <b>{human}</b> — показано: {len(bookings)} из {total}"
        else:
            header = f"📅 <b>{human}</b> — записей: {total}"
    elif has_filter:
        header = (
            f"📅 <b>{human}</b> — всего: {total}\n\n"
            "По выбранным фильтрам записей нет."
        )
    else:
        header = f"📅 <b>{human}</b>\n\nНа эту дату записей нет."

    if has_filter:
        f_master = f"👩‍💼 {master_name}" if master_name else "👩‍💼 Все"
        f_status = f"📌 {_ST_LABEL.get(st, 'Все')}"
        header += f"\n{f_master} · {f_status}"

    has_cancelled = any(bk["status"] == "cancelled" for bk in bookings)

    if not bookings and not has_filter:
        await call.message.edit_text(
            header,
            reply_markup=admin_back_kb("adm:bookings"),
            parse_mode="HTML",
        )
    else:
        await call.message.edit_text(
            header,
            reply_markup=admin_bookings_kb(
                bookings, ctx, master_name, st, has_cancelled=has_cancelled,
            ),
            parse_mode="HTML",
        )


@router.callback_query(F.data.startswith("adm:dt:"))
async def cb_bookings_for_date(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    ctx = call.data.split(":")[2]
    if "." not in ctx:
        ctx = _pack_ctx(ctx)
    await _show_bookings_for_date(call, ctx)
    await call.answer()


# ── bulk cleanup cancelled ────────────────────────────────────


def _ctx_dates(ctx: str) -> tuple[str, str, int | None]:
    """Extract (date_from, date_to, master_id_or_None) from any ctx."""
    key, mid, _st = _unpack_ctx(ctx)
    if key.startswith("R"):
        date_from, date_to = _range_dates(key)
    else:
        date_from = date_to = key
    return date_from, date_to, mid or None


@router.callback_query(F.data.startswith("adm:clnup:"))
async def cb_cleanup_start(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    ctx = call.data.split(":", 2)[2]
    date_from, date_to, master_id = _ctx_dates(ctx)
    count = await bk_repo.count_cancelled_in_context(date_from, date_to, master_id)
    if count == 0:
        await call.answer("Отменённых записей нет", show_alert=True)
        return

    key, mid, _st = _unpack_ctx(ctx)
    if key.startswith("R"):
        scope = f"📋 {key[1:]} дней"
    else:
        scope = f"📅 {fmt_date_human(date.fromisoformat(key))}"
    master_line = ""
    if mid:
        m = await m_repo.get_master_by_id(mid)
        master_line = f"\nМастер: {m['name']}" if m else ""

    text = (
        f"🧹 <b>Очистка отменённых записей</b>\n\n"
        f"Режим: {scope}{master_line}\n\n"
        f"Будет удалено: <b>{count}</b> записей\n\n"
        f"Это действие необратимо."
    )
    await call.message.edit_text(
        text,
        reply_markup=admin_cleanup_confirm_kb(ctx),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:clnup_ok:"))
async def cb_cleanup_confirm(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    ctx = call.data.split(":", 2)[2]
    date_from, date_to, master_id = _ctx_dates(ctx)
    deleted = await bk_repo.delete_cancelled_in_context(date_from, date_to, master_id)
    await call.answer(f"Удалено: {deleted}", show_alert=True)
    await _show_bookings_list(call, ctx)


# ── booking detail ───────────────────────────────────────────


@router.callback_query(F.data.startswith("adm:bk_done:"))
async def cb_bk_done(call: CallbackQuery):
    await _handle_booking_action(call, BookingStatus.COMPLETED)


@router.callback_query(F.data.startswith("adm:bk_cancel:"))
async def cb_bk_cancel(call: CallbackQuery):
    await _handle_booking_action(call, BookingStatus.CANCELLED)


@router.callback_query(F.data.startswith("adm:bk_noshow:"))
async def cb_bk_noshow(call: CallbackQuery):
    await _handle_booking_action(call, BookingStatus.NO_SHOW)


_BK_STATUS_MAP = {
    "awaiting_payment": "💳 ожидает оплаты",
    "confirmed": "✅ подтверждена",
    "pending_confirmation": "⏳ ожидает подтверждения",
    "completed": "✔️ выполнена",
    "no_show": "⚠️ no-show",
    "cancelled": "🚫 отменена",
}


async def _render_booking_detail(call: CallbackQuery, booking_id: int, ctx: str):
    bk = await bk_repo.get_booking_by_id(booking_id)
    if not bk:
        await call.message.edit_text(
            "Запись не найдена.",
            reply_markup=admin_back_kb(_back_to_list_cb(ctx)),
            parse_mode="HTML",
        )
        return
    conf = ""
    if bk["confirmation_status"] == "confirmed":
        conf = "  (клиент подтвердил)"
    elif bk["confirmation_status"] == "pending":
        conf = "  (клиент не подтвердил)"
    client = _client_display(
        bk["client_name"], bk.get("client_username"), bk["telegram_user_id"],
    )
    text = (
        f"📋 <b>Запись #{bk['id']}</b>\n\n"
        f"⏰ {bk['start_time']} – {bk['end_time']}\n"
        f"💇 {bk['service_name']}\n"
        f"👩‍💼 {bk['master_name']}\n"
        f"👤 {client}\n"
        f"📌 {_BK_STATUS_MAP.get(bk['status'], bk['status'])}{conf}"
    )
    await call.message.edit_text(
        text,
        reply_markup=admin_booking_actions_kb(bk["id"], bk["status"], ctx, bk["client_id"]),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("adm:bk:"))
async def cb_booking_detail(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":")[2]
    booking_id, ctx = _parse_bk_payload(payload)
    await _render_booking_detail(call, booking_id, ctx)
    await call.answer()


async def _handle_booking_action(call: CallbackQuery, new_status: BookingStatus):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":")[2]
    booking_id, ctx = _parse_bk_payload(payload)

    bk = await bk_repo.get_booking_by_id(booking_id)
    if bk and bk["status"] == "awaiting_payment" and new_status in (
        BookingStatus.COMPLETED, BookingStatus.NO_SHOW,
    ):
        await call.answer("Действие недоступно для записи со статусом «ожидает оплаты»", show_alert=True)
        return

    ok, msg, status_changed = await bk_repo.admin_set_booking_status(booking_id, new_status)
    if not ok:
        await call.answer(msg, show_alert=True)
        return

    if (
        LOYALTY_ENABLED
        and new_status == BookingStatus.COMPLETED
        and status_changed
    ):
        bk2 = await bk_repo.get_booking_by_id(booking_id)
        if bk2:
            _reward_ok, _reward_msg = await loy_repo.reward_for_completed_booking(
                bk2["client_id"],
                booking_id,
                LOYALTY_REWARD_PER_COMPLETED_BOOKING,
            )
            if not _reward_ok and _reward_msg != "already_rewarded":
                log.warning(
                    "Loyalty reward failed booking=%s client=%s: %s",
                    booking_id, bk2["client_id"], _reward_msg,
                )

    extra = ""
    if new_status == BookingStatus.NO_SHOW:
        bk = await bk_repo.get_booking_by_id(booking_id)
        if bk:
            new_count = await ns_repo.increment_no_show(bk["client_id"])
            auto = await bl_repo.check_auto_blacklist(
                bk["client_id"], bk["telegram_user_id"], new_count,
            )
            extra = f"\nNo-show #{new_count}"
            if auto:
                extra += " → клиент добавлен в blacklist"

    await call.answer(f"Готово{extra}", show_alert=bool(extra))
    await _show_bookings_list(call, ctx)


# ── payment confirm / reject ──────────────────────────────────


def _parse_pay_payload(payload: str) -> tuple[int, str | None]:
    """Parse '{booking_id}' or '{booking_id}.{ctx}' → (booking_id, ctx_or_None)."""
    if "." in payload:
        dot = payload.index(".")
        return int(payload[:dot]), payload[dot + 1:]
    return int(payload), None


@router.callback_query(F.data.startswith("adm:pay_ok:"))
async def cb_payment_confirm(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    booking_id, ctx = _parse_pay_payload(call.data.split(":", 2)[2])
    bk = await bk_repo.get_booking_by_id(booking_id)
    if not bk or bk["status"] != "awaiting_payment":
        await call.answer("Запись уже обработана", show_alert=True)
        return
    ok = await bk_repo.confirm_payment(booking_id)
    if not ok:
        await call.answer("Запись уже обработана", show_alert=True)
        return
    await call.answer("Оплата подтверждена ✅")

    try:
        d_human = fmt_date_human(date.fromisoformat(bk["booking_date"]))
        user_text = PREPAYMENT_CONFIRMED_USER.format(
            service=bk["service_name"],
            master=bk["master_name"],
            date=d_human,
            time=bk["start_time"],
        )
        await call.bot.send_message(
            bk["telegram_user_id"],
            user_text,
            reply_markup=booking_confirm_kb(booking_id),
            parse_mode="HTML",
        )
    except Exception:
        log.warning("Cannot notify user %s about payment confirm", bk["telegram_user_id"])

    if ctx:
        await _show_bookings_list(call, ctx)
    else:
        try:
            await call.message.edit_text(
                call.message.text + "\n\n✅ Оплата подтверждена",
            )
        except Exception:
            pass


@router.callback_query(F.data.startswith("adm:pay_no:"))
async def cb_payment_reject(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    booking_id, ctx = _parse_pay_payload(call.data.split(":", 2)[2])
    bk = await bk_repo.get_booking_by_id(booking_id)
    if not bk or bk["status"] != "awaiting_payment":
        await call.answer("Запись уже обработана", show_alert=True)
        return
    ok = await bk_repo.reject_payment(booking_id)
    if not ok:
        await call.answer("Запись уже обработана", show_alert=True)
        return
    await call.answer("Оплата отклонена")

    try:
        await call.bot.send_message(
            bk["telegram_user_id"],
            PREPAYMENT_REJECTED_USER,
            reply_markup=prepayment_rejected_kb(),
        )
    except Exception:
        log.warning("Cannot notify user %s about payment reject", bk["telegram_user_id"])

    if ctx:
        await _show_bookings_list(call, ctx)
    else:
        try:
            await call.message.edit_text(
                call.message.text + "\n\n❌ Оплата отклонена",
            )
        except Exception:
            pass


# ── reschedule ────────────────────────────────────────────────


def _rs_header(data: dict) -> str:
    old_human = fmt_date_human(date.fromisoformat(data["rs_old_date"]))
    return (
        f"🔁 <b>Перенос записи #{data['rs_booking_id']}</b>\n\n"
        f"Сейчас: {old_human}, {data['rs_old_time']}\n"
        f"💇 {data['rs_service_name']} · 👩‍💼 {data['rs_master_name']}\n"
    )


@router.callback_query(F.data == "adm:rs_cancel")
async def cb_reschedule_cancel(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    data = await state.get_data()
    await state.clear()
    booking_id = data.get("rs_booking_id")
    ctx = data.get("rs_ctx")
    if booking_id and ctx:
        await _render_booking_detail(call, booking_id, ctx)
    else:
        await call.message.edit_text(
            "Перенос отменён.",
            reply_markup=admin_back_kb("adm:bookings"),
            parse_mode="HTML",
        )
    await call.answer()


@router.callback_query(F.data.startswith("adm:rs:"))
async def cb_reschedule_start(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    booking_id, ctx = _parse_bk_payload(payload)

    bk = await bk_repo.get_booking_by_id(booking_id)
    if not bk:
        await call.answer("Запись не найдена", show_alert=True)
        return
    if bk["status"] not in ("confirmed", "pending_confirmation"):
        await call.answer("Перенос доступен только для активных записей", show_alert=True)
        return

    await state.clear()
    await state.set_state(AdminStates.reschedule_date)
    fsm = dict(
        rs_booking_id=booking_id,
        rs_ctx=ctx,
        rs_master_id=bk["master_id"],
        rs_service_id=bk["service_id"],
        rs_duration=bk["duration_minutes"],
        rs_old_date=bk["booking_date"],
        rs_old_time=bk["start_time"],
        rs_old_end=bk["end_time"],
        rs_client_tg_id=bk["telegram_user_id"],
        rs_service_name=bk["service_name"],
        rs_master_name=bk["master_name"],
        rs_client_name=_client_display(
            bk["client_name"], bk.get("client_username"), bk["telegram_user_id"],
        ),
        rs_date_page=0,
    )
    await state.update_data(**fsm)

    text = _rs_header(fsm) + "\nВыберите новую дату:"
    await call.message.edit_text(
        text, reply_markup=admin_reschedule_dates_kb(0), parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(AdminStates.reschedule_date, F.data.startswith("adm:rs_pg:"))
async def cb_reschedule_page(call: CallbackQuery, state: FSMContext):
    page = int(call.data.split(":", 2)[2])
    await state.update_data(rs_date_page=page)
    await call.message.edit_reply_markup(reply_markup=admin_reschedule_dates_kb(page))
    await call.answer()


@router.callback_query(AdminStates.reschedule_date, F.data.startswith("adm:rs_dt:"))
async def cb_reschedule_date(call: CallbackQuery, state: FSMContext):
    chosen = call.data.split(":", 2)[2]
    data = await state.get_data()

    slots = await generate_available_slots(
        data["rs_master_id"],
        date.fromisoformat(chosen),
        data["rs_duration"],
        exclude_booking_id=data["rs_booking_id"],
    )
    if not slots:
        await call.answer("На эту дату нет свободных слотов", show_alert=True)
        return

    await state.update_data(rs_new_date=chosen)
    await state.set_state(AdminStates.reschedule_time)

    human = fmt_date_human(date.fromisoformat(chosen))
    text = _rs_header(data) + f"\n📅 {human}\n\nВыберите новое время:"
    await call.message.edit_text(
        text, reply_markup=admin_reschedule_times_kb(slots), parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(AdminStates.reschedule_time, F.data == "adm:rs_back_dates")
async def cb_reschedule_back_dates(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.set_state(AdminStates.reschedule_date)
    page = data.get("rs_date_page", 0)
    text = _rs_header(data) + "\nВыберите новую дату:"
    await call.message.edit_text(
        text, reply_markup=admin_reschedule_dates_kb(page), parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(AdminStates.reschedule_time, F.data == "adm:rs_back_times")
async def cb_reschedule_back_times(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    new_date = data.get("rs_new_date")
    if not new_date:
        await state.set_state(AdminStates.reschedule_date)
        text = _rs_header(data) + "\nВыберите новую дату:"
        await call.message.edit_text(
            text, reply_markup=admin_reschedule_dates_kb(0), parse_mode="HTML",
        )
        await call.answer()
        return

    slots = await generate_available_slots(
        data["rs_master_id"],
        date.fromisoformat(new_date),
        data["rs_duration"],
        exclude_booking_id=data["rs_booking_id"],
    )
    if not slots:
        await call.answer("На эту дату больше нет слотов", show_alert=True)
        return

    human = fmt_date_human(date.fromisoformat(new_date))
    text = _rs_header(data) + f"\n📅 {human}\n\nВыберите новое время:"
    await call.message.edit_text(
        text, reply_markup=admin_reschedule_times_kb(slots), parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(AdminStates.reschedule_time, F.data.startswith("adm:rs_tm:"))
async def cb_reschedule_time(call: CallbackQuery, state: FSMContext):
    new_time = call.data.split(":", 2)[2]
    data = await state.get_data()
    new_date = data["rs_new_date"]

    if new_date == data["rs_old_date"] and new_time == data["rs_old_time"]:
        await call.answer(
            "Запись уже стоит на это время. Выберите другой слот.",
            show_alert=True,
        )
        return

    new_end = add_minutes_to_time_str(new_time, data["rs_duration"])
    await state.update_data(rs_new_time=new_time, rs_new_end=new_end)

    old_human = fmt_date_human(date.fromisoformat(data["rs_old_date"]))
    new_human = fmt_date_human(date.fromisoformat(new_date))

    text = (
        f"🔁 <b>Перенос записи #{data['rs_booking_id']}</b>\n\n"
        f"Было: {old_human}, {data['rs_old_time']}–{data['rs_old_end']}\n"
        f"Стало: {new_human}, {new_time}–{new_end}\n\n"
        f"💇 {data['rs_service_name']}\n"
        f"👩‍💼 {data['rs_master_name']}\n"
        f"👤 {data['rs_client_name']}"
    )
    await call.message.edit_text(
        text, reply_markup=admin_reschedule_confirm_kb(), parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(AdminStates.reschedule_time, F.data == "adm:rs_ok")
async def cb_reschedule_ok(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    data = await state.get_data()
    booking_id = data["rs_booking_id"]
    new_date = data["rs_new_date"]
    new_time = data["rs_new_time"]
    new_end = data["rs_new_end"]
    old_date = data["rs_old_date"]
    old_time = data["rs_old_time"]
    ctx = data["rs_ctx"]

    if new_date == old_date and new_time == old_time:
        await call.answer("Запись уже стоит на это время", show_alert=True)
        return

    ok = await bk_repo.reschedule_booking(
        booking_id, new_date, new_time, new_end, old_date, old_time,
    )
    if not ok:
        await call.answer(
            "Не удалось перенести запись. Возможно, слот уже занят.",
            show_alert=True,
        )
        await state.clear()
        return

    await state.clear()

    notify_failed = False
    try:
        new_human = fmt_date_human(date.fromisoformat(new_date))
        msg_text = BOOKING_RESCHEDULED_USER.format(
            service=data["rs_service_name"],
            master=data["rs_master_name"],
            date=new_human,
            time=new_time,
        )
        await call.bot.send_message(
            data["rs_client_tg_id"],
            msg_text,
            reply_markup=booking_confirm_kb(booking_id),
            parse_mode="HTML",
        )
    except Exception:
        log.exception(
            "Failed to notify client %s about reschedule of booking %s",
            data["rs_client_tg_id"], booking_id,
        )
        notify_failed = True

    if notify_failed:
        await call.answer(
            "Перенос сохранён, но уведомить клиента не удалось",
            show_alert=True,
        )
    else:
        await call.answer("Запись перенесена ✅")

    await _show_bookings_list(call, ctx)


# ══════════════════════════════════════════════════════════════
# MASTERS
# ══════════════════════════════════════════════════════════════


# ── master list ──────────────────────────────────────────────


@router.callback_query(F.data == "adm:masters")
async def cb_masters(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    masters = await m_repo.list_all_masters()
    text = "👩‍💼 <b>Мастера</b>" if masters else "👩‍💼 Мастеров пока нет."
    await call.message.edit_text(
        text, reply_markup=admin_masters_kb(masters), parse_mode="HTML",
    )
    await call.answer()


# ── master card ──────────────────────────────────────────────


@router.callback_query(F.data.startswith("adm:m_info:"))
async def cb_master_info(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    master_id = int(call.data.split(":")[2])
    result = await _build_master_card(master_id)
    if not result:
        await call.answer("Мастер не найден", show_alert=True)
        return
    text, kb = result
    await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await call.answer()


# ── activate / deactivate ────────────────────────────────────


@router.callback_query(F.data.startswith("adm:m_on:"))
async def cb_master_on(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    master_id = int(call.data.split(":")[2])
    await m_repo.set_master_active(master_id, True)
    await call.answer("Мастер активирован")
    result = await _build_master_card(master_id)
    if result:
        text, kb = result
        await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("adm:m_off:"))
async def cb_master_off(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    master_id = int(call.data.split(":")[2])
    await m_repo.set_master_active(master_id, False)
    await call.answer("Мастер деактивирован")
    result = await _build_master_card(master_id)
    if result:
        text, kb = result
        await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")


# ── add master FSM ───────────────────────────────────────────


@router.callback_query(F.data == "adm:m_add")
async def cb_master_add_start(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.set_state(AdminStates.adding_master_name)
    await call.message.edit_text(
        "Введите имя нового мастера:",
        reply_markup=admin_cancel_fsm_kb("adm:masters"),
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.adding_master_name)
async def fsm_master_name(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    name = message.text.strip() if message.text else ""
    if not name:
        await message.answer(
            "Имя не может быть пустым. Попробуйте ещё раз:",
            reply_markup=admin_cancel_fsm_kb("adm:masters"),
        )
        return
    if await m_repo.master_name_exists(name):
        await message.answer(
            f"Мастер с именем «{name}» уже существует.\nВведите другое имя:",
            reply_markup=admin_cancel_fsm_kb("adm:masters"),
        )
        return
    await state.update_data(master_name=name)
    await state.set_state(AdminStates.adding_master_sort)
    await message.answer(
        f"Имя: <b>{name}</b>\n\nВведите sort_order (число) или нажмите Пропустить:",
        reply_markup=admin_skip_sort_kb(),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "adm:skip_sort", AdminStates.adding_master_sort)
async def fsm_master_skip_sort(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    name = data["master_name"]
    new_id = await m_repo.create_master(name, 0)
    await state.clear()
    await call.message.edit_text(
        f"✅ Мастер <b>{name}</b> добавлен (id: {new_id})",
        parse_mode="HTML",
        reply_markup=admin_back_kb("adm:masters"),
    )
    await call.answer()


@router.message(AdminStates.adding_master_sort)
async def fsm_master_sort(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(
            "Нужно целое число. Попробуйте ещё раз или нажмите Пропустить:",
            reply_markup=admin_skip_sort_kb(),
        )
        return
    sort_order = int(raw)
    data = await state.get_data()
    name = data["master_name"]
    new_id = await m_repo.create_master(name, sort_order)
    await state.clear()
    await message.answer(
        f"✅ Мастер <b>{name}</b> добавлен (id: {new_id}, sort: {sort_order})",
        parse_mode="HTML",
        reply_markup=admin_back_kb("adm:masters"),
    )


# ── master services ──────────────────────────────────────────


@router.callback_query(F.data.startswith("adm:m_svc_t:"))
async def cb_master_svc_toggle(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    parts = call.data.split(":")
    master_id = int(parts[2])
    service_id = int(parts[3])

    assigned_ids = await svc_repo.list_service_ids_for_master(master_id)
    is_assigned = service_id in assigned_ids

    if is_assigned:
        has_bk = await bk_repo.has_future_bookings_for_master_service(
            master_id, service_id,
        )
        if has_bk:
            await call.answer(
                "Нельзя снять — есть будущие записи по этой услуге. "
                "Сначала отмените или завершите их.",
                show_alert=True,
            )
            return

    await svc_repo.toggle_master_service(master_id, service_id, is_assigned)
    all_services = await svc_repo.list_active_services()
    new_assigned = await svc_repo.list_service_ids_for_master(master_id)
    await call.message.edit_reply_markup(
        reply_markup=admin_master_services_kb(master_id, all_services, new_assigned),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:m_svc:"))
async def cb_master_services(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    master_id = int(call.data.split(":")[2])
    m = await m_repo.get_master_by_id(master_id)
    if not m:
        await call.answer("Мастер не найден", show_alert=True)
        return
    all_services = await svc_repo.list_active_services()
    assigned_ids = await svc_repo.list_service_ids_for_master(master_id)
    await call.message.edit_text(
        f"🛠 Услуги — <b>{m['name']}</b>",
        reply_markup=admin_master_services_kb(master_id, all_services, assigned_ids),
        parse_mode="HTML",
    )
    await call.answer()


# ── master schedule ──────────────────────────────────────────


@router.callback_query(F.data.startswith("adm:m_sch_e:"))
async def cb_master_sch_edit(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    parts = call.data.split(":")
    master_id = int(parts[2])
    weekday = int(parts[3])
    await state.set_state(AdminStates.schedule_start_time)
    await state.update_data(master_id=master_id, weekday=weekday)
    wd_name = WEEKDAY_FULL[weekday]
    await call.message.edit_text(
        f"🕒 <b>{wd_name}</b>\n\nВведите время начала работы (HH:MM):",
        reply_markup=admin_cancel_fsm_kb(f"adm:m_sch:{master_id}"),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:m_sch_x:"))
async def cb_master_sch_delete(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    parts = call.data.split(":")
    master_id = int(parts[2])
    weekday = int(parts[3])

    has_bk = await bk_repo.has_future_bookings_for_master_weekday(master_id, weekday)
    if has_bk:
        wd_name = WEEKDAY_FULL[weekday]
        await call.answer(
            f"Нельзя убрать {wd_name} — есть будущие записи на этот день. "
            "Сначала отмените или завершите их.",
            show_alert=True,
        )
        return

    await sch_repo.delete_weekly_schedule(master_id, weekday)
    await call.answer("Расписание удалено")
    schedule = await sch_repo.list_weekly_schedule(master_id)
    m = await m_repo.get_master_by_id(master_id)
    name = m["name"] if m else "?"
    await call.message.edit_text(
        f"🕒 Расписание — <b>{name}</b>",
        reply_markup=admin_master_schedule_kb(master_id, schedule),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("adm:m_sch_d:"))
async def cb_master_sch_day(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    parts = call.data.split(":")
    master_id = int(parts[2])
    weekday = int(parts[3])

    schedule = await sch_repo.list_weekly_schedule(master_id)
    day_sch = next((s for s in schedule if s["weekday"] == weekday), None)
    m = await m_repo.get_master_by_id(master_id)
    name = m["name"] if m else "?"
    wd_name = WEEKDAY_FULL[weekday]

    if day_sch:
        info = f"{day_sch['work_start']}–{day_sch['work_end']}"
    else:
        info = "выходной"

    await call.message.edit_text(
        f"🕒 <b>{name}</b> — {wd_name}\nСейчас: {info}",
        reply_markup=admin_master_schedule_day_kb(master_id, weekday, day_sch is not None),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:m_sch:"))
async def cb_master_schedule(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    master_id = int(call.data.split(":")[2])
    schedule = await sch_repo.list_weekly_schedule(master_id)
    m = await m_repo.get_master_by_id(master_id)
    name = m["name"] if m else "?"
    await call.message.edit_text(
        f"🕒 Расписание — <b>{name}</b>",
        reply_markup=admin_master_schedule_kb(master_id, schedule),
        parse_mode="HTML",
    )
    await call.answer()


# ── schedule FSM ─────────────────────────────────────────────


@router.message(AdminStates.schedule_start_time)
async def fsm_schedule_start(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    master_id = data["master_id"]

    start_str = _parse_time(message.text or "")
    if not start_str:
        await message.answer(
            "Неверный формат. Введите время начала (HH:MM):",
            reply_markup=admin_cancel_fsm_kb(f"adm:m_sch:{master_id}"),
        )
        return

    await state.update_data(sch_start=start_str)
    await state.set_state(AdminStates.schedule_end_time)
    await message.answer(
        f"Начало: {start_str}\nВведите время окончания (HH:MM):",
        reply_markup=admin_cancel_fsm_kb(f"adm:m_sch:{master_id}"),
    )


@router.message(AdminStates.schedule_end_time)
async def fsm_schedule_end(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    master_id = data["master_id"]
    weekday = data["weekday"]
    start_str = data["sch_start"]

    end_str = _parse_time(message.text or "")
    if not end_str:
        await message.answer(
            "Неверный формат. Введите время окончания (HH:MM):",
            reply_markup=admin_cancel_fsm_kb(f"adm:m_sch:{master_id}"),
        )
        return

    if _time_to_minutes(end_str) <= _time_to_minutes(start_str):
        await message.answer(
            "Время окончания должно быть позже начала. Попробуйте ещё раз:",
            reply_markup=admin_cancel_fsm_kb(f"adm:m_sch:{master_id}"),
        )
        return

    await sch_repo.upsert_weekly_schedule(master_id, weekday, start_str, end_str)
    await state.clear()

    schedule = await sch_repo.list_weekly_schedule(master_id)
    m = await m_repo.get_master_by_id(master_id)
    name = m["name"] if m else "?"
    await message.answer(
        f"✅ Сохранено: {WEEKDAY_FULL[weekday]} {start_str}–{end_str}\n\n"
        f"🕒 Расписание — <b>{name}</b>",
        reply_markup=admin_master_schedule_kb(master_id, schedule),
        parse_mode="HTML",
    )


# ── master breaks ────────────────────────────────────────────


@router.callback_query(F.data.startswith("adm:m_brk_a:"))
async def cb_master_brk_add(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    master_id = int(call.data.split(":")[2])
    schedule = await sch_repo.list_weekly_schedule(master_id)
    working_wds = {s["weekday"] for s in schedule}
    if not working_wds:
        await call.answer(
            "Сначала настройте расписание — нет рабочих дней.", show_alert=True,
        )
        return
    m = await m_repo.get_master_by_id(master_id)
    name = m["name"] if m else "?"
    await call.message.edit_text(
        f"☕ Новый перерыв — <b>{name}</b>\n\nВыберите день недели:",
        reply_markup=admin_weekday_picker_kb(master_id, working_wds),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:m_brk_d:"))
async def cb_master_brk_del(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    parts = call.data.split(":")
    break_id = int(parts[2])
    master_id = int(parts[3])
    await sch_repo.delete_break(break_id)
    await call.answer("Перерыв удалён")

    breaks = await sch_repo.list_breaks_for_master(master_id)
    m = await m_repo.get_master_by_id(master_id)
    name = m["name"] if m else "?"
    await call.message.edit_text(
        f"☕ Перерывы — <b>{name}</b>"
        + (f"\n\nВсего: {len(breaks)}" if breaks else "\n\nПерерывов нет."),
        reply_markup=admin_master_breaks_kb(master_id, breaks),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("adm:m_brk_w:"))
async def cb_master_brk_weekday(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    parts = call.data.split(":")
    master_id = int(parts[2])
    weekday = int(parts[3])

    await state.set_state(AdminStates.break_start_time)
    await state.update_data(master_id=master_id, weekday=weekday)

    schedule = await sch_repo.list_weekly_schedule(master_id)
    day_sch = next((s for s in schedule if s["weekday"] == weekday), None)
    window = f" ({day_sch['work_start']}–{day_sch['work_end']})" if day_sch else ""

    await call.message.edit_text(
        f"☕ {WEEKDAY_FULL[weekday]}{window}\n\nВведите время начала перерыва (HH:MM):",
        reply_markup=admin_cancel_fsm_kb(f"adm:m_brk:{master_id}"),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:m_brk:"))
async def cb_master_breaks(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    master_id = int(call.data.split(":")[2])
    breaks = await sch_repo.list_breaks_for_master(master_id)
    m = await m_repo.get_master_by_id(master_id)
    name = m["name"] if m else "?"
    await call.message.edit_text(
        f"☕ Перерывы — <b>{name}</b>"
        + (f"\n\nВсего: {len(breaks)}" if breaks else "\n\nПерерывов нет."),
        reply_markup=admin_master_breaks_kb(master_id, breaks),
        parse_mode="HTML",
    )
    await call.answer()


# ── break FSM ────────────────────────────────────────────────


@router.message(AdminStates.break_start_time)
async def fsm_break_start(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    master_id = data["master_id"]
    weekday = data["weekday"]

    start_str = _parse_time(message.text or "")
    if not start_str:
        await message.answer(
            "Неверный формат. Введите время начала (HH:MM):",
            reply_markup=admin_cancel_fsm_kb(f"adm:m_brk:{master_id}"),
        )
        return

    schedule = await sch_repo.list_weekly_schedule(master_id)
    day_sch = next((s for s in schedule if s["weekday"] == weekday), None)
    if not day_sch:
        await state.clear()
        await message.answer(
            "Расписание для этого дня было удалено.",
            reply_markup=admin_back_kb(f"adm:m_brk:{master_id}"),
        )
        return

    start_min = _time_to_minutes(start_str)
    ws = _time_to_minutes(day_sch["work_start"])
    we = _time_to_minutes(day_sch["work_end"])

    if start_min < ws or start_min >= we:
        await message.answer(
            f"Время начала должно быть в рамках рабочего дня "
            f"({day_sch['work_start']}–{day_sch['work_end']}).\n"
            "Введите время начала:",
            reply_markup=admin_cancel_fsm_kb(f"adm:m_brk:{master_id}"),
        )
        return

    await state.update_data(break_start=start_str)
    await state.set_state(AdminStates.break_end_time)
    await message.answer(
        f"Начало: {start_str}\nВведите время окончания перерыва (HH:MM):",
        reply_markup=admin_cancel_fsm_kb(f"adm:m_brk:{master_id}"),
    )


@router.message(AdminStates.break_end_time)
async def fsm_break_end(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    master_id = data["master_id"]
    weekday = data["weekday"]
    start_str = data["break_start"]

    end_str = _parse_time(message.text or "")
    if not end_str:
        await message.answer(
            "Неверный формат. Введите время окончания (HH:MM):",
            reply_markup=admin_cancel_fsm_kb(f"adm:m_brk:{master_id}"),
        )
        return

    start_min = _time_to_minutes(start_str)
    end_min = _time_to_minutes(end_str)

    if end_min <= start_min:
        await message.answer(
            "Время окончания должно быть позже начала. Попробуйте ещё раз:",
            reply_markup=admin_cancel_fsm_kb(f"adm:m_brk:{master_id}"),
        )
        return

    schedule = await sch_repo.list_weekly_schedule(master_id)
    day_sch = next((s for s in schedule if s["weekday"] == weekday), None)
    if not day_sch:
        await state.clear()
        await message.answer(
            "Расписание для этого дня было удалено.",
            reply_markup=admin_back_kb(f"adm:m_brk:{master_id}"),
        )
        return

    we = _time_to_minutes(day_sch["work_end"])
    if end_min > we:
        await message.answer(
            f"Окончание выходит за рамки рабочего дня (до {day_sch['work_end']}).\n"
            "Введите время окончания:",
            reply_markup=admin_cancel_fsm_kb(f"adm:m_brk:{master_id}"),
        )
        return

    breaks = await sch_repo.list_breaks_for_master(master_id)
    for b in breaks:
        if b["weekday"] != weekday:
            continue
        b_start = _time_to_minutes(b["break_start"])
        b_end = _time_to_minutes(b["break_end"])
        if start_min < b_end and end_min > b_start:
            await message.answer(
                f"Пересечение с перерывом {b['break_start']}–{b['break_end']}.\n"
                "Введите другое время окончания:",
                reply_markup=admin_cancel_fsm_kb(f"adm:m_brk:{master_id}"),
            )
            return

    await sch_repo.add_weekly_break(master_id, weekday, start_str, end_str)
    await state.clear()

    breaks = await sch_repo.list_breaks_for_master(master_id)
    m = await m_repo.get_master_by_id(master_id)
    name = m["name"] if m else "?"
    await message.answer(
        f"✅ Перерыв добавлен: {WEEKDAY_FULL[weekday]} {start_str}–{end_str}\n\n"
        f"☕ Перерывы — <b>{name}</b>",
        reply_markup=admin_master_breaks_kb(master_id, breaks),
        parse_mode="HTML",
    )


# ── master sort order ────────────────────────────────────────


@router.callback_query(F.data.startswith("adm:m_sort:"))
async def cb_master_sort_start(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    master_id = int(call.data.split(":")[2])
    m = await m_repo.get_master_by_id(master_id)
    if not m:
        await call.answer("Мастер не найден", show_alert=True)
        return
    await state.set_state(AdminStates.editing_sort_order)
    await state.update_data(master_id=master_id)
    await call.message.edit_text(
        f"🔢 <b>{m['name']}</b>\n\nТекущий sort order: {m['sort_order']}\n\n"
        "Введите новое значение (целое число):",
        reply_markup=admin_cancel_fsm_kb(f"adm:m_info:{master_id}"),
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.editing_sort_order)
async def fsm_sort_value(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    master_id = data["master_id"]

    raw = (message.text or "").strip()
    if not raw.lstrip("-").isdigit():
        await message.answer(
            "Нужно целое число. Попробуйте ещё раз:",
            reply_markup=admin_cancel_fsm_kb(f"adm:m_info:{master_id}"),
        )
        return

    sort_order = int(raw)
    await m_repo.update_sort_order(master_id, sort_order)
    await state.clear()

    result = await _build_master_card(master_id)
    if result:
        text, kb = result
        await message.answer(
            f"✅ Sort order обновлён: {sort_order}\n\n{text}",
            reply_markup=kb,
            parse_mode="HTML",
        )
    else:
        await message.answer(
            "Мастер не найден.", reply_markup=admin_back_kb("adm:masters"),
        )


# ══════════════════════════════════════════════════════════════
# SERVICES CATALOG
# ══════════════════════════════════════════════════════════════

_SVC_DUR_MIN = 5
_SVC_DUR_MAX = 600


async def _build_service_card(service_id: int):
    s = await svc_repo.get_service_admin(service_id)
    if not s:
        return None
    status = "🟢 активна" if s["active"] else "⏸ неактивна"
    emoji = s.get("emoji") or "💆"
    text = (
        f"{emoji} <b>{s['name']}</b>\n\n"
        f"Длительность: {s['duration_minutes']} мин\n"
        f"Статус: {status}"
    )
    kb = admin_service_card_kb(service_id, bool(s["active"]))
    return text, kb


# ── service list ──────────────────────────────────────────────


@router.callback_query(F.data == "adm:services")
async def cb_services(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    services = await svc_repo.list_all_services_admin()
    text = "💆 <b>Услуги</b>" if services else "💆 Услуг пока нет."
    await call.message.edit_text(
        text, reply_markup=admin_services_kb(services), parse_mode="HTML",
    )
    await call.answer()


# ── service card ──────────────────────────────────────────────


@router.callback_query(F.data.startswith("adm:svc_info:"))
async def cb_service_info(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    service_id = int(call.data.split(":")[2])
    result = await _build_service_card(service_id)
    if not result:
        await call.answer("Услуга не найдена", show_alert=True)
        return
    text, kb = result
    await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await call.answer()


# ── activate / deactivate ────────────────────────────────────


@router.callback_query(F.data.startswith("adm:svc_on:"))
async def cb_service_on(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    service_id = int(call.data.split(":")[2])
    await svc_repo.set_service_active(service_id, True)
    await call.answer("Услуга активирована")
    result = await _build_service_card(service_id)
    if result:
        text, kb = result
        await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("adm:svc_off:"))
async def cb_service_off(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    service_id = int(call.data.split(":")[2])
    await svc_repo.set_service_active(service_id, False)
    await call.answer("Услуга деактивирована")
    result = await _build_service_card(service_id)
    if result:
        text, kb = result
        await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")


# ── add service FSM ──────────────────────────────────────────


@router.callback_query(F.data == "adm:svc_add")
async def cb_service_add_start(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.set_state(AdminStates.adding_service_name)
    await call.message.edit_text(
        "Введите название новой услуги:",
        reply_markup=admin_cancel_fsm_kb("adm:services"),
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.adding_service_name)
async def fsm_service_name(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    name = (message.text or "").strip()
    if not name:
        await message.answer(
            "Название не может быть пустым. Попробуйте ещё раз:",
            reply_markup=admin_cancel_fsm_kb("adm:services"),
        )
        return
    if len(name) > 100:
        await message.answer(
            "Слишком длинное название (макс. 100 символов). Попробуйте ещё раз:",
            reply_markup=admin_cancel_fsm_kb("adm:services"),
        )
        return
    if await svc_repo.service_name_exists(name):
        await message.answer(
            f"Услуга с названием «{name}» уже существует.\nВведите другое:",
            reply_markup=admin_cancel_fsm_kb("adm:services"),
        )
        return
    await state.update_data(svc_name=name)
    await state.set_state(AdminStates.adding_service_duration)
    await message.answer(
        f"Название: <b>{name}</b>\n\n"
        f"Введите длительность в минутах ({_SVC_DUR_MIN}–{_SVC_DUR_MAX}):",
        reply_markup=admin_cancel_fsm_kb("adm:services"),
        parse_mode="HTML",
    )


@router.message(AdminStates.adding_service_duration)
async def fsm_service_duration(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(
            f"Нужно целое число ({_SVC_DUR_MIN}–{_SVC_DUR_MAX}). Попробуйте ещё раз:",
            reply_markup=admin_cancel_fsm_kb("adm:services"),
        )
        return
    dur = int(raw)
    if dur < _SVC_DUR_MIN or dur > _SVC_DUR_MAX:
        await message.answer(
            f"Длительность должна быть от {_SVC_DUR_MIN} до {_SVC_DUR_MAX} мин.",
            reply_markup=admin_cancel_fsm_kb("adm:services"),
        )
        return
    data = await state.get_data()
    name = data["svc_name"]
    new_id = await svc_repo.create_service(name, dur)
    await state.clear()

    services = await svc_repo.list_all_services_admin()
    await message.answer(
        f"✅ Услуга <b>{name}</b> добавлена (id: {new_id}, {dur} мин)\n\n"
        "💆 <b>Услуги</b>",
        reply_markup=admin_services_kb(services),
        parse_mode="HTML",
    )


# ── edit service name FSM ────────────────────────────────────


@router.callback_query(F.data.startswith("adm:svc_ename:"))
async def cb_service_edit_name(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    service_id = int(call.data.split(":")[2])
    s = await svc_repo.get_service_admin(service_id)
    if not s:
        await call.answer("Услуга не найдена", show_alert=True)
        return
    await state.set_state(AdminStates.editing_service_name)
    await state.update_data(svc_edit_id=service_id)
    await call.message.edit_text(
        f"Текущее название: <b>{s['name']}</b>\n\nВведите новое название:",
        reply_markup=admin_cancel_fsm_kb(f"adm:svc_info:{service_id}"),
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.editing_service_name)
async def fsm_edit_service_name(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    service_id = data["svc_edit_id"]

    name = (message.text or "").strip()
    if not name:
        await message.answer(
            "Название не может быть пустым. Попробуйте ещё раз:",
            reply_markup=admin_cancel_fsm_kb(f"adm:svc_info:{service_id}"),
        )
        return
    if len(name) > 100:
        await message.answer(
            "Слишком длинное название (макс. 100 символов). Попробуйте ещё раз:",
            reply_markup=admin_cancel_fsm_kb(f"adm:svc_info:{service_id}"),
        )
        return
    if await svc_repo.service_name_exists(name, exclude_id=service_id):
        await message.answer(
            f"Услуга с названием «{name}» уже существует.\nВведите другое:",
            reply_markup=admin_cancel_fsm_kb(f"adm:svc_info:{service_id}"),
        )
        return

    await svc_repo.update_service_name(service_id, name)
    await state.clear()

    result = await _build_service_card(service_id)
    if result:
        text, kb = result
        await message.answer(
            f"✅ Название обновлено\n\n{text}",
            reply_markup=kb,
            parse_mode="HTML",
        )
    else:
        await message.answer(
            "Услуга не найдена.", reply_markup=admin_back_kb("adm:services"),
        )


# ── edit service duration FSM ────────────────────────────────


@router.callback_query(F.data.startswith("adm:svc_edur:"))
async def cb_service_edit_dur(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    service_id = int(call.data.split(":")[2])
    s = await svc_repo.get_service_admin(service_id)
    if not s:
        await call.answer("Услуга не найдена", show_alert=True)
        return
    await state.set_state(AdminStates.editing_service_duration)
    await state.update_data(svc_edit_id=service_id)
    await call.message.edit_text(
        f"💆 <b>{s['name']}</b>\n"
        f"Текущая длительность: {s['duration_minutes']} мин\n\n"
        f"Введите новую длительность ({_SVC_DUR_MIN}–{_SVC_DUR_MAX} мин):",
        reply_markup=admin_cancel_fsm_kb(f"adm:svc_info:{service_id}"),
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.editing_service_duration)
async def fsm_edit_service_duration(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    service_id = data["svc_edit_id"]

    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(
            f"Нужно целое число ({_SVC_DUR_MIN}–{_SVC_DUR_MAX}). Попробуйте ещё раз:",
            reply_markup=admin_cancel_fsm_kb(f"adm:svc_info:{service_id}"),
        )
        return
    dur = int(raw)
    if dur < _SVC_DUR_MIN or dur > _SVC_DUR_MAX:
        await message.answer(
            f"Длительность должна быть от {_SVC_DUR_MIN} до {_SVC_DUR_MAX} мин.",
            reply_markup=admin_cancel_fsm_kb(f"adm:svc_info:{service_id}"),
        )
        return

    await svc_repo.update_service_duration(service_id, dur)
    await state.clear()

    result = await _build_service_card(service_id)
    if result:
        text, kb = result
        await message.answer(
            f"✅ Длительность обновлена: {dur} мин\n\n{text}",
            reply_markup=kb,
            parse_mode="HTML",
        )
    else:
        await message.answer(
            "Услуга не найдена.", reply_markup=admin_back_kb("adm:services"),
        )


# ══════════════════════════════════════════════════════════════
# BLACKLIST
# ══════════════════════════════════════════════════════════════


@router.callback_query(F.data == "adm:bl")
async def cb_blacklist(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    entries = await bl_repo.list_active_blacklist()
    text = "🚫 <b>Blacklist</b>" if entries else "🚫 Blacklist пуст."
    await call.message.edit_text(
        text, reply_markup=admin_blacklist_kb(entries), parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:bl_info:"))
async def cb_bl_entry_info(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    tg_id = int(call.data.split(":")[2])
    entry = await bl_repo.get_blacklist_entry(tg_id)
    if not entry:
        await call.answer("Запись не найдена", show_alert=True)
        return
    client = await cl_repo.get_client_by_telegram_id(tg_id)
    name = _client_display(
        client.get("full_name") if client else None,
        client.get("username") if client else None,
        tg_id,
    )
    text = (
        f"🚫 <b>Blacklist</b>\n\n"
        f"👤 {name}\n"
        f"ID: {tg_id}\n"
        f"Причина: {entry.get('reason', '—')}\n"
        f"Добавлен: {entry.get('created_at', '—')[:10]}"
    )
    await call.message.edit_text(
        text, reply_markup=admin_bl_entry_kb(tg_id), parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:bl_rm:"))
async def cb_bl_remove(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    tg_id = int(call.data.split(":")[2])
    ok = await bl_repo.remove_from_blacklist(tg_id)
    await call.answer("Разблокирован" if ok else "Не удалось", show_alert=True)
    entries = await bl_repo.list_active_blacklist()
    text = "🚫 <b>Blacklist</b>" if entries else "🚫 Blacklist пуст."
    await call.message.edit_text(
        text, reply_markup=admin_blacklist_kb(entries), parse_mode="HTML",
    )


# ── add to blacklist FSM ────────────────────────────────────


@router.callback_query(F.data == "adm:bl_add")
async def cb_bl_add_start(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.set_state(AdminStates.blacklist_add_id)
    await call.message.edit_text(
        "Введите Telegram ID клиента:",
        reply_markup=admin_cancel_fsm_kb("adm:bl"),
    )
    await call.answer()


@router.message(AdminStates.blacklist_add_id)
async def fsm_bl_add(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(
            "Нужен числовой Telegram ID. Попробуйте ещё раз:",
            reply_markup=admin_cancel_fsm_kb("adm:bl"),
        )
        return
    tg_id = int(raw)
    client = await cl_repo.get_client_by_telegram_id(tg_id)
    if not client:
        await message.answer(
            f"Клиент с ID {tg_id} не найден в базе.\nВведите другой ID:",
            reply_markup=admin_cancel_fsm_kb("adm:bl"),
        )
        return
    await bl_repo.add_to_blacklist(client["id"], tg_id, "manual_admin")
    await state.clear()
    name = _client_display(client.get("full_name"), client.get("username"), tg_id)
    await message.answer(
        f"🚫 {name} добавлен в blacklist.",
        reply_markup=admin_back_kb("adm:bl"),
        parse_mode="HTML",
    )


# ══════════════════════════════════════════════════════════════
# NO-SHOW
# ══════════════════════════════════════════════════════════════


@router.callback_query(F.data == "adm:noshow")
async def cb_noshow(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    entries = await ns_repo.list_no_show_top()
    text = "⚠️ <b>No-show</b>" if entries else "⚠️ Нет данных о no-show."
    await call.message.edit_text(
        text, reply_markup=admin_noshow_kb(entries), parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:ns_info:"))
async def cb_ns_info(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    client_id = int(call.data.split(":")[2])
    stats = await ns_repo.get_no_show_stats(client_id)
    client = await cl_repo.get_client_by_id(client_id)
    if not client:
        await call.answer("Клиент не найден", show_alert=True)
        return

    name = _client_display(client.get("full_name"), client.get("username"), client["telegram_user_id"])
    is_bl = await bl_repo.is_blacklisted(client["telegram_user_id"])
    text = (
        f"⚠️ <b>No-show: {name}</b>\n\n"
        f"No-show: {stats['no_show_count']}\n"
        f"Поздних отмен: {stats['cancelled_late_count']}\n"
        f"Blacklist: {'да' if is_bl else 'нет'}"
    )
    await call.message.edit_text(
        text, reply_markup=admin_ns_info_kb(client_id), parse_mode="HTML",
    )
    await call.answer()


# ── manual no-show FSM ──────────────────────────────────────


@router.callback_query(F.data == "adm:ns_add")
async def cb_ns_add_start(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.set_state(AdminStates.noshow_add_id)
    await call.message.edit_text(
        "Введите Telegram ID клиента для отметки no-show:",
        reply_markup=admin_cancel_fsm_kb("adm:noshow"),
    )
    await call.answer()


@router.message(AdminStates.noshow_add_id)
async def fsm_ns_add(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(
            "Нужен числовой Telegram ID. Попробуйте ещё раз:",
            reply_markup=admin_cancel_fsm_kb("adm:noshow"),
        )
        return
    tg_id = int(raw)
    client = await cl_repo.get_client_by_telegram_id(tg_id)
    if not client:
        await message.answer(
            f"Клиент с ID {tg_id} не найден в базе.\nВведите другой ID:",
            reply_markup=admin_cancel_fsm_kb("adm:noshow"),
        )
        return

    new_count = await ns_repo.increment_no_show(client["id"])
    auto = await bl_repo.check_auto_blacklist(client["id"], tg_id, new_count)
    name = _client_display(client.get("full_name"), client.get("username"), tg_id)
    text = f"⚠️ {name}: no-show #{new_count}"
    if auto:
        text += "\n🚫 Клиент автоматически добавлен в blacklist"
    await state.clear()
    await message.answer(text, reply_markup=admin_back_kb("adm:noshow"), parse_mode="HTML")


# ══════════════════════════════════════════════════════════════
# CLIENT CARD
# ══════════════════════════════════════════════════════════════


_BL_REASON_LABELS = {
    "manual_admin": "вручную",
    "auto_blacklist_no_show_threshold": "авто: порог no-show",
}


def _parse_cl_payload(payload: str) -> tuple[int, str]:
    dot = payload.index(".")
    return int(payload[:dot]), payload[dot + 1:]


def _src_to_back_cb(src: str) -> str:
    if src.startswith("bk:"):
        return f"adm:bk:{src[3:]}"
    if src.startswith("pay:"):
        return "adm:bookings"
    if src == "ns":
        return "adm:noshow"
    if src == "bl":
        return "adm:bl"
    return "adm:menu"


async def _render_client_card(call: CallbackQuery, client_id: int, src: str):
    client = await cl_repo.get_client_by_id(client_id)
    if not client:
        await call.message.edit_text(
            "Клиент не найден.",
            reply_markup=admin_back_kb(_src_to_back_cb(src)),
            parse_mode="HTML",
        )
        return

    tg_id = client["telegram_user_id"]
    name = _client_display(client.get("full_name"), client.get("username"), tg_id)
    username = f"@{client['username']}" if client.get("username") else "—"

    bl_entry = await bl_repo.get_blacklist_entry(tg_id)
    is_bl = bl_entry is not None
    if is_bl:
        reason_raw = bl_entry.get("reason", "")
        reason = _BL_REASON_LABELS.get(reason_raw, reason_raw) or "—"
        bl_text = f"🚫 Blacklist: да ({reason})"
    else:
        bl_text = "Blacklist: нет"

    ns = await ns_repo.get_no_show_stats(client_id)
    active = await bk_repo.list_active_bookings_for_client(client_id)
    pkg_count = await pkg_repo.count_active_client_packages(client_id)
    bonus_balance = await loy_repo.get_client_balance(client_id)

    next_text = "—"
    if active:
        nb = active[0]
        d = date.fromisoformat(nb["booking_date"])
        next_text = f"{fmt_date_human(d)}, {nb['start_time']} — {nb['service_name']}"

    phone = client.get("phone") or "не указан"
    birth_raw = client.get("birth_date")
    if birth_raw:
        try:
            bd = date.fromisoformat(birth_raw)
            birth = f"{bd.day:02d}.{bd.month:02d}.{bd.year}"
        except ValueError:
            birth = birth_raw
    else:
        birth = "не указана"
    comment = client.get("notes") or "—"

    text = (
        f"👤 <b>{name}</b>\n\n"
        f"Username: {username}\n"
        f"Telegram ID: {tg_id}\n"
        f"📞 Телефон: {phone}\n"
        f"🎂 Дата рождения: {birth}\n"
        f"💬 Комментарий: {comment}\n\n"
        f"{bl_text}\n"
        f"⚠️ No-show: {ns['no_show_count']} | Поздних отмен: {ns['cancelled_late_count']}\n"
        f"📅 Активных записей: {len(active)}\n"
        f"⏰ Ближайшая: {next_text}\n"
        f"🎟 Пакетов: {pkg_count}\n"
        f"🎁 Бонусы: {bonus_balance}"
    )
    back_cb = _src_to_back_cb(src)
    await call.message.edit_text(
        text,
        reply_markup=admin_client_card_kb(client_id, src, is_bl, back_cb),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("adm:cl_ns_ok:"))
async def cb_client_ns_ok(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    client_id, src = _parse_cl_payload(payload)

    client = await cl_repo.get_client_by_id(client_id)
    if not client:
        await call.answer("Клиент не найден", show_alert=True)
        return

    new_count = await ns_repo.increment_no_show(client_id)
    auto = await bl_repo.check_auto_blacklist(
        client_id, client["telegram_user_id"], new_count,
    )
    alert = f"No-show #{new_count}"
    if auto:
        alert += " → клиент добавлен в blacklist"
    await call.answer(alert, show_alert=True)
    await _render_client_card(call, client_id, src)


@router.callback_query(F.data.startswith("adm:cl_ns:"))
async def cb_client_ns(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    client_id, src = _parse_cl_payload(payload)

    client = await cl_repo.get_client_by_id(client_id)
    if not client:
        await call.answer("Клиент не найден", show_alert=True)
        return

    name = _client_display(client.get("full_name"), client.get("username"), client["telegram_user_id"])
    ns = await ns_repo.get_no_show_stats(client_id)

    text = (
        f"⚠️ <b>No-show: {name}</b>\n\n"
        f"Текущий счёт: {ns['no_show_count']}\n\n"
        "Подтвердите отметку no-show:"
    )
    await call.message.edit_text(
        text,
        reply_markup=admin_client_ns_confirm_kb(client_id, src),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:cl_act:"))
async def cb_client_active(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    client_id, src = _parse_cl_payload(payload)

    client = await cl_repo.get_client_by_id(client_id)
    name = _client_display(
        client.get("full_name") if client else None,
        client.get("username") if client else None,
        client["telegram_user_id"] if client else 0,
    ) if client else str(client_id)

    bookings = await bk_repo.list_active_bookings_for_client(client_id)
    if not bookings:
        text = f"📅 <b>Активные записи: {name}</b>\n\nНет активных записей."
    else:
        lines = [f"📅 <b>Активные записи: {name}</b>\n"]
        for i, bk in enumerate(bookings, 1):
            d = date.fromisoformat(bk["booking_date"])
            st = _BK_STATUS_MAP.get(bk["status"], bk["status"])
            lines.append(
                f"{i}. {fmt_date_human(d)}\n"
                f"   {bk['start_time']}–{bk['end_time']} · "
                f"{bk['service_name']} · {bk['master_name']}\n"
                f"   {st}"
            )
        text = "\n".join(lines)

    await call.message.edit_text(
        text,
        reply_markup=admin_back_kb(f"adm:cl:{client_id}.{src}"),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:cl_hist:"))
async def cb_client_history(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    client_id, src = _parse_cl_payload(payload)

    client = await cl_repo.get_client_by_id(client_id)
    name = _client_display(
        client.get("full_name") if client else None,
        client.get("username") if client else None,
        client["telegram_user_id"] if client else 0,
    ) if client else str(client_id)

    history = await bk_repo.list_booking_history_for_client(client_id)
    if not history:
        text = f"🕘 <b>История: {name}</b>\n\nЗаписей нет."
    else:
        icon = {
            "awaiting_payment": "💳", "confirmed": "✅", "pending_confirmation": "⏳",
            "completed": "✔️", "no_show": "⚠️", "cancelled": "🚫",
        }
        lines = [f"🕘 <b>История: {name}</b>\n"]
        for bk in history:
            d = date.fromisoformat(bk["booking_date"])
            ic = icon.get(bk["status"], "")
            lines.append(
                f"{ic} {fmt_date_human(d)}, {bk['start_time']} · "
                f"{bk['service_name']} · {bk['master_name']}"
            )
        text = "\n".join(lines)

    await call.message.edit_text(
        text,
        reply_markup=admin_back_kb(f"adm:cl:{client_id}.{src}"),
        parse_mode="HTML",
    )
    await call.answer()


# ── client loyalty ───────────────────────────────────────────


def _loyalty_history_line(row: dict) -> str:
    created = row.get("created_at") or ""
    if len(created) >= 16:
        created = created[:16].replace("T", " ")
    elif not created:
        created = "—"
    delta = int(row["points_delta"])
    sign = "+" if delta > 0 else ""
    reason_lbl = LOYALTY_REASON_LABELS.get(row["reason"], row["reason"])
    ba = row.get("balance_after")
    ba_txt = str(ba) if ba is not None else "—"
    return f"{created} · {sign}{delta} · {reason_lbl} · баланс: {ba_txt}"


@router.callback_query(F.data.startswith("adm:cl_loy_hist:"))
async def cb_client_loyalty_history(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    client_id, src = _parse_cl_payload(payload)

    client = await cl_repo.get_client_by_id(client_id)
    name = _client_display(
        client.get("full_name") if client else None,
        client.get("username") if client else None,
        client["telegram_user_id"] if client else 0,
    ) if client else str(client_id)

    rows = await loy_repo.list_client_loyalty_history(client_id, limit=20)
    if not rows:
        text = f"📜 <b>История бонусов: {name}</b>\n\nОпераций пока нет."
    else:
        lines = [f"📜 <b>История бонусов: {name}</b>\n"]
        for r in rows:
            lines.append(_loyalty_history_line(r))
        text = "\n".join(lines)

    await call.message.edit_text(
        text,
        reply_markup=admin_back_kb(f"adm:cl:{client_id}.{src}"),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:cl_loy_add:"))
async def cb_client_loyalty_add_start(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    client_id, src = _parse_cl_payload(payload)
    await state.set_state(AdminStates.loyalty_add_amount)
    await state.update_data(loy_client_id=client_id, loy_src=src)
    bal = await loy_repo.get_client_balance(client_id)
    await call.message.edit_text(
        f"➕ <b>Начисление бонусов</b>\n\nТекущий баланс: {bal}\n\n"
        "Введите целое число бонусов (больше 0):",
        reply_markup=admin_cancel_fsm_kb(f"adm:cl:{client_id}.{src}"),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:cl_loy_sub:"))
async def cb_client_loyalty_sub_start(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    client_id, src = _parse_cl_payload(payload)
    await state.set_state(AdminStates.loyalty_sub_amount)
    await state.update_data(loy_client_id=client_id, loy_src=src)
    bal = await loy_repo.get_client_balance(client_id)
    await call.message.edit_text(
        f"➖ <b>Списание бонусов</b>\n\nТекущий баланс: {bal}\n\n"
        "Введите целое число для списания (больше 0):",
        reply_markup=admin_cancel_fsm_kb(f"adm:cl:{client_id}.{src}"),
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.loyalty_add_amount)
async def fsm_loyalty_add_amount(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    client_id = data["loy_client_id"]
    src = data["loy_src"]
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) < 1:
        await message.answer(
            "Нужно целое число ≥ 1:",
            reply_markup=admin_cancel_fsm_kb(f"adm:cl:{client_id}.{src}"),
        )
        return
    n = int(raw)
    ok, msg, _nb = await loy_repo.add_transaction(
        client_id, n, LoyaltyReason.ADMIN_MANUAL_ADD.value, booking_id=None,
    )
    await state.clear()
    if not ok:
        await message.answer(msg, reply_markup=admin_back_kb(f"adm:cl:{client_id}.{src}"))
        return
    await message.answer(
        f"✅ Начислено {n} бонусов.",
        reply_markup=admin_back_kb(f"adm:cl:{client_id}.{src}"),
    )


@router.message(AdminStates.loyalty_sub_amount)
async def fsm_loyalty_sub_amount(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    client_id = data["loy_client_id"]
    src = data["loy_src"]
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) < 1:
        await message.answer(
            "Нужно целое число ≥ 1:",
            reply_markup=admin_cancel_fsm_kb(f"adm:cl:{client_id}.{src}"),
        )
        return
    n = int(raw)
    ok, msg, _nb = await loy_repo.add_transaction(
        client_id, -n, LoyaltyReason.ADMIN_MANUAL_SUBTRACT.value, booking_id=None,
    )
    await state.clear()
    if not ok:
        await message.answer(msg, reply_markup=admin_back_kb(f"adm:cl:{client_id}.{src}"))
        return
    await message.answer(
        f"✅ Списано {n} бонусов.",
        reply_markup=admin_back_kb(f"adm:cl:{client_id}.{src}"),
    )


@router.callback_query(F.data.startswith("adm:cl_bl_add:"))
async def cb_client_bl_add(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    client_id, src = _parse_cl_payload(payload)

    client = await cl_repo.get_client_by_id(client_id)
    if not client:
        await call.answer("Клиент не найден", show_alert=True)
        return
    await bl_repo.add_to_blacklist(client_id, client["telegram_user_id"], "manual_admin")
    await call.answer("Клиент добавлен в blacklist", show_alert=True)
    await _render_client_card(call, client_id, src)


@router.callback_query(F.data.startswith("adm:cl_bl_rm:"))
async def cb_client_bl_rm(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    client_id, src = _parse_cl_payload(payload)

    client = await cl_repo.get_client_by_id(client_id)
    if not client:
        await call.answer("Клиент не найден", show_alert=True)
        return
    ok = await bl_repo.remove_from_blacklist(client["telegram_user_id"])
    await call.answer("Разблокирован" if ok else "Не удалось", show_alert=True)
    await _render_client_card(call, client_id, src)


@router.callback_query(F.data.startswith("adm:cl:"))
async def cb_client_card(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    payload = call.data.split(":", 2)[2]
    client_id, src = _parse_cl_payload(payload)
    await _render_client_card(call, client_id, src)
    await call.answer()


# ══════════════════════════════════════════════════════════════
# STATS
# ══════════════════════════════════════════════════════════════


@router.callback_query(F.data == "adm:stats")
async def cb_stats(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    today = _today()
    s = await bk_repo.count_today_stats(today)
    masters_active = await m_repo.count_active_masters()
    bl_count = await bl_repo.count_active_blacklist()

    text = (
        f"📊 <b>Статистика на {today}</b>\n\n"
        f"📅 Записей сегодня: {s['total']}\n"
        f"  ✅ confirmed: {s['confirmed']}\n"
        f"  ⏳ pending: {s['pending']}\n"
        f"  ✔️ completed: {s['completed']}\n"
        f"  ⚠️ no-show: {s['no_show']}\n"
        f"  🚫 cancelled: {s['cancelled']}\n\n"
        f"👩‍💼 Активных мастеров: {masters_active}\n"
        f"🚫 В blacklist: {bl_count}"
    )
    await call.message.edit_text(
        text, reply_markup=admin_back_kb(), parse_mode="HTML",
    )
    await call.answer()


# ══════════════════════════════════════════════════════════════
# PACKAGES — templates
# ══════════════════════════════════════════════════════════════


@router.callback_query(F.data == "adm:packages")
async def cb_packages(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    templates = await pkg_repo.list_all_templates()
    text = "🎟 <b>Пакеты</b>" if templates else "🎟 Пакетов пока нет."
    await call.message.edit_text(
        text, reply_markup=admin_packages_kb(templates), parse_mode="HTML",
    )
    await call.answer()


async def _build_pkg_card(package_id: int):
    p = await pkg_repo.get_template(package_id)
    if not p:
        return None
    status = "🟢 активен" if p["active"] else "⏸ неактивен"
    svc_ids = await pkg_repo.list_service_ids_for_package(package_id)
    if svc_ids:
        all_svcs = await svc_repo.list_active_services()
        svc_names = [s["name"] for s in all_svcs if s["id"] in svc_ids]
        svc_text = ", ".join(svc_names) if svc_names else "не найдены"
    else:
        svc_text = "не назначены"
    vd = f"{p['valid_days']} дн." if p.get("valid_days") else "бессрочный"
    text = (
        f"🎟 <b>{p['name']}</b>\n\n"
        f"Использований: {p['sessions_total']}\n"
        f"Срок: {vd}\n"
        f"Статус: {status}\n"
        f"Услуги: {svc_text}"
    )
    kb = admin_package_card_kb(package_id, bool(p["active"]))
    return text, kb


@router.callback_query(F.data.startswith("adm:pkg_info:"))
async def cb_pkg_info(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    package_id = int(call.data.split(":")[2])
    result = await _build_pkg_card(package_id)
    if not result:
        await call.answer("Пакет не найден", show_alert=True)
        return
    text, kb = result
    await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await call.answer()


# ── activate / deactivate ────────────────────────────────────


@router.callback_query(F.data.startswith("adm:pkg_on:"))
async def cb_pkg_on(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    pid = int(call.data.split(":")[2])
    await pkg_repo.set_template_active(pid, True)
    await call.answer("Пакет активирован")
    result = await _build_pkg_card(pid)
    if result:
        text, kb = result
        await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("adm:pkg_off:"))
async def cb_pkg_off(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    pid = int(call.data.split(":")[2])
    await pkg_repo.set_template_active(pid, False)
    await call.answer("Пакет деактивирован")
    result = await _build_pkg_card(pid)
    if result:
        text, kb = result
        await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")


# ── add package FSM ──────────────────────────────────────────


@router.callback_query(F.data == "adm:pkg_add")
async def cb_pkg_add_start(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.set_state(AdminStates.adding_package_name)
    await call.message.edit_text(
        "Введите название нового пакета:",
        reply_markup=admin_cancel_fsm_kb("adm:packages"),
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.adding_package_name)
async def fsm_pkg_name(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    name = (message.text or "").strip()
    if not name:
        await message.answer(
            "Название не может быть пустым:",
            reply_markup=admin_cancel_fsm_kb("adm:packages"),
        )
        return
    if await pkg_repo.template_name_exists(name):
        await message.answer(
            f"Пакет «{name}» уже существует. Введите другое:",
            reply_markup=admin_cancel_fsm_kb("adm:packages"),
        )
        return
    await state.update_data(pkg_name=name)
    await state.set_state(AdminStates.adding_package_uses)
    await message.answer(
        f"Название: <b>{name}</b>\n\nВведите количество использований (число):",
        reply_markup=admin_cancel_fsm_kb("adm:packages"),
        parse_mode="HTML",
    )


@router.message(AdminStates.adding_package_uses)
async def fsm_pkg_uses(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) < 1:
        await message.answer(
            "Нужно целое число ≥ 1:",
            reply_markup=admin_cancel_fsm_kb("adm:packages"),
        )
        return
    data = await state.get_data()
    name = data["pkg_name"]
    total = int(raw)
    new_id = await pkg_repo.create_template(name, total)
    await state.clear()
    await message.answer(
        f"✅ Пакет <b>{name}</b> создан (id: {new_id}, {total} исп.)\n\n"
        "Назначьте услуги в карточке пакета.",
        reply_markup=admin_back_kb("adm:packages"),
        parse_mode="HTML",
    )


# ── edit package name FSM ────────────────────────────────────


@router.callback_query(F.data.startswith("adm:pkg_ename:"))
async def cb_pkg_edit_name(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    pid = int(call.data.split(":")[2])
    p = await pkg_repo.get_template(pid)
    if not p:
        await call.answer("Пакет не найден", show_alert=True)
        return
    await state.set_state(AdminStates.editing_package_name)
    await state.update_data(pkg_edit_id=pid)
    await call.message.edit_text(
        f"Текущее название: <b>{p['name']}</b>\n\nВведите новое:",
        reply_markup=admin_cancel_fsm_kb(f"adm:pkg_info:{pid}"),
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.editing_package_name)
async def fsm_edit_pkg_name(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    pid = data["pkg_edit_id"]
    name = (message.text or "").strip()
    if not name:
        await message.answer(
            "Название не может быть пустым:",
            reply_markup=admin_cancel_fsm_kb(f"adm:pkg_info:{pid}"),
        )
        return
    if await pkg_repo.template_name_exists(name, exclude_id=pid):
        await message.answer(
            f"Пакет «{name}» уже существует. Введите другое:",
            reply_markup=admin_cancel_fsm_kb(f"adm:pkg_info:{pid}"),
        )
        return
    await pkg_repo.update_template_name(pid, name)
    await state.clear()
    result = await _build_pkg_card(pid)
    if result:
        text, kb = result
        await message.answer(f"✅ Название обновлено\n\n{text}", reply_markup=kb, parse_mode="HTML")


# ── edit package uses FSM ────────────────────────────────────


@router.callback_query(F.data.startswith("adm:pkg_euses:"))
async def cb_pkg_edit_uses(call: CallbackQuery, state: FSMContext):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    pid = int(call.data.split(":")[2])
    p = await pkg_repo.get_template(pid)
    if not p:
        await call.answer("Пакет не найден", show_alert=True)
        return
    await state.set_state(AdminStates.editing_package_uses)
    await state.update_data(pkg_edit_id=pid)
    await call.message.edit_text(
        f"🎟 <b>{p['name']}</b>\nТекущее кол-во: {p['sessions_total']}\n\n"
        "Введите новое количество использований:",
        reply_markup=admin_cancel_fsm_kb(f"adm:pkg_info:{pid}"),
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.editing_package_uses)
async def fsm_edit_pkg_uses(message: Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return
    data = await state.get_data()
    pid = data["pkg_edit_id"]
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) < 1:
        await message.answer(
            "Нужно целое число ≥ 1:",
            reply_markup=admin_cancel_fsm_kb(f"adm:pkg_info:{pid}"),
        )
        return
    await pkg_repo.update_template_total_uses(pid, int(raw))
    await state.clear()
    result = await _build_pkg_card(pid)
    if result:
        text, kb = result
        await message.answer(f"✅ Обновлено\n\n{text}", reply_markup=kb, parse_mode="HTML")


# ── package services toggle ──────────────────────────────────


@router.callback_query(F.data.startswith("adm:pkg_svc_t:"))
async def cb_pkg_svc_toggle(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    parts = call.data.split(":")
    pid = int(parts[2])
    sid = int(parts[3])
    assigned = await pkg_repo.list_service_ids_for_package(pid)
    await pkg_repo.toggle_package_service(pid, sid, sid in assigned)
    all_svcs = await svc_repo.list_active_services()
    new_assigned = await pkg_repo.list_service_ids_for_package(pid)
    await call.message.edit_reply_markup(
        reply_markup=admin_package_services_kb(pid, all_svcs, new_assigned),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:pkg_svc:"))
async def cb_pkg_services(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    pid = int(call.data.split(":")[2])
    p = await pkg_repo.get_template(pid)
    if not p:
        await call.answer("Пакет не найден", show_alert=True)
        return
    all_svcs = await svc_repo.list_active_services()
    assigned = await pkg_repo.list_service_ids_for_package(pid)
    await call.message.edit_text(
        f"🛠 Услуги — <b>{p['name']}</b>",
        reply_markup=admin_package_services_kb(pid, all_svcs, assigned),
        parse_mode="HTML",
    )
    await call.answer()


# ══════════════════════════════════════════════════════════════
# CLIENT PACKAGES — issue, view, use, cancel
# ══════════════════════════════════════════════════════════════


_CP_STATUS_LABEL = {
    "active": "🟢 активен",
    "exhausted": "✔️ исчерпан",
    "expired": "⏰ истёк",
    "cancelled": "🚫 отменён",
}


def _parse_cpkg_payload(payload: str) -> tuple[int, int, str]:
    """Parse '{cp_id}.{client_id}.{src}'."""
    parts = payload.split(".", 2)
    return int(parts[0]), int(parts[1]), parts[2]


@router.callback_query(F.data.startswith("adm:cl_pkg:"))
async def cb_client_packages(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    client_id, src = _parse_cl_payload(payload)

    pkgs = await pkg_repo.list_client_packages(client_id)
    for cp in pkgs:
        await pkg_repo.expire_if_needed(cp["id"])
    pkgs = await pkg_repo.list_client_packages(client_id)

    client = await cl_repo.get_client_by_id(client_id)
    name = _client_display(
        client.get("full_name") if client else None,
        client.get("username") if client else None,
        client["telegram_user_id"] if client else 0,
    ) if client else str(client_id)

    if pkgs:
        text = f"🎟 <b>Пакеты: {name}</b>"
    else:
        text = f"🎟 <b>Пакеты: {name}</b>\n\nПакетов нет."

    await call.message.edit_text(
        text,
        reply_markup=admin_client_packages_kb(client_id, pkgs, src),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:cpkg_add:"))
async def cb_cpkg_add(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    client_id, src = _parse_cl_payload(payload)

    templates = await pkg_repo.list_active_templates()
    if not templates:
        await call.answer("Нет активных шаблонов пакетов", show_alert=True)
        return

    await call.message.edit_text(
        "🎟 Выберите пакет для выдачи:",
        reply_markup=admin_issue_package_kb(client_id, templates, src),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:cpkg_pick:"))
async def cb_cpkg_pick(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    parts = payload.split(".", 2)
    template_id, client_id, src = int(parts[0]), int(parts[1]), parts[2]

    t = await pkg_repo.get_template(template_id)
    if not t:
        await call.answer("Шаблон не найден", show_alert=True)
        return
    if not t["active"]:
        await call.answer("Этот пакет деактивирован, выдать нельзя", show_alert=True)
        return

    expires_at = None
    if t.get("valid_days"):
        exp = date.today() + timedelta(days=t["valid_days"])
        expires_at = exp.isoformat()

    cp_id = await pkg_repo.issue_to_client(
        client_id, template_id, t["sessions_total"], expires_at,
    )

    exp_text = f"\nДействует до: {expires_at}" if expires_at else ""
    await call.answer(f"Пакет выдан (id: {cp_id}){exp_text}", show_alert=True)

    pkgs = await pkg_repo.list_client_packages(client_id)
    client = await cl_repo.get_client_by_id(client_id)
    name = _client_display(
        client.get("full_name") if client else None,
        client.get("username") if client else None,
        client["telegram_user_id"] if client else 0,
    ) if client else str(client_id)
    await call.message.edit_text(
        f"🎟 <b>Пакеты: {name}</b>",
        reply_markup=admin_client_packages_kb(client_id, pkgs, src),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("adm:cpkg:"))
async def cb_cpkg_detail(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    cp_id, client_id, src = _parse_cpkg_payload(payload)

    await pkg_repo.expire_if_needed(cp_id)
    cp = await pkg_repo.get_client_package(cp_id)
    if not cp:
        await call.answer("Пакет не найден", show_alert=True)
        return

    svc_ids = await pkg_repo.list_client_package_service_ids(cp_id)
    if svc_ids:
        all_svcs = await svc_repo.list_active_services()
        svc_names = [s["name"] for s in all_svcs if s["id"] in svc_ids]
        svc_text = ", ".join(svc_names) if svc_names else "—"
    else:
        svc_text = "любые"

    exp_text = cp["expires_at"] or "бессрочный"
    text = (
        f"🎟 <b>{cp['package_name']}</b>\n\n"
        f"Осталось: {cp['remaining_uses']} / {cp['sessions_total']}\n"
        f"Статус: {_CP_STATUS_LABEL.get(cp['status'], cp['status'])}\n"
        f"Срок: {exp_text}\n"
        f"Услуги: {svc_text}"
    )
    await call.message.edit_text(
        text,
        reply_markup=admin_client_package_card_kb(cp_id, client_id, cp["status"], src),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:cpkg_use:"))
async def cb_cpkg_use(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    cp_id, client_id, src = _parse_cpkg_payload(payload)

    ok, msg = await pkg_repo.use_package(cp_id)
    await call.answer(msg, show_alert=True)
    if not ok:
        return

    cp = await pkg_repo.get_client_package(cp_id)
    if not cp:
        return

    svc_ids = await pkg_repo.list_client_package_service_ids(cp_id)
    if svc_ids:
        all_svcs = await svc_repo.list_active_services()
        svc_names = [s["name"] for s in all_svcs if s["id"] in svc_ids]
        svc_text = ", ".join(svc_names) if svc_names else "—"
    else:
        svc_text = "любые"

    exp_text = cp["expires_at"] or "бессрочный"
    text = (
        f"🎟 <b>{cp['package_name']}</b>\n\n"
        f"Осталось: {cp['remaining_uses']} / {cp['sessions_total']}\n"
        f"Статус: {_CP_STATUS_LABEL.get(cp['status'], cp['status'])}\n"
        f"Срок: {exp_text}\n"
        f"Услуги: {svc_text}"
    )
    await call.message.edit_text(
        text,
        reply_markup=admin_client_package_card_kb(cp_id, client_id, cp["status"], src),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("adm:cpkg_cancel:"))
async def cb_cpkg_cancel(call: CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    payload = call.data.split(":", 2)[2]
    cp_id, client_id, src = _parse_cpkg_payload(payload)

    ok = await pkg_repo.cancel_client_package(cp_id)
    if ok:
        await call.answer("Пакет отменён", show_alert=True)
    else:
        await call.answer("Пакет уже не активен", show_alert=True)
        return

    cp = await pkg_repo.get_client_package(cp_id)
    if not cp:
        return

    text = (
        f"🎟 <b>{cp['package_name']}</b>\n\n"
        f"Осталось: {cp['remaining_uses']} / {cp['sessions_total']}\n"
        f"Статус: {_CP_STATUS_LABEL.get(cp['status'], cp['status'])}"
    )
    await call.message.edit_text(
        text,
        reply_markup=admin_client_package_card_kb(cp_id, client_id, cp["status"], src),
        parse_mode="HTML",
    )
