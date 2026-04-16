from dataclasses import dataclass
from datetime import date

import aiosqlite
from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import (
    ADMIN_ID,
    ASSETS_DIR,
    MAX_ACTIVE_BOOKINGS_PER_CLIENT,
    PREPAYMENT_AMOUNT,
    PREPAYMENT_ENABLED,
    PREPAYMENT_HOLD_MINUTES,
    PREPAYMENT_INSTRUCTIONS,
)
from database.repositories.blacklist import is_blacklisted
from database.repositories.bookings import (
    cancel_booking_for_telegram_user,
    confirm_booking_by_telegram_user,
    count_active_future_bookings,
    create_booking,
    get_booking_by_id,
    get_booking_for_telegram_user,
    has_payment_reported,
    list_active_for_telegram_user,
    mark_payment_reported,
)
from domain.enums import BookingStatus
from database.repositories.clients import upsert_client
from database.repositories.masters import get_master, list_masters_for_service
from database.repositories.services import get_service, list_active_services
from database.repositories.waitlist import (
    accept_offer_atomic,
    cancel_waitlist_entry,
    create_waitlist_entry,
    find_existing_active,
    get_entry_by_id,
    list_active_for_client,
    reactivate_entry,
)
from keyboards import (
    booking_confirm_kb,
    booking_denied_kb,
    bookings_empty_keyboard,
    cancel_list_kb,
    confirm_kb,
    dates_kb,
    masters_kb,
    prepayment_kb,
    prepayment_sent_kb,
    services_kb,
    times_kb,
    waitlist_joined_kb,
    waitlist_list_kb,
    waitlist_no_slots_kb,
    waitlist_offer_kb,
)
from keyboards.admin import admin_payment_review_kb
from services.slot_engine import generate_available_slots
from services.timeutil import add_minutes_to_time_str, fmt_date_human
from texts.ru import (
    BOOKING_BLACKLISTED,
    BOOKING_CONFIRMED_USER,
    BOOKING_CREATED,
    BOOKING_LIMIT_REACHED,
    BOOKING_NOTIFY_ADMIN,
    CANCELLED,
    CHOOSE_DATE,
    CHOOSE_MASTER,
    CHOOSE_SERVICE,
    CHOOSE_TIME,
    CONFIRM_PROMPT,
    MY_BOOKINGS_EMPTY,
    MY_BOOKINGS_TITLE,
    NOT_FOUND,
    PREPAYMENT_ALREADY_REPORTED,
    PREPAYMENT_BOOKING_EXPIRED,
    PREPAYMENT_REQUIRED,
    PREPAYMENT_REVIEW_ADMIN,
    PREPAYMENT_SENT_FOR_REVIEW,
    SERVICE_INFO,
    WAITLIST_ALREADY_EXISTS,
    WAITLIST_CANCELLED,
    WAITLIST_DECLINED,
    WAITLIST_ENTRY_LINE_ACTIVE,
    WAITLIST_ENTRY_LINE_OFFERED,
    WAITLIST_JOINED,
    WAITLIST_LIST_EMPTY,
    WAITLIST_LIST_TITLE,
    WAITLIST_NO_SLOTS,
    WAITLIST_NOTIFY_ADMIN,
    WAITLIST_OFFER_EXPIRED,
    WAITLIST_SLOT_TAKEN,
)


@dataclass
class _AccessResult:
    allowed: bool
    text: str = ""
    keyboard: InlineKeyboardMarkup | None = None


async def _check_booking_allowed(telegram_user_id: int) -> _AccessResult:
    if await is_blacklisted(telegram_user_id):
        return _AccessResult(
            allowed=False,
            text=BOOKING_BLACKLISTED,
            keyboard=booking_denied_kb(show_my_bookings=False),
        )
    count = await count_active_future_bookings(telegram_user_id)
    if count >= MAX_ACTIVE_BOOKINGS_PER_CLIENT:
        return _AccessResult(
            allowed=False,
            text=BOOKING_LIMIT_REACHED.format(
                count=count, max=MAX_ACTIVE_BOOKINGS_PER_CLIENT,
            ),
            keyboard=booking_denied_kb(show_my_bookings=True),
        )
    return _AccessResult(allowed=True)


class BookingStates(StatesGroup):
    picking_master = State()
    picking_date = State()
    picking_time = State()


router = Router()


def _fmt_date(iso_d: str) -> str:
    return fmt_date_human(date.fromisoformat(iso_d))


def _user_line(cq: CallbackQuery) -> str:
    u = cq.from_user
    if u.username:
        return f"@{u.username}"
    parts = filter(None, [u.first_name, u.last_name])
    return " ".join(parts) or str(u.id)


async def _show_my_bookings(
    callback: CallbackQuery,
    rows: list[tuple[int, str, str, str, str, str, str]],
    prefix: str | None = None,
) -> None:
    wl_entries = await list_active_for_client(callback.from_user.id)
    if not rows and not wl_entries:
        await _safe_edit_text(
            callback, MY_BOOKINGS_EMPTY,
            reply_markup=bookings_empty_keyboard(),
        )
        return
    if not rows:
        text = MY_BOOKINGS_EMPTY
    else:
        lines: list[str] = []
        for _, s, d, t, m, conf, status in rows:
            if status == "awaiting_payment":
                icon = "💳"
                line = f"{icon} {s} — {_fmt_date(d)} {t} · {m}"
                line += "\n   <i>⏳ ожидает оплаты</i>"
            elif conf == "pending":
                icon = "⏳"
                line = f"{icon} {s} — {_fmt_date(d)} {t} · {m}"
                line += "\n   <i>ожидает подтверждения</i>"
            else:
                icon = "✅"
                line = f"{icon} {s} — {_fmt_date(d)} {t} · {m}"
            lines.append(line)
        text = MY_BOOKINGS_TITLE + "\n".join(lines)
    if prefix:
        text = f"{prefix}\n\n{text}"

    kb = cancel_list_kb(rows) if rows else bookings_empty_keyboard()
    if wl_entries:
        b = InlineKeyboardBuilder(markup=kb.inline_keyboard)
        b.row(InlineKeyboardButton(
            text=f"🔔 Лист ожидания ({len(wl_entries)})",
            callback_data="wl_list",
        ))
        kb = b.as_markup()

    await _safe_edit_text(callback, text, reply_markup=kb, parse_mode="HTML")


def _service_photo_path(photo_filename: str | None) -> object | None:
    if not photo_filename:
        return None
    p = ASSETS_DIR / photo_filename
    return p if p.exists() else None


async def _delete_service_photo(state: FSMContext, bot) -> None:
    data = await state.get_data()
    msg_id = data.get("_photo_msg_id")
    chat_id = data.get("_photo_chat_id")
    if msg_id and chat_id:
        try:
            await bot.delete_message(chat_id, msg_id)
        except TelegramBadRequest:
            pass
        await state.update_data(_photo_msg_id=None, _photo_chat_id=None)


async def _safe_edit_text(callback: CallbackQuery, text: str, **kwargs) -> None:
    """edit_text с fallback: если сообщение — фото, удаляет его и шлёт новое."""
    try:
        await callback.message.edit_text(text, **kwargs)
    except TelegramBadRequest:
        try:
            await callback.message.delete()
        except TelegramBadRequest:
            pass
        await callback.message.answer(text, **kwargs)


@router.callback_query(F.data == "menu:book")
async def menu_book(callback: CallbackQuery, state: FSMContext) -> None:
    await _delete_service_photo(state, callback.bot)
    await state.clear()

    access = await _check_booking_allowed(callback.from_user.id)
    if not access.allowed:
        await _safe_edit_text(callback, access.text, reply_markup=access.keyboard)
        await callback.answer()
        return

    services = await list_active_services()
    await _safe_edit_text(callback, CHOOSE_SERVICE, reply_markup=services_kb(services))
    await callback.answer()


@router.callback_query(F.data == "menu:book_back")
async def menu_book_back(callback: CallbackQuery, state: FSMContext) -> None:
    await _delete_service_photo(state, callback.bot)
    await state.clear()
    services = await list_active_services()
    await callback.message.edit_text(CHOOSE_SERVICE, reply_markup=services_kb(services))
    await callback.answer()


@router.callback_query(F.data.startswith("svc:"))
async def pick_service(callback: CallbackQuery, state: FSMContext) -> None:
    st = await state.get_state()
    if st is not None and st != BookingStates.picking_master.state:
        await callback.answer()
        return
    sid = int(callback.data.split(":", 1)[1])
    service = await get_service(sid)
    if not service:
        await callback.answer(NOT_FOUND)
        return

    await _delete_service_photo(state, callback.bot)

    await state.update_data(
        service_id=sid,
        master_id=None,
        book_date=None,
        book_time=None,
    )
    await state.set_state(BookingStates.picking_master)

    info_text = SERVICE_INFO.format(
        emoji=service.get("emoji") or "✨",
        name=service["name"],
        description=service.get("description") or "",
    )
    photo = _service_photo_path(service.get("photo_filename"))
    if photo:
        try:
            sent = await callback.message.answer_photo(
                photo=FSInputFile(photo),
                caption=info_text,
                parse_mode="HTML",
            )
            await state.update_data(
                _photo_msg_id=sent.message_id,
                _photo_chat_id=sent.chat.id,
            )
        except TelegramBadRequest:
            pass

    masters = await list_masters_for_service(sid)
    if not masters:
        await callback.answer("Нет доступных мастеров.")
        return
    await callback.message.edit_text(CHOOSE_MASTER, reply_markup=masters_kb(masters))
    await callback.answer()


@router.callback_query(BookingStates.picking_master, F.data.startswith("mst:"))
async def pick_master(callback: CallbackQuery, state: FSMContext) -> None:
    mid = int(callback.data.split(":", 1)[1])
    master = await get_master(mid)
    if not master:
        await callback.answer(NOT_FOUND)
        return
    data = await state.get_data()
    sid = data.get("service_id")
    if sid is None:
        await callback.answer(NOT_FOUND)
        return
    allowed = {m["id"] for m in await list_masters_for_service(sid)}
    if mid not in allowed:
        await callback.answer(NOT_FOUND)
        return
    await _delete_service_photo(state, callback.bot)
    await state.update_data(master_id=mid, book_date=None, book_time=None, _date_page=0)
    await state.set_state(BookingStates.picking_date)
    await callback.message.edit_text(CHOOSE_DATE, reply_markup=dates_kb(0))
    await callback.answer()


@router.callback_query(BookingStates.picking_date, F.data.startswith("dtpage:"))
async def date_page(callback: CallbackQuery, state: FSMContext) -> None:
    page = int(callback.data.split(":", 1)[1])
    await state.update_data(_date_page=page)
    await callback.message.edit_reply_markup(reply_markup=dates_kb(page))
    await callback.answer()


@router.callback_query(BookingStates.picking_date, F.data == "menu:masters_back")
async def back_date_to_master(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    sid = data.get("service_id")
    if not sid:
        await callback.answer(NOT_FOUND)
        return
    await state.update_data(master_id=None, book_date=None, book_time=None)
    await state.set_state(BookingStates.picking_master)
    masters = await list_masters_for_service(sid)
    await callback.message.edit_text(CHOOSE_MASTER, reply_markup=masters_kb(masters))
    await callback.answer()


@router.callback_query(BookingStates.picking_date, F.data.startswith("dt:"))
async def pick_date(callback: CallbackQuery, state: FSMContext) -> None:
    d = callback.data.split(":", 1)[1]
    data = await state.get_data()
    master_id = data.get("master_id")
    service_id = data.get("service_id")
    if master_id is None or service_id is None:
        await callback.answer(NOT_FOUND)
        return
    service = await get_service(service_id)
    if not service:
        await callback.answer(NOT_FOUND)
        return
    on_date = date.fromisoformat(d)
    slots = await generate_available_slots(
        master_id,
        on_date,
        service["duration_minutes"],
    )
    if not slots:
        await state.update_data(book_date=d)
        text = WAITLIST_NO_SLOTS.format(date=_fmt_date(d))
        kb = waitlist_no_slots_kb(service_id, master_id, d)
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await callback.answer()
        return
    await state.update_data(book_date=d, book_time=None)
    await state.set_state(BookingStates.picking_time)
    await callback.message.edit_text(CHOOSE_TIME, reply_markup=times_kb(slots))
    await callback.answer()


@router.callback_query(BookingStates.picking_time, F.data == "menu:date_back")
async def back_time_to_date(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(book_time=None)
    await state.set_state(BookingStates.picking_date)
    page = (await state.get_data()).get("_date_page", 0)
    await callback.message.edit_text(CHOOSE_DATE, reply_markup=dates_kb(page))
    await callback.answer()


@router.callback_query(BookingStates.picking_date, F.data == "menu:date_back")
async def back_no_slots_to_dates(callback: CallbackQuery, state: FSMContext) -> None:
    page = (await state.get_data()).get("_date_page", 0)
    await callback.message.edit_text(CHOOSE_DATE, reply_markup=dates_kb(page))
    await callback.answer()


@router.callback_query(BookingStates.picking_time, F.data.startswith("tm:"))
async def pick_time(callback: CallbackQuery, state: FSMContext) -> None:
    t = callback.data.split(":", 1)[1]
    await state.update_data(book_time=t)
    data = await state.get_data()
    svc_row = await get_service(data["service_id"])
    master_row = await get_master(data["master_id"])
    if not svc_row or not master_row:
        await callback.answer(NOT_FOUND)
        return
    bd = data["book_date"]
    text = (
        f"{CONFIRM_PROMPT}\n\n"
        f"💼 {svc_row['name']}\n"
        f"👤 {master_row['name']}\n"
        f"📅 {_fmt_date(bd)}\n"
        f"⏰ {t}"
    )
    await callback.message.edit_text(text, reply_markup=confirm_kb())
    await callback.answer()


@router.callback_query(BookingStates.picking_time, F.data == "cf:no")
async def confirm_no(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    master_id = data.get("master_id")
    service_id = data.get("service_id")
    bd = data.get("book_date")
    if master_id is None or service_id is None or not bd:
        await state.clear()
        services = await list_active_services()
        await callback.message.edit_text(CHOOSE_SERVICE, reply_markup=services_kb(services))
        await callback.answer()
        return
    service = await get_service(service_id)
    if not service:
        await callback.answer(NOT_FOUND)
        return
    slots = await generate_available_slots(
        master_id,
        date.fromisoformat(bd),
        service["duration_minutes"],
    )
    if not slots:
        text = WAITLIST_NO_SLOTS.format(date=_fmt_date(bd))
        kb = waitlist_no_slots_kb(service_id, master_id, bd)
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await callback.answer()
        return
    await state.set_state(BookingStates.picking_time)
    await callback.message.edit_text(CHOOSE_TIME, reply_markup=times_kb(slots))
    await callback.answer()


@router.callback_query(BookingStates.picking_time, F.data == "cf:yes")
async def confirm_yes(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    sid = data.get("service_id")
    mid = data.get("master_id")
    bd = data.get("book_date")
    tm = data.get("book_time")
    if sid is None or mid is None or not bd or not tm:
        await callback.answer(NOT_FOUND)
        return

    service = await get_service(sid)
    master = await get_master(mid)
    if not service or not master:
        await callback.answer(NOT_FOUND)
        return

    duration = service["duration_minutes"]
    end_time = add_minutes_to_time_str(tm, duration)

    access = await _check_booking_allowed(callback.from_user.id)
    if not access.allowed:
        await state.clear()
        await callback.message.edit_text(access.text, reply_markup=access.keyboard)
        await callback.answer()
        return

    slots = await generate_available_slots(mid, date.fromisoformat(bd), duration)
    if tm not in slots:
        await callback.answer("Слот больше недоступен.")
        await state.set_state(BookingStates.picking_time)
        await callback.message.edit_text(CHOOSE_TIME, reply_markup=times_kb(slots))
        return

    u = callback.from_user
    name = " ".join(filter(None, [u.first_name, u.last_name])) or None
    client_id = await upsert_client(u.id, u.username, name)

    initial_status = (
        BookingStatus.AWAITING_PAYMENT if PREPAYMENT_ENABLED
        else BookingStatus.PENDING_CONFIRMATION
    )

    try:
        booking_id = await create_booking(
            client_id=client_id,
            master_id=mid,
            service_id=sid,
            booking_date=bd,
            start_time=tm,
            end_time=end_time,
            duration_minutes=duration,
            status=initial_status,
        )
    except aiosqlite.IntegrityError:
        await callback.answer("Это время уже занято. Выберите другой слот.")
        slots = await generate_available_slots(mid, date.fromisoformat(bd), duration)
        await callback.message.edit_text(CHOOSE_TIME, reply_markup=times_kb(slots))
        return

    await state.clear()

    bd_show = _fmt_date(bd)

    if PREPAYMENT_ENABLED:
        instructions = PREPAYMENT_INSTRUCTIONS.format(amount=PREPAYMENT_AMOUNT)
        user_text = PREPAYMENT_REQUIRED.format(
            service=service["name"],
            master=master["name"],
            date=bd_show,
            time=tm,
            amount=PREPAYMENT_AMOUNT,
            instructions=instructions,
            hold_min=PREPAYMENT_HOLD_MINUTES,
        )
        await callback.message.edit_text(
            user_text,
            reply_markup=prepayment_kb(booking_id),
            parse_mode="HTML",
        )
    else:
        user_text = BOOKING_CREATED.format(
            service=service["name"],
            master=master["name"],
            date=bd_show,
            time=tm,
        )
        await callback.message.edit_text(
            user_text,
            reply_markup=booking_confirm_kb(booking_id),
            parse_mode="HTML",
        )
    await callback.answer()

    if ADMIN_ID:
        try:
            admin_text = BOOKING_NOTIFY_ADMIN.format(
                name=_user_line(callback),
                user_id=u.id,
                service=service["name"],
                master=master["name"],
                date=bd_show,
                time=tm,
            )
            await callback.bot.send_message(ADMIN_ID, admin_text)
        except Exception:
            pass


@router.callback_query(F.data.startswith("bcf:"))
async def do_confirm_booking(callback: CallbackQuery, state: FSMContext) -> None:
    bid = int(callback.data.split(":", 1)[1])
    ok = await confirm_booking_by_telegram_user(bid, callback.from_user.id)
    if not ok:
        await callback.answer("Запись уже подтверждена или не найдена.")
        return
    detail = await get_booking_for_telegram_user(bid, callback.from_user.id)
    if detail:
        _, svc, d, t, master, _ = detail
        text = BOOKING_CONFIRMED_USER.format(
            service=svc, master=master, date=_fmt_date(d), time=t,
        )
    else:
        text = "Запись подтверждена! ✅"
    await callback.message.edit_text(
        text, reply_markup=bookings_empty_keyboard(), parse_mode="HTML",
    )
    await callback.answer()


# ── Prepayment client callbacks ───────────────────────────────


@router.callback_query(F.data.startswith("pay_done:"))
async def pay_done(callback: CallbackQuery, state: FSMContext) -> None:
    bid = int(callback.data.split(":", 1)[1])
    bk = await get_booking_by_id(bid)
    if not bk or bk["status"] != BookingStatus.AWAITING_PAYMENT.value:
        await callback.answer(PREPAYMENT_BOOKING_EXPIRED, show_alert=True)
        return

    if await has_payment_reported(bid):
        await callback.answer(PREPAYMENT_ALREADY_REPORTED, show_alert=True)
        return

    ok = await mark_payment_reported(bid)
    if not ok:
        await callback.answer(PREPAYMENT_BOOKING_EXPIRED, show_alert=True)
        return

    await callback.message.edit_text(
        PREPAYMENT_SENT_FOR_REVIEW,
        reply_markup=prepayment_sent_kb(),
    )
    await callback.answer()

    if ADMIN_ID:
        try:
            bd_show = _fmt_date(bk["booking_date"])
            admin_text = PREPAYMENT_REVIEW_ADMIN.format(
                name=_user_line(callback),
                user_id=callback.from_user.id,
                service=bk["service_name"],
                master=bk["master_name"],
                date=bd_show,
                time=bk["start_time"],
                amount=PREPAYMENT_AMOUNT,
            )
            await callback.bot.send_message(
                ADMIN_ID,
                admin_text,
                reply_markup=admin_payment_review_kb(bid, bk["client_id"]),
            )
        except Exception:
            pass


@router.callback_query(F.data.startswith("pay_cancel:"))
async def pay_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    bid = int(callback.data.split(":", 1)[1])
    ok = await cancel_booking_for_telegram_user(bid, callback.from_user.id)
    if not ok:
        await callback.answer(NOT_FOUND)
        return
    rows = await list_active_for_telegram_user(callback.from_user.id)
    await _show_my_bookings(callback, rows, prefix=CANCELLED)
    await callback.answer()


@router.callback_query(F.data == "menu:my")
async def menu_my(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    rows = await list_active_for_telegram_user(callback.from_user.id)
    await _show_my_bookings(callback, rows)
    await callback.answer()


@router.callback_query(F.data.startswith("cn:"))
async def do_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    bid = int(callback.data.split(":", 1)[1])
    ok = await cancel_booking_for_telegram_user(bid, callback.from_user.id)
    if not ok:
        await callback.answer(NOT_FOUND)
        return
    rows = await list_active_for_telegram_user(callback.from_user.id)
    await _show_my_bookings(callback, rows, prefix=CANCELLED)
    await callback.answer()


# ── Waitlist handlers ─────────────────────────────────────────────


@router.callback_query(F.data.startswith("wl_join:"))
async def wl_join(callback: CallbackQuery, state: FSMContext) -> None:
    parts = callback.data.split(":")
    if len(parts) != 4:
        await callback.answer(NOT_FOUND)
        return
    _, sid_s, mid_s, iso_date = parts
    sid, mid = int(sid_s), int(mid_s)

    service = await get_service(sid)
    master = await get_master(mid)
    if not service or not master:
        await callback.answer(NOT_FOUND)
        return

    u = callback.from_user
    name = " ".join(filter(None, [u.first_name, u.last_name])) or None
    client_id = await upsert_client(u.id, u.username, name)

    existing = await find_existing_active(client_id, sid, mid, iso_date)
    if existing:
        await callback.answer(WAITLIST_ALREADY_EXISTS, show_alert=True)
        return

    entry_id = await create_waitlist_entry(
        client_id=client_id,
        telegram_user_id=u.id,
        service_id=sid,
        master_id=mid,
        desired_date=iso_date,
    )
    if entry_id is None:
        await callback.answer(WAITLIST_ALREADY_EXISTS, show_alert=True)
        return

    text = WAITLIST_JOINED.format(
        service=service["name"],
        master=master["name"],
        date=_fmt_date(iso_date),
    )
    await callback.message.edit_text(
        text, reply_markup=waitlist_joined_kb(), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "wl_list")
async def wl_list(callback: CallbackQuery, state: FSMContext) -> None:
    entries = await list_active_for_client(callback.from_user.id)
    if not entries:
        await callback.message.edit_text(
            WAITLIST_LIST_EMPTY,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="↩️ Назад", callback_data="menu:my")],
            ]),
        )
        await callback.answer()
        return

    lines: list[str] = []
    btn_entries: list[tuple[int, str]] = []
    for i, e in enumerate(entries, 1):
        d_human = _fmt_date(e["desired_date"])
        if e["status"] == "offered" and e.get("offered_start_time"):
            lines.append(WAITLIST_ENTRY_LINE_OFFERED.format(
                n=i,
                service=e["service_name"],
                master=e["master_name"],
                date=d_human,
                time=e["offered_start_time"],
            ))
        else:
            lines.append(WAITLIST_ENTRY_LINE_ACTIVE.format(
                n=i,
                service=e["service_name"],
                master=e["master_name"],
                date=d_human,
            ))
        short = f"{e['service_name'][:12]} · {d_human}"
        btn_entries.append((e["id"], short))

    text = WAITLIST_LIST_TITLE + "\n".join(lines)
    await callback.message.edit_text(
        text, reply_markup=waitlist_list_kb(btn_entries), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("wl_cancel:"))
async def wl_do_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    eid = int(callback.data.split(":", 1)[1])
    ok = await cancel_waitlist_entry(eid, callback.from_user.id)
    if not ok:
        await callback.answer(NOT_FOUND)
        return

    entries = await list_active_for_client(callback.from_user.id)
    if not entries:
        await callback.message.edit_text(
            f"{WAITLIST_CANCELLED}\n\n{WAITLIST_LIST_EMPTY}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="↩️ Назад", callback_data="menu:my")],
            ]),
        )
    else:
        lines: list[str] = []
        btn_entries: list[tuple[int, str]] = []
        for i, e in enumerate(entries, 1):
            d_human = _fmt_date(e["desired_date"])
            lines.append(WAITLIST_ENTRY_LINE_ACTIVE.format(
                n=i,
                service=e["service_name"],
                master=e["master_name"],
                date=d_human,
            ))
            short = f"{e['service_name'][:12]} · {d_human}"
            btn_entries.append((e["id"], short))
        text = f"{WAITLIST_CANCELLED}\n\n{WAITLIST_LIST_TITLE}" + "\n".join(lines)
        await callback.message.edit_text(
            text, reply_markup=waitlist_list_kb(btn_entries), parse_mode="HTML",
        )
    await callback.answer()


@router.callback_query(F.data.startswith("wl_accept:"))
async def wl_accept(callback: CallbackQuery, state: FSMContext) -> None:
    eid = int(callback.data.split(":", 1)[1])
    entry = await get_entry_by_id(eid)
    if not entry or entry["telegram_user_id"] != callback.from_user.id:
        await callback.answer(NOT_FOUND)
        return

    accepted = await accept_offer_atomic(eid)
    if accepted is None:
        await callback.message.edit_text(
            WAITLIST_OFFER_EXPIRED,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="↩️ Главное меню", callback_data="menu:home")],
            ]),
        )
        await callback.answer()
        return

    start_time = accepted["offered_start_time"]
    end_time = accepted["offered_end_time"]
    bd = accepted["desired_date"]
    sid = accepted["service_id"]
    mid = accepted["master_id"]

    service = await get_service(sid)
    master = await get_master(mid)
    if not service or not master:
        await reactivate_entry(eid)
        await callback.answer(NOT_FOUND)
        return

    access = await _check_booking_allowed(callback.from_user.id)
    if not access.allowed:
        await reactivate_entry(eid)
        await callback.message.edit_text(access.text, reply_markup=access.keyboard)
        await callback.answer()
        return

    slots = await generate_available_slots(
        mid, date.fromisoformat(bd), service["duration_minutes"],
    )
    if start_time not in slots:
        await reactivate_entry(eid)
        await callback.message.edit_text(
            WAITLIST_SLOT_TAKEN,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="↩️ Главное меню", callback_data="menu:home")],
            ]),
        )
        await callback.answer()
        return

    u = callback.from_user
    name = " ".join(filter(None, [u.first_name, u.last_name])) or None
    client_id = await upsert_client(u.id, u.username, name)

    initial_status = (
        BookingStatus.AWAITING_PAYMENT if PREPAYMENT_ENABLED
        else BookingStatus.PENDING_CONFIRMATION
    )

    try:
        booking_id = await create_booking(
            client_id=client_id,
            master_id=mid,
            service_id=sid,
            booking_date=bd,
            start_time=start_time,
            end_time=end_time,
            duration_minutes=service["duration_minutes"],
            status=initial_status,
        )
    except aiosqlite.IntegrityError:
        await reactivate_entry(eid)
        await callback.message.edit_text(
            WAITLIST_SLOT_TAKEN,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="↩️ Главное меню", callback_data="menu:home")],
            ]),
        )
        await callback.answer()
        return

    bd_show = _fmt_date(bd)

    if PREPAYMENT_ENABLED:
        instructions = PREPAYMENT_INSTRUCTIONS.format(amount=PREPAYMENT_AMOUNT)
        user_text = PREPAYMENT_REQUIRED.format(
            service=service["name"],
            master=master["name"],
            date=bd_show,
            time=start_time,
            amount=PREPAYMENT_AMOUNT,
            instructions=instructions,
            hold_min=PREPAYMENT_HOLD_MINUTES,
        )
        await callback.message.edit_text(
            user_text,
            reply_markup=prepayment_kb(booking_id),
            parse_mode="HTML",
        )
    else:
        user_text = BOOKING_CREATED.format(
            service=service["name"],
            master=master["name"],
            date=bd_show,
            time=start_time,
        )
        await callback.message.edit_text(
            user_text,
            reply_markup=booking_confirm_kb(booking_id),
            parse_mode="HTML",
        )
    await callback.answer()

    if ADMIN_ID:
        try:
            admin_text = WAITLIST_NOTIFY_ADMIN.format(
                name=_user_line(callback),
                user_id=u.id,
                service=service["name"],
                master=master["name"],
                date=bd_show,
                time=start_time,
            )
            await callback.bot.send_message(ADMIN_ID, admin_text)
        except Exception:
            pass


@router.callback_query(F.data.startswith("wl_decline:"))
async def wl_decline(callback: CallbackQuery, state: FSMContext) -> None:
    eid = int(callback.data.split(":", 1)[1])
    ok = await cancel_waitlist_entry(eid, callback.from_user.id)
    if not ok:
        await callback.answer(NOT_FOUND)
        return
    await callback.message.edit_text(
        WAITLIST_DECLINED,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="↩️ Главное меню", callback_data="menu:home")],
        ]),
    )
    await callback.answer()
