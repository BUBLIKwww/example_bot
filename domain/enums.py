from enum import Enum


class BookingStatus(str, Enum):
    AWAITING_PAYMENT = "awaiting_payment"
    PENDING_CONFIRMATION = "pending_confirmation"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"


class ConfirmationStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class WaitlistStatus(str, Enum):
    ACTIVE = "active"
    OFFERED = "offered"
    ACCEPTED = "accepted"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class ReminderType(str, Enum):
    REMINDER_24H = "reminder_24h"
    REMINDER_2H = "reminder_2h"
    REMINDER_SAME_DAY = "reminder_same_day"


class ReminderStatus(str, Enum):
    PENDING = "pending"
    SENT = "sent"
    SKIPPED = "skipped"
    FAILED = "failed"


class ClientPackageStatus(str, Enum):
    ACTIVE = "active"
    EXHAUSTED = "exhausted"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class LoyaltyReason(str, Enum):
    """Фиксированные значения reason в loyalty_transactions."""

    BOOKING_COMPLETED_REWARD = "booking_completed_reward"
    ADMIN_MANUAL_ADD = "admin_manual_add"
    ADMIN_MANUAL_SUBTRACT = "admin_manual_subtract"
    BONUS_SPENT = "bonus_spent"
    CORRECTION = "correction"
