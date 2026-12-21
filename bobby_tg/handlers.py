"""Обработчики Telegram-бота: роли, меню, подменю, RAG, голосовые и изображения."""

import asyncio
import base64
import io
import logging

from aiogram import Router, F, types
from aiogram.filters import Command
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton

from faq import FAQ
from gigachat_client import get_chat_response, get_vision_response, transcribe_audio
from rag import index_data_dir, rag_stats, search_knowledge
from stt_local import transcribe_ogg
from roles import (
    ASK_HR_BUTTON,
    BACK_TO_MENU_BUTTON,
    DELIVERY_KEYBOARD,
    DELIVERY_QUESTIONS,
    FALLBACK_CONTACTS,
    HR_KEYBOARD,
    HR_QUESTIONS,
    HR_MANAGER_ANSWER,
    HR_PROMPT,
    LOGISTICS_KEYBOARD,
    LOGISTICS_PROMPT,
    MANAGER_ANSWER,
    OPERATOR_HR_BUTTON,
    OPERATOR_LOGISTICS_BUTTON,
    OTHER_ROLE_BUTTON,
    ROLE_HR,
    ROLE_LOGISTICS,
    ROLE_SELECT_KEYBOARD,
    SCHEDULE_KEYBOARD,
    prompt_for,
)

router = Router()
logger = logging.getLogger("bot.handlers")

# --- Состояние чатов ----------------------------------------------------------

ROLES: dict[int, str] = {}
MODES: dict[int, str] = {}
DEFAULT_MODE = "rag"

MODE_TITLES = {
    "rag": "RAG — ответы по базе знаний с указанием источников",
    "text": "текстовый режим — свободный ответ модели без базы знаний",
    "voice": "голосовой режим — голосовые распознаются и обрабатываются как вопросы",
}


def _role(chat_id: int) -> str:
    return ROLES.get(chat_id, "")


def _keyboard_for(chat_id: int) -> ReplyKeyboardMarkup:
    role = _role(chat_id)
    if role == ROLE_HR:
        return HR_KEYBOARD
    if role == ROLE_LOGISTICS:
        return LOGISTICS_KEYBOARD
    return ROLE_SELECT_KEYBOARD


# --- Сценарии ответов --------------------------------------------------------

async def _answer_with_rag(message: types.Message, question: str) -> None:
    """Ответ строго по базе знаний, промпт зависит от роли, с источниками."""
    try:
        hits = await search_knowledge(question)
    except Exception as e:  # noqa: BLE001
        await message.answer(
            f"База знаний сейчас недоступна ({e}). Попробуйте позже.\n\n{FALLBACK_CONTACTS}",
            reply_markup=_keyboard_for(message.chat.id),
        )
        return

    if not hits:
        await message.answer(
            FALLBACK_CONTACTS,
            reply_markup=_keyboard_for(message.chat.id),
        )
        return

    context = "\n\n".join(
        f"[{meta['source']}, фрагмент {meta['chunk']}]\n{doc}" for doc, meta, _dist in hits
    )
    sources = ", ".join(sorted({meta["source"] for _doc, meta, _dist in hits}))
    try:
        response = await get_chat_response(
            question,
            system_prompt=f"{prompt_for(_role(message.chat.id))}\n\nФрагменты базы знаний:\n\n{context}",
        )
    except Exception as e:  # noqa: BLE001
        response = f"Ошибка при обращении к GigaChat: {e}"

    await message.answer(
        f"{response}\n\n📚 Источники: {sources}",
        reply_markup=_keyboard_for(message.chat.id),
    )


async def _answer_text(message: types.Message, question: str) -> None:
    """Свободный ответ модели (в режиме RAG — поиск по базе)."""
    if _current_mode(message.chat.id) == "rag":
        await _answer_with_rag(message, question)
        return
    try:
        response = await get_chat_response(question, system_prompt=prompt_for(_role(message.chat.id)))
    except Exception as e:  # noqa: BLE001
        response = f"Ошибка при обращении к GigaChat: {e}"
    await message.answer(response, reply_markup=_keyboard_for(message.chat.id))


def _current_mode(chat_id: int) -> str:
    return MODES.get(chat_id, DEFAULT_MODE)


def _mode_help(mode: str) -> str:
    return f"{mode} — {MODE_TITLES.get(mode, mode)}"


# --- Выбор роли ----------------------------------------------------------------

@router.message(Command("start"))
async def cmd_start(message: types.Message):
    await message.answer(
        "Привет! Я Бобби — ассистент компании «Транс-Логистик»: логистика и трудоустройство.\n"
        "Выберите роль, чтобы я настроил меню и ответы под ваш запрос:",
        reply_markup=ROLE_SELECT_KEYBOARD,
    )


@router.message(F.text == "🚚 Логистика")
async def choose_logistics(message: types.Message):
    ROLES[message.chat.id] = ROLE_LOGISTICS
    MODES[message.chat.id] = DEFAULT_MODE
    await message.answer(
        "Роль выбрана: 🚚 Логистика.\n"
        "Кнопки меню или задайте вопрос текстом — отвечу по базе знаний с источниками.\n"
        f"Текущий режим: {_mode_help(_current_mode(message.chat.id))}",
        reply_markup=LOGISTICS_KEYBOARD,
    )


@router.message(F.text == "👥 HR")
async def choose_hr(message: types.Message):
    ROLES[message.chat.id] = ROLE_HR
    MODES[message.chat.id] = DEFAULT_MODE
    await message.answer(
        "Роль выбрана: 👥 HR.\n"
        "Кнопки-вопросы или задайте вопрос текстом — отвечу по базе знаний с источниками.\n"
        f"Текущий режим: {_mode_help(_current_mode(message.chat.id))}",
        reply_markup=HR_KEYBOARD,
    )


@router.message(F.text == OTHER_ROLE_BUTTON)
async def choose_other_role(message: types.Message):
    ROLES.pop(message.chat.id, None)
    await message.answer(
        "Вернулся к выбору роли. Чем займёмся?",
        reply_markup=ROLE_SELECT_KEYBOARD,
    )


# --- Команды ----------------------------------------------------------------

@router.message(Command("mode"))
async def cmd_mode(message: types.Message):
    parts = (message.text or "").split()
    if len(parts) == 1:
        await message.answer(
            f"Текущий режим: {_mode_help(_current_mode(message.chat.id))}\n"
            "Доступные режимы:\n"
            "/mode rag — ответы по базе знаний с источниками\n"
            "/mode text — свободный ответ модели без базы знаний\n"
            "/mode voice — голосовые распознаются и обрабатываются",
            reply_markup=_keyboard_for(message.chat.id),
        )
        return

    mode = parts[1].lower()
    if mode not in MODE_TITLES:
        await message.answer(
            "Не знаю такой режим. Доступны: /mode rag, /mode text, /mode voice.",
            reply_markup=_keyboard_for(message.chat.id),
        )
        return

    MODES[message.chat.id] = mode
    await message.answer(
        f"Режим переключён: {_mode_help(mode)}.",
        reply_markup=_keyboard_for(message.chat.id),
    )


@router.message(Command("index"))
async def cmd_index(message: types.Message):
    note = await message.answer("🔄 Индексирую базу знаний из папки data/…")
    try:
        stats = await index_data_dir()
    except Exception as e:  # noqa: BLE001
        await note.edit_text(f"Индексация не удалась: {e}")
        return

    files_desc = "\n".join(
        f"• {name} — {count} фрагментов" for name, count in stats["files"].items()
    ) or "• файлов не найдено"
    await note.edit_text(
        f"✅ Индексация завершена.\n"
        f"Фрагментов в базе: {stats['chunks']}\n{files_desc}\n\n"
        "Теперь задайте вопрос — я отвечу по базе знаний."
    )


@router.message(Command("stats"))
async def cmd_stats(message: types.Message):
    stats = rag_stats()
    files = "\n".join(f"• {name}" for name in stats["files"]) or "• файлов не найдено"
    role = _role(message.chat.id)
    role_line = role if role else "роль не выбрана (нажмите /start)"
    await message.answer(
        "📊 Статус бота\n"
        f"Роль: {role_line}\n"
        f"Режим: {_mode_help(_current_mode(message.chat.id))}\n"
        f"Файлов в data/: {len(stats['files'])}\n"
        f"Проиндексировано фрагментов: {stats['indexed_chunks']}\n"
        "Файлы:\n" + files,
        reply_markup=_keyboard_for(message.chat.id),
    )


@router.message(Command("reset"))
async def cmd_reset(message: types.Message):
    MODES.pop(message.chat.id, None)
    ROLES.pop(message.chat.id, None)
    await message.answer("Сброшено. Выберите роль заново.", reply_markup=ROLE_SELECT_KEYBOARD)


# --- Кнопки логистики -----------------------------------------------------------

@router.message(F.text == "🚚 Доставка")
async def open_delivery_menu(message: types.Message):
    await message.answer(
        "Раздел: 🚚 Доставка. Выберите пункт — отвечу по базе знаний с источниками, "
        "или задайте вопрос текстом.",
        reply_markup=DELIVERY_KEYBOARD,
    )


@router.message(F.text == BACK_TO_MENU_BUTTON)
async def back_to_logistics_menu(message: types.Message):
    if _role(message.chat.id) == ROLE_HR:
        await message.answer("Меню HR:", reply_markup=HR_KEYBOARD)
        return
    await message.answer("Меню логистики:", reply_markup=LOGISTICS_KEYBOARD)


@router.message(F.text.in_(DELIVERY_QUESTIONS))
async def delivery_quick_question(message: types.Message):
    await _answer_with_rag(message, (message.text or "").split(" ", 1)[-1])


@router.message(F.text == FAQ["work_schedule"]["button"])
async def answer_work_schedule(message: types.Message):
    await message.answer(FAQ["work_schedule"]["answer"], reply_markup=SCHEDULE_KEYBOARD)


@router.message(F.text == ASK_HR_BUTTON)
async def switch_to_hr(message: types.Message):
    ROLES[message.chat.id] = ROLE_HR
    MODES[message.chat.id] = DEFAULT_MODE
    await message.answer(
        "Передаю вас HR-ассистенту 👥 Задавайте вопросы по кадрам — отвечу по базе знаний с источниками.",
        reply_markup=HR_KEYBOARD,
    )


@router.message(F.text == FAQ["delivery"]["button"])
async def answer_delivery(message: types.Message):
    # Кнопка «Доставка» теперь открывает подменю; сюда попадаем, только если
    # клавиатура сайта прислала другой текст — на всякий случай открываем подменю.
    await open_delivery_menu(message)


@router.message(F.text == FAQ["payment"]["button"])
async def answer_payment(message: types.Message):
    await message.answer(FAQ["payment"]["answer"], reply_markup=_keyboard_for(message.chat.id))


@router.message(F.text == OPERATOR_LOGISTICS_BUTTON)
async def call_logistics_manager(message: types.Message):
    await message.answer(MANAGER_ANSWER, reply_markup=_keyboard_for(message.chat.id))


@router.message(F.text == OPERATOR_HR_BUTTON)
async def call_hr_manager(message: types.Message):
    await message.answer(HR_MANAGER_ANSWER, reply_markup=_keyboard_for(message.chat.id))


# --- Кнопки HR (быстрые вопросы — всегда через RAG) ------------------------------

@router.message(F.text.in_(HR_QUESTIONS))
async def hr_quick_question(message: types.Message):
    await _answer_with_rag(message, message.text or "")


# --- Голосовые сообщения ------------------------------------------------------

@router.message(F.voice | F.audio)
async def handle_voice(message: types.Message):
    logger.info("Получено голосовое сообщение от chat_id=%s", message.chat.id)
    note = await message.answer("🎙 Распознаю голосовое…")
    try:
        source = message.voice or message.audio
        buf = io.BytesIO()
        await message.bot.download(source, destination=buf)
        try:
            transcript = await transcribe_audio(buf.getvalue(), filename="voice.ogg")
        except Exception as stt_error:  # noqa: BLE001
            logger.warning(
                "GigaChat STT недоступен (%s) — включаю локальное распознавание", stt_error
            )
            transcript = await asyncio.to_thread(transcribe_ogg, buf.getvalue())
    except Exception as e:  # noqa: BLE001
        await note.edit_text(f"Не удалось распознать аудио: {e}")
        return

    if not transcript:
        await note.edit_text("Речь распознать не удалось. Попробуйте ещё раз 🙏")
        return

    await note.edit_text(f"Отправил голосовое: «{transcript}»")
    await _answer_text(message, transcript)


# --- Изображения ---------------------------------------------------------------

@router.message(F.photo)
async def handle_photo(message: types.Message):
    logger.info("Получено фото от chat_id=%s", message.chat.id)
    note = await message.answer("🖼 Анализирую изображение…")
    try:
        buf = io.BytesIO()
        await message.bot.download(message.photo[-1], destination=buf)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        response = await get_vision_response(
            "Опиши кратко, что на изображении. Если это документ, таблица или скриншот — "
            "перечисли ключевые пункты.",
            image_b64=b64,
            mime="image/jpeg",
        )
    except Exception as e:  # noqa: BLE001
        await note.edit_text(f"Не удалось проанализировать изображение: {e}")
        return

    await note.edit_text(response)


# --- Свободный текст -------------------------------------------------------------

@router.message()
async def echo_all(message: types.Message):
    """Текст без роли — просим выбрать роль; с ролью — обычный сценарий."""
    if not message.text:
        return
    if not _role(message.chat.id):
        await message.answer(
            "Сначала выберите роль — так я настрою меню и ответы под ваш запрос:",
            reply_markup=ROLE_SELECT_KEYBOARD,
        )
        return
    await _answer_text(message, message.text)
