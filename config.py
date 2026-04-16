import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)

if not BOT_TOKEN:
    raise RuntimeError("Укажите BOT_TOKEN в .env")

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
START_PHOTO_PATH = ASSETS_DIR / "welcome.jpg"

# Шаг сетки свободных слотов (минуты)
SLOT_STEP_MINUTES = 15

# Минимальный запас времени до ближайшего слота при записи на сегодня (минуты).
MIN_BOOKING_LEAD_MINUTES = 30

# За сколько часов до визита запись должна быть подтверждена клиентом,
# иначе она автоматически отменяется.
CONFIRMATION_DEADLINE_HOURS = 12

# Час отправки утреннего напоминания в день визита (по локальному времени сервера).
SAME_DAY_REMINDER_HOUR = 9

MAX_ACTIVE_BOOKINGS_PER_CLIENT = 3
AUTO_BLACKLIST_NO_SHOW_THRESHOLD = 3

WAITLIST_OFFER_TTL_MINUTES = 15

# ── Предоплата ────────────────────────────────────────────────
PREPAYMENT_ENABLED = True
PREPAYMENT_AMOUNT = 500
PREPAYMENT_INSTRUCTIONS = "Переведите {amount} ₽ на карту: 1234 5678 9012 3456 (Сбербанк, Иванов И.И.)"
PREPAYMENT_HOLD_MINUTES = 30

# ── Лояльность ────────────────────────────────────────────────
LOYALTY_ENABLED = True
LOYALTY_REWARD_PER_COMPLETED_BOOKING = 50

ABOUT = {
    "company": "Beauty Studio Aurora",
    "description": (
        "Небольшая уютная студия, где важны комфорт, аккуратность "
        "и внимательное отношение к каждому гостю."
    ),
    "address": "г. Москва, ул. Примерная, 10",
    "work_time": "Ежедневно: 10:00 - 20:00",
    "phone": "+7 (900) 123-45-67",
    "instagram": "@aurora_studio",
    "telegram": "@aurora_support",
}
