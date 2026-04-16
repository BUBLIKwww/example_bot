from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, Message

from config import ABOUT, START_PHOTO_PATH
from keyboards import back_home_keyboard, main_menu_keyboard
from texts.ru import ABOUT_TEXT, START, START_CAPTION

router = Router()


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    if START_PHOTO_PATH.exists():
        try:
            await message.answer_photo(
                photo=FSInputFile(START_PHOTO_PATH),
                caption=START_CAPTION.format(company=ABOUT["company"]),
                reply_markup=main_menu_keyboard(),
            )
            return
        except TelegramBadRequest:
            pass
    await message.answer(START, reply_markup=main_menu_keyboard())


@router.callback_query(F.data == "menu:home")
async def cb_home(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    photo_msg = data.get("_photo_msg_id")
    photo_chat = data.get("_photo_chat_id")
    if photo_msg and photo_chat:
        try:
            await callback.bot.delete_message(photo_chat, photo_msg)
        except TelegramBadRequest:
            pass
    await state.clear()
    try:
        await callback.message.edit_text(START, reply_markup=main_menu_keyboard())
    except TelegramBadRequest:
        try:
            await callback.message.edit_caption(
                caption=START_CAPTION.format(company=ABOUT["company"]),
                reply_markup=main_menu_keyboard(),
            )
        except TelegramBadRequest:
            # Если сообщение не редактируется (например, "message is not modified"),
            # просто подтверждаем callback — интерфейс остается стабильным.
            pass
    await callback.answer()


@router.callback_query(F.data == "menu:about")
async def cb_about(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    text = ABOUT_TEXT.format(**ABOUT)
    try:
        await callback.message.edit_text(
            text, reply_markup=back_home_keyboard(), parse_mode="HTML",
        )
    except TelegramBadRequest:
        try:
            await callback.message.delete()
        except TelegramBadRequest:
            pass
        await callback.message.answer(
            text, reply_markup=back_home_keyboard(), parse_mode="HTML",
        )
    await callback.answer()
