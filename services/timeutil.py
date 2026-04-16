from datetime import date, datetime, timedelta

_MONTHS_GENITIVE_RU = (
    "", "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)
_MONTHS_SHORT_RU = (
    "", "янв", "фев", "мар", "апр", "мая", "июн",
    "июл", "авг", "сен", "окт", "ноя", "дек",
)
_WEEKDAYS_SHORT_RU = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")


def add_minutes_to_time_str(hhmm: str, minutes: int) -> str:
    t = datetime.strptime(hhmm, "%H:%M")
    end = t + timedelta(minutes=minutes)
    return end.strftime("%H:%M")


def fmt_date_human(d: date) -> str:
    """'Пт, 25 апреля' — человекочитаемая дата для кнопок и сообщений."""
    wd = _WEEKDAYS_SHORT_RU[d.weekday()]
    return f"{wd}, {d.day} {_MONTHS_GENITIVE_RU[d.month]}"


def fmt_date_compact(d: date) -> str:
    """'Пн 13 апр' — компактный формат для сетки кнопок."""
    wd = _WEEKDAYS_SHORT_RU[d.weekday()]
    return f"{wd} {d.day} {_MONTHS_SHORT_RU[d.month]}"


_BOOKING_DT_FMT = "%Y-%m-%d %H:%M"


def booking_to_datetime(booking_date: str, start_time: str) -> datetime:
    """Единый способ собрать datetime из booking_date (YYYY-MM-DD) и start_time (HH:MM)."""
    return datetime.strptime(f"{booking_date} {start_time}", _BOOKING_DT_FMT)
