# Telegram-бот записи на услуги

Python, aiogram 3, SQLite.

## Настройка

1. Создайте виртуальное окружение и установите зависимости:

```bash
cd bot_example
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

2. Скопируйте `.env.example` в `.env` и укажите данные:

- `BOT_TOKEN` — токен бота от [@BotFather](https://t.me/BotFather)
- `ADMIN_ID` — числовой Telegram ID администратора (уведомления о новых записях). Если `0` или пусто, уведомления не отправляются

3. Запуск (из папки проекта):

```bash
python bot.py
```

При первом запуске создаётся `database/bookings.db`, применяется схема, выполняется сид тестовых данных (мастера, услуги, расписание). Старая плоская таблица `bookings` при наличии переносится в новую модель.

## Архитектура (масштабирование)

- `domain/` — перечисления статусов и будущих сущностей (`BookingStatus`, `WaitlistStatus`, типы напоминаний, лояльность).
- `database/` — подключение, `schema.sql` (в коде `schema.py`), `bootstrap.py` (инициализация), `seed.py`, `legacy.py` (миграция со старой схемы), `repositories/` — доступ к таблицам.
- `services/` — бизнес-логика без Telegram: `slot_engine.py` (слоты), `timeutil.py`.
- `handlers/`, `keyboards/`, `texts/`, `assets/` — как раньше, сценарии UI.

Таблицы под будущие фичи уже созданы (пустые или не используются в этапе 1): `service_addons`, `waitlist`, `blacklist`, `no_show_stats`, `packages`, `package_usages`, `loyalty_transactions`, `reminders_log`, `reviews`.

## Этап 1 (текущий сценарий)

Запись: **услуга → мастер → дата (14 дней) → свободные слоты по расписанию и длительности услуги → подтверждение**. Учитываются рабочие окна, перерывы и уже занятые интервалы мастера. «Мои записи» и отмена по кнопкам к записям.

## Изображения (необязательно)

Имена файлов задаются в БД (`services.photo_filename`), файлы кладутся в `assets/`:

- `assets/welcome.jpg` — приветствие `/start`
- `assets/haircut.jpg`, `coloring.jpg`, `manicure.jpg`, `consultation.jpg` — услуги из сида
