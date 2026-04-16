START = (
    "Добро пожаловать! ✨\n\n"
    "Я помогу выбрать услугу и быстро оформить запись.\n"
    "Выберите, с чего начнем:"
)

START_CAPTION = (
    "Рады видеть вас в {company} 💛\n\n"
    "Я помогу записаться в пару кликов.\n"
    "Нажмите нужный раздел ниже:"
)

CHOOSE_SERVICE = "Выберите услугу ✨"
CHOOSE_MASTER = "Выберите специалиста 👤"
CHOOSE_DATE = "Отлично! Теперь выберите удобную дату 🗓"
CHOOSE_TIME = "Почти готово! Выберите время ⏰"
NO_SLOTS_FOR_DATE = "На эту дату нет свободных окон. Попробуйте другую дату 🗓"
CONFIRM_PROMPT = "Проверьте, пожалуйста, детали записи:"

SERVICE_INFO = (
    "{emoji} <b>{name}</b>\n"
    "{description}"
)

BOOKING_SAVED_USER = (
    "Готово! Ваша запись подтверждена ✅\n\n"
    "<b>{service}</b>\n"
    "👤 {master}\n"
    "📅 {date}\n"
    "⏰ {time}\n\n"
    "Будем ждать вас!"
)

BOOKING_CREATED = (
    "Запись оформлена ⏳\n\n"
    "<b>{service}</b>\n"
    "👤 {master}\n"
    "📅 {date}\n"
    "⏰ {time}\n\n"
    "Пожалуйста, подтвердите визит кнопкой ниже 👇"
)

BOOKING_CONFIRMED_USER = (
    "Запись подтверждена! ✅\n\n"
    "<b>{service}</b>\n"
    "👤 {master}\n"
    "📅 {date}\n"
    "⏰ {time}\n\n"
    "Будем ждать вас!"
)

AUTO_CANCELLED_USER = (
    "⚠️ Запись автоматически отменена\n\n"
    "<b>{service}</b>\n"
    "👤 {master}\n"
    "📅 {date}\n"
    "⏰ {time}\n\n"
    "Запись не была подтверждена вовремя.\n"
    "Вы можете записаться снова."
)

AUTO_CANCELLED_ADMIN = (
    "⚠️ Авто-отмена (не подтверждена)\n"
    "Клиент id: {user_id}\n"
    "Услуга: {service}\n"
    "Мастер: {master}\n"
    "Дата: {date}\n"
    "Время: {time}"
)

BOOKING_NOTIFY_ADMIN = (
    "📥 Новая запись\n"
    "Клиент: {name} (id: {user_id})\n"
    "Услуга: {service}\n"
    "Мастер: {master}\n"
    "Дата: {date}\n"
    "Время: {time}"
)

REMINDER_24H = (
    "🔔 Напоминаем! Завтра у вас запись:\n\n"
    "<b>{service}</b>\n"
    "👤 {master}\n"
    "📅 {date}\n"
    "⏰ {time}\n\n"
    "Ждём вас!"
)

REMINDER_2H = (
    "⏰ Скоро! Через 2 часа у вас визит:\n\n"
    "<b>{service}</b>\n"
    "👤 {master}\n"
    "📅 {date}\n"
    "⏰ {time}\n\n"
    "До встречи!"
)

REMINDER_SAME_DAY = (
    "☀️ Доброе утро! Сегодня у вас запись:\n\n"
    "<b>{service}</b>\n"
    "👤 {master}\n"
    "📅 {date}\n"
    "⏰ {time}\n\n"
    "Хорошего дня и до встречи!"
)

BOOKING_RESCHEDULED_USER = (
    "🔁 Ваша запись перенесена\n\n"
    "<b>{service}</b>\n"
    "👤 {master}\n"
    "📅 {date}\n"
    "⏰ {time}\n\n"
    "Пожалуйста, подтвердите визит 👇"
)

BOOKING_BLACKLISTED = (
    "⚠️ Запись временно недоступна.\n\n"
    "Если вы считаете, что это ошибка, свяжитесь с нами."
)

BOOKING_LIMIT_REACHED = (
    "⚠️ У вас уже {count} активных записей.\n"
    "Максимум — {max}.\n\n"
    "Вы можете отменить одну из текущих записей, "
    "чтобы оформить новую."
)

MY_BOOKINGS_EMPTY = "У вас пока нет активных записей"
MY_BOOKINGS_TITLE = "Ваши записи 📅\n\n"

CANCELLED = "Запись отменена ✅"
NOT_FOUND = "Не удалось найти запись."

# ── Waitlist ──────────────────────────────────────────────────────

WAITLIST_NO_SLOTS = (
    "На <b>{date}</b> свободных слотов нет 😔\n\n"
    "Если кто-то отменит запись — бот сразу предложит "
    "вам освободившееся окно."
)

WAITLIST_JOINED = (
    "✅ Вы в листе ожидания\n\n"
    "💼 {service}\n"
    "👤 {master}\n"
    "📅 {date}\n\n"
    "Если освободится окно — я сразу напишу!"
)

WAITLIST_ALREADY_EXISTS = "Вы уже в листе ожидания на эту дату 👌"

WAITLIST_OFFER = (
    "🔔 Освободилось окно!\n\n"
    "💼 <b>{service}</b>\n"
    "👤 {master}\n"
    "📅 {date}\n"
    "⏰ {time_start} – {time_end}\n\n"
    "У вас <b>{ttl} мин</b>, чтобы забрать это время."
)

WAITLIST_ACCEPTED = (
    "🎉 Отлично! Окно из листа ожидания — ваше.\n\n"
    "Пожалуйста, подтвердите визит кнопкой ниже 👇"
)

WAITLIST_OFFER_EXPIRED = (
    "⏳ Предложение истекло.\n"
    "Вы по-прежнему в листе ожидания — "
    "напишу, когда появится новое окно."
)

WAITLIST_SLOT_TAKEN = (
    "😔 Это окно уже заняли.\n"
    "Вы по-прежнему в листе ожидания — "
    "напишу, когда появится новое окно."
)

WAITLIST_DECLINED = "Вы отказались от предложенного окна."

WAITLIST_CANCELLED = "Заявка из листа ожидания отменена ✅"

WAITLIST_LIST_TITLE = "🔔 Лист ожидания\n\n"

WAITLIST_LIST_EMPTY = "У вас нет активных заявок в листе ожидания."

WAITLIST_ENTRY_LINE_ACTIVE = (
    "{n}. 💼 {service} · 👤 {master} · 📅 {date}\n"
    "   Статус: в очереди"
)

WAITLIST_ENTRY_LINE_OFFERED = (
    "{n}. 💼 {service} · 👤 {master} · 📅 {date}\n"
    "   Статус: предложено окно {time}"
)

WAITLIST_NOTIFY_ADMIN = (
    "📥 Запись из листа ожидания\n"
    "Клиент: {name} (id: {user_id})\n"
    "Услуга: {service}\n"
    "Мастер: {master}\n"
    "Дата: {date}\n"
    "Время: {time}"
)

# ── Prepayment ────────────────────────────────────────────────

PREPAYMENT_REQUIRED = (
    "💳 Для оформления записи нужна предоплата\n\n"
    "<b>{service}</b>\n"
    "👤 {master}\n"
    "📅 {date}\n"
    "⏰ {time}\n\n"
    "💰 Сумма: {amount} ₽\n"
    "{instructions}\n\n"
    "После перевода нажмите «✅ Я оплатил»\n"
    "⏳ На оплату отведено {hold_min} мин"
)

PREPAYMENT_SENT_FOR_REVIEW = (
    "⏳ Платёж отправлен на проверку администратору.\n"
    "Мы сообщим о результате."
)

PREPAYMENT_ALREADY_REPORTED = (
    "⏳ Вы уже сообщили об оплате.\n"
    "Ожидайте подтверждения от администратора."
)

PREPAYMENT_CONFIRMED_USER = (
    "✅ Предоплата подтверждена!\n\n"
    "<b>{service}</b>\n"
    "👤 {master}\n"
    "📅 {date}\n"
    "⏰ {time}\n\n"
    "Пожалуйста, подтвердите визит кнопкой ниже 👇"
)

PREPAYMENT_REJECTED_USER = (
    "❌ Предоплата не подтверждена, запись отменена.\n\n"
    "Если у вас есть вопросы — свяжитесь с нами."
)

PREPAYMENT_TIMEOUT_USER = (
    "⏳ Время на оплату истекло.\n\n"
    "<b>{service}</b>\n"
    "👤 {master}\n"
    "📅 {date}\n"
    "⏰ {time}\n\n"
    "Запись отменена, слот освобождён.\n"
    "Вы можете записаться снова."
)

PREPAYMENT_TIMEOUT_ADMIN = (
    "⏳ Авто-отмена (не оплачено)\n"
    "Клиент id: {user_id}\n"
    "Услуга: {service}\n"
    "Мастер: {master}\n"
    "Дата: {date}\n"
    "Время: {time}"
)

PREPAYMENT_REVIEW_ADMIN = (
    "💳 Оплата на проверку\n"
    "Клиент: {name} (id: {user_id})\n"
    "Услуга: {service}\n"
    "Мастер: {master}\n"
    "Дата: {date}\n"
    "Время: {time}\n"
    "Сумма: {amount} ₽"
)

PREPAYMENT_BOOKING_EXPIRED = "Время на оплату истекло. Запись отменена."

ABOUT_TEXT = (
    "ℹ️ <b>{company}</b>\n\n"
    "{description}\n\n"
    "📍 <b>Адрес:</b> {address}\n"
    "🕒 <b>Время работы:</b> {work_time}\n"
    "📞 <b>Телефон:</b> {phone}\n"
    "📷 <b>Instagram:</b> {instagram}\n"
    "💬 <b>Telegram:</b> {telegram}"
)

LOYALTY_REASON_LABELS = {
    "booking_completed_reward": "Бонус за выполненную запись",
    "admin_manual_add": "Начисление администратором",
    "admin_manual_subtract": "Списание администратором",
    "bonus_spent": "Списание бонусов",
    "correction": "Корректировка",
}
