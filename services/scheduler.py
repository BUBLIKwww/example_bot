"""Фоновые задачи: авто-отмена, напоминания, лист ожидания."""

import asyncio
import logging
from datetime import date, datetime, timedelta

from aiogram import Bot

from config import (
    ADMIN_ID,
    CONFIRMATION_DEADLINE_HOURS,
    MAX_ACTIVE_BOOKINGS_PER_CLIENT,
    PREPAYMENT_ENABLED,
    PREPAYMENT_HOLD_MINUTES,
    SAME_DAY_REMINDER_HOUR,
    WAITLIST_OFFER_TTL_MINUTES,
)
from database.repositories.blacklist import is_blacklisted
from database.repositories.bookings import (
    auto_cancel_booking,
    auto_cancel_payment_hold,
    count_active_future_bookings,
    list_confirmed_upcoming,
    list_expired_payment_hold,
    list_pending_unconfirmed,
)
from database.repositories.reminders import list_sent_types_for_bookings, log_reminder
from database.repositories.waitlist import (
    expire_past_date_entries,
    has_active_offer_for_slot,
    list_due_entries_for_processing,
    mark_expired_offers,
    mark_offered,
)
from domain.enums import ReminderType
from keyboards.inline import reminder_kb, waitlist_offer_kb
from services.slot_engine import generate_available_slots
from services.timeutil import add_minutes_to_time_str, booking_to_datetime, fmt_date_human
from texts.ru import (
    AUTO_CANCELLED_ADMIN,
    AUTO_CANCELLED_USER,
    PREPAYMENT_TIMEOUT_ADMIN,
    PREPAYMENT_TIMEOUT_USER,
    REMINDER_2H,
    REMINDER_24H,
    REMINDER_SAME_DAY,
    WAITLIST_OFFER,
    WAITLIST_OFFER_EXPIRED,
)

log = logging.getLogger(__name__)

SCHEDULER_INTERVAL_SECONDS = 300

_REMINDER_TEMPLATES = {
    ReminderType.REMINDER_24H: REMINDER_24H,
    ReminderType.REMINDER_2H: REMINDER_2H,
    ReminderType.REMINDER_SAME_DAY: REMINDER_SAME_DAY,
}


async def _cancel_expired_payment_hold(bot: Bot) -> None:
    if not PREPAYMENT_ENABLED:
        return

    expired = await list_expired_payment_hold(PREPAYMENT_HOLD_MINUTES)
    for row in expired:
        ok = await auto_cancel_payment_hold(row["id"])
        if not ok:
            continue

        log.info("Auto-cancelled payment hold for booking %s", row["id"])

        date_human = fmt_date_human(
            datetime.strptime(row["booking_date"], "%Y-%m-%d").date()
        )
        user_text = PREPAYMENT_TIMEOUT_USER.format(
            service=row["service_name"],
            master=row["master_name"],
            date=date_human,
            time=row["start_time"],
        )
        try:
            await bot.send_message(row["telegram_user_id"], user_text, parse_mode="HTML")
        except Exception:
            log.warning("Cannot notify user %s about payment timeout", row["telegram_user_id"])

        if ADMIN_ID:
            try:
                await bot.send_message(
                    ADMIN_ID,
                    PREPAYMENT_TIMEOUT_ADMIN.format(
                        service=row["service_name"],
                        master=row["master_name"],
                        date=date_human,
                        time=row["start_time"],
                        user_id=row["telegram_user_id"],
                    ),
                )
            except Exception:
                log.warning("Cannot notify admin about payment timeout %s", row["id"])


async def _cancel_expired_unconfirmed(bot: Bot) -> None:
    deadline = datetime.now() + timedelta(hours=CONFIRMATION_DEADLINE_HOURS)

    pending = await list_pending_unconfirmed()
    for row in pending:
        bdt = booking_to_datetime(row["booking_date"], row["start_time"])
        if bdt > deadline:
            continue

        ok = await auto_cancel_booking(row["id"])
        if not ok:
            continue

        log.info("Auto-cancelled unconfirmed booking %s", row["id"])

        date_human = fmt_date_human(
            datetime.strptime(row["booking_date"], "%Y-%m-%d").date()
        )
        user_text = AUTO_CANCELLED_USER.format(
            service=row["service_name"],
            master=row["master_name"],
            date=date_human,
            time=row["start_time"],
        )
        try:
            await bot.send_message(row["telegram_user_id"], user_text, parse_mode="HTML")
        except Exception:
            log.warning("Cannot notify user %s about auto-cancel", row["telegram_user_id"])

        if ADMIN_ID:
            try:
                await bot.send_message(
                    ADMIN_ID,
                    AUTO_CANCELLED_ADMIN.format(
                        service=row["service_name"],
                        master=row["master_name"],
                        date=date_human,
                        time=row["start_time"],
                        user_id=row["telegram_user_id"],
                    ),
                )
            except Exception:
                log.warning("Cannot notify admin about auto-cancel %s", row["id"])


def _due_reminders(
    bdt: datetime,
    now: datetime,
    interval: timedelta,
) -> list[ReminderType]:
    """Вернуть список типов напоминаний, чьё окно отправки сейчас активно."""
    due: list[ReminderType] = []

    target_24h = bdt - timedelta(hours=24)
    if target_24h <= now < target_24h + interval:
        due.append(ReminderType.REMINDER_24H)

    target_2h = bdt - timedelta(hours=2)
    if target_2h <= now < target_2h + interval:
        due.append(ReminderType.REMINDER_2H)

    same_day_dt = bdt.replace(hour=SAME_DAY_REMINDER_HOUR, minute=0, second=0, microsecond=0)
    if (
        bdt.date() == now.date()
        and same_day_dt <= now < same_day_dt + interval
        and now < bdt
    ):
        due.append(ReminderType.REMINDER_SAME_DAY)

    return due


async def _send_reminders(bot: Bot) -> None:
    now = datetime.now()
    interval = timedelta(seconds=SCHEDULER_INTERVAL_SECONDS)

    bookings = await list_confirmed_upcoming()
    if not bookings:
        return

    booking_ids = [b["id"] for b in bookings]
    already_sent = await list_sent_types_for_bookings(booking_ids)

    for row in bookings:
        bdt = booking_to_datetime(row["booking_date"], row["start_time"])
        due = _due_reminders(bdt, now, interval)
        if not due:
            continue

        sent_set = already_sent.get(row["id"], set())
        date_human = fmt_date_human(bdt.date())

        for rtype in due:
            if rtype.value in sent_set:
                continue

            text = _REMINDER_TEMPLATES[rtype].format(
                service=row["service_name"],
                master=row["master_name"],
                date=date_human,
                time=row["start_time"],
            )
            status = "sent"
            try:
                await bot.send_message(
                    row["telegram_user_id"],
                    text,
                    parse_mode="HTML",
                    reply_markup=reminder_kb(),
                )
            except Exception:
                status = "failed"
                log.warning(
                    "Failed to send %s for booking %s to user %s",
                    rtype.value,
                    row["id"],
                    row["telegram_user_id"],
                )

            await log_reminder(
                booking_id=row["id"],
                reminder_type=rtype.value,
                scheduled_for=bdt.isoformat(),
                status=status,
            )

            if status == "sent":
                log.info("Sent %s for booking %s", rtype.value, row["id"])


async def _process_waitlist(bot: Bot) -> None:
    expired = await mark_expired_offers()
    if expired:
        log.info("Waitlist: %d expired offers re-queued", len(expired))
        for entry in expired:
            try:
                await bot.send_message(
                    entry["telegram_user_id"],
                    WAITLIST_OFFER_EXPIRED,
                    reply_markup=reminder_kb(),
                )
            except Exception:
                log.warning(
                    "Waitlist: failed to notify user %s about expired offer %s",
                    entry["telegram_user_id"], entry["id"],
                )

    expired_past = await expire_past_date_entries()
    if expired_past:
        log.info("Waitlist: %d past-date entries expired", expired_past)

    entries = await list_due_entries_for_processing()
    if not entries:
        return

    for entry in entries:
        tg_uid = entry["telegram_user_id"]

        if await is_blacklisted(tg_uid):
            log.info("Waitlist: skip entry %s — blacklisted", entry["id"])
            continue

        active_count = await count_active_future_bookings(tg_uid)
        if active_count >= MAX_ACTIVE_BOOKINGS_PER_CLIENT:
            log.info("Waitlist: skip entry %s — booking limit reached", entry["id"])
            continue

        slots = await generate_available_slots(
            entry["master_id"],
            date.fromisoformat(entry["desired_date"]),
            entry["duration_minutes"],
        )
        if not slots:
            continue

        offered_slot = None
        for slot in slots:
            already = await has_active_offer_for_slot(
                entry["master_id"], entry["desired_date"], slot,
            )
            if not already:
                offered_slot = slot
                break

        if offered_slot is None:
            continue

        end_time = add_minutes_to_time_str(offered_slot, entry["duration_minutes"])
        expires_at = (
            datetime.now() + timedelta(minutes=WAITLIST_OFFER_TTL_MINUTES)
        ).isoformat(timespec="seconds")

        ok = await mark_offered(entry["id"], offered_slot, end_time, expires_at)
        if not ok:
            continue

        date_human = fmt_date_human(date.fromisoformat(entry["desired_date"]))
        text = WAITLIST_OFFER.format(
            service=entry["service_name"],
            master=entry["master_name"],
            date=date_human,
            time_start=offered_slot,
            time_end=end_time,
            ttl=WAITLIST_OFFER_TTL_MINUTES,
        )
        try:
            await bot.send_message(
                tg_uid,
                text,
                parse_mode="HTML",
                reply_markup=waitlist_offer_kb(entry["id"]),
            )
            log.info(
                "Waitlist: offered slot %s to entry %s (user %s)",
                offered_slot, entry["id"], tg_uid,
            )
        except Exception:
            log.warning(
                "Waitlist: failed to notify user %s for entry %s",
                tg_uid, entry["id"],
            )


async def run_scheduler(bot: Bot) -> None:
    log.info("Scheduler started (interval: %ds)", SCHEDULER_INTERVAL_SECONDS)
    while True:
        try:
            await _cancel_expired_payment_hold(bot)
        except Exception:
            log.exception("Scheduler: payment hold task error")
        try:
            await _cancel_expired_unconfirmed(bot)
        except Exception:
            log.exception("Scheduler: cancel task error")
        try:
            await _send_reminders(bot)
        except Exception:
            log.exception("Scheduler: reminders task error")
        try:
            await _process_waitlist(bot)
        except Exception:
            log.exception("Scheduler: waitlist task error")
        await asyncio.sleep(SCHEDULER_INTERVAL_SECONDS)
