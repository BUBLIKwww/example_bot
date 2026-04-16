import re
from datetime import date

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from database.repositories.clients import (
    get_client_by_telegram_id,
    update_client_field,
    upsert_client,
)
from keyboards import profile_cancel_kb, profile_kb

router = Router()

_MONTHS_GEN = (
    "", "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)

_PHONE_RE = re.compile(r"^[\d\s\-+()]{7,20}$")
_BIRTH_RE = re.compile(r"^(\d{1,2})[./](\d{1,2})[./](\d{4})$")


class ProfileStates(StatesGroup):
    editing_name = State()
    editing_phone = State()
    editing_birth_date = State()
    editing_comment = State()


def _fmt_birth(iso: str | None) -> str:
    if not iso:
        return "не указана"
    try:
        d = date.fromisoformat(iso)
        return f"{d.day} {_MONTHS_GEN[d.month]} {d.year}"
    except (ValueError, IndexError):
        return iso


def _build_profile_text(client: dict) -> str:
    name = client.get("full_name") or "не указано"
    phone = client.get("phone") or "не указан"
    birth = _fmt_birth(client.get("birth_date"))
    comment = client.get("notes") or "не указан"
    username = f"@{client['username']}" if client.get("username") else "—"
    return (
        f"👤 <b>Ваш профиль</b>\n\n"
        f"Имя: {name}\n"
        f"📞 Телефон: {phone}\n"
        f"🎂 Дата рождения: {birth}\n"
        f"💬 Комментарий: {comment}\n\n"
        f"Username: {username}"
    )


async def _safe_show(
    source: CallbackQuery | Message,
    text: str,
    reply_markup,
    state: FSMContext,
):
    """Show profile screen safely from both text and photo messages."""
    if isinstance(source, CallbackQuery):
        msg = source.message
        try:
            await msg.edit_text(text, reply_markup=reply_markup, parse_mode="HTML")
        except TelegramBadRequest:
            try:
                await msg.delete()
            except TelegramBadRequest:
                pass
            await source.bot.send_message(
                source.from_user.id, text,
                reply_markup=reply_markup, parse_mode="HTML",
            )
    else:
        await source.answer(text, reply_markup=reply_markup, parse_mode="HTML")


async def _show_profile(source: CallbackQuery | Message, state: FSMContext):
    user = source.from_user
    await upsert_client(user.id, user.username, user.full_name)
    client = await get_client_by_telegram_id(user.id)
    if not client:
        text = "Не удалось загрузить профиль."
    else:
        text = _build_profile_text(client)
    await _safe_show(source, text, profile_kb(), state)


@router.callback_query(F.data == "menu:profile")
async def cb_profile(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await _show_profile(callback, state)
    await callback.answer()


@router.callback_query(F.data == "prf:cancel")
async def cb_profile_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await _show_profile(callback, state)
    await callback.answer()


# ── edit name ────────────────────────────────────────────────


@router.callback_query(F.data == "prf:edit_name")
async def cb_edit_name(callback: CallbackQuery, state: FSMContext):
    await state.set_state(ProfileStates.editing_name)
    await callback.message.edit_text(
        "Введите новое имя:", reply_markup=profile_cancel_kb(),
    )
    await callback.answer()


@router.message(ProfileStates.editing_name)
async def fsm_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not name or len(name) > 100:
        await message.answer(
            "Имя должно быть от 1 до 100 символов. Попробуйте ещё раз:",
            reply_markup=profile_cancel_kb(),
        )
        return
    client = await get_client_by_telegram_id(message.from_user.id)
    if client:
        await update_client_field(client["id"], "full_name", name)
    await state.clear()
    await _show_profile(message, state)


# ── edit phone ───────────────────────────────────────────────


@router.callback_query(F.data == "prf:edit_phone")
async def cb_edit_phone(callback: CallbackQuery, state: FSMContext):
    await state.set_state(ProfileStates.editing_phone)
    await callback.message.edit_text(
        "Введите номер телефона (например, +7 900 123-45-67):",
        reply_markup=profile_cancel_kb(),
    )
    await callback.answer()


@router.message(ProfileStates.editing_phone)
async def fsm_phone(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not _PHONE_RE.match(raw):
        await message.answer(
            "Некорректный формат телефона.\n"
            "Допустимы цифры, пробелы, дефисы, +, скобки (7–20 символов).\n"
            "Попробуйте ещё раз:",
            reply_markup=profile_cancel_kb(),
        )
        return
    client = await get_client_by_telegram_id(message.from_user.id)
    if client:
        await update_client_field(client["id"], "phone", raw)
    await state.clear()
    await _show_profile(message, state)


# ── edit birth date ──────────────────────────────────────────


@router.callback_query(F.data == "prf:edit_birth")
async def cb_edit_birth(callback: CallbackQuery, state: FSMContext):
    await state.set_state(ProfileStates.editing_birth_date)
    await callback.message.edit_text(
        "Введите дату рождения в формате ДД.ММ.ГГГГ\n"
        "(или отправьте «—» чтобы очистить):",
        reply_markup=profile_cancel_kb(),
    )
    await callback.answer()


@router.message(ProfileStates.editing_birth_date)
async def fsm_birth(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if raw in ("—", "-", ""):
        client = await get_client_by_telegram_id(message.from_user.id)
        if client:
            await update_client_field(client["id"], "birth_date", None)
        await state.clear()
        await _show_profile(message, state)
        return

    m = _BIRTH_RE.match(raw)
    if not m:
        await message.answer(
            "Неверный формат. Используйте ДД.ММ.ГГГГ (например, 15.03.1990):",
            reply_markup=profile_cancel_kb(),
        )
        return

    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        d = date(year, month, day)
    except ValueError:
        await message.answer(
            "Некорректная дата. Проверьте день, месяц и год:",
            reply_markup=profile_cancel_kb(),
        )
        return

    if d > date.today():
        await message.answer(
            "Дата рождения не может быть в будущем:",
            reply_markup=profile_cancel_kb(),
        )
        return

    iso = d.isoformat()
    client = await get_client_by_telegram_id(message.from_user.id)
    if client:
        await update_client_field(client["id"], "birth_date", iso)
    await state.clear()
    await _show_profile(message, state)


# ── edit comment ─────────────────────────────────────────────


@router.callback_query(F.data == "prf:edit_comment")
async def cb_edit_comment(callback: CallbackQuery, state: FSMContext):
    await state.set_state(ProfileStates.editing_comment)
    await callback.message.edit_text(
        "Введите комментарий / пожелания (до 500 символов).\n"
        "Отправьте «—» чтобы очистить:",
        reply_markup=profile_cancel_kb(),
    )
    await callback.answer()


@router.message(ProfileStates.editing_comment)
async def fsm_comment(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if raw in ("—", "-"):
        raw = ""
    if len(raw) > 500:
        await message.answer(
            f"Слишком длинный текст ({len(raw)} символов, макс. 500). Сократите:",
            reply_markup=profile_cancel_kb(),
        )
        return
    value = raw or None
    client = await get_client_by_telegram_id(message.from_user.id)
    if client:
        await update_client_field(client["id"], "notes", value)
    await state.clear()
    await _show_profile(message, state)
