"""Роли Боби: выбор «Логистика / HR», меню, подменю и системные промпты."""

from aiogram.types import ReplyKeyboardMarkup, KeyboardButton

# --- Общие константы --------------------------------------------------------

ROLE_LOGISTICS = "logistics"
ROLE_HR = "hr"

FALLBACK_CONTACTS = (
    "Точного ответа в базе знаний пока нет. По всем вопросам вы можете обратиться к нам:\n"
    "• HR / центральный офис (Санкт-Петербург): +7 (812) 337-05-55, "
    "+7 (931) 999-13-55 (Telegram, WhatsApp, IMO), mail@translogistic-spb.ru\n"
    "• Общий телефон: 8-800-100-48-19"
)

OTHER_ROLE_BUTTON = "🔄 Другая роль"
BACK_TO_MENU_BUTTON = "⬅ Назад в меню"
ASK_HR_BUTTON = "👥 Задать вопрос HR"
OPERATOR_LOGISTICS_BUTTON = "👤 Позвать менеджера логистики"
OPERATOR_HR_BUTTON = "👤 Позвать менеджера HR"

MANAGER_ANSWER = (
    "👤 Менеджер логистики — ваш персональный контакт по заказам и доставке: "
    "статусы, сроки, тарифы, документы и нестандартные запросы.\n\n"
    "Связаться с ним:\n"
    "• Телефон: +7 (812) 337-05-55, +7 (931) 999-13-55 (Telegram, WhatsApp, IMO)\n"
    "• Почта: mail@translogistic-spb.ru\n"
    "• Бесплатно по России: 8-800-100-48-19\n\n"
    "А я всегда на связи здесь — просто напишите свой вопрос."
)

HR_MANAGER_ANSWER = (
    "👤 Менеджер по персоналу (HR) поможет с трудоустройством и кадровыми вопросами: "
    "вакансии, оформление, отпуска, больничные, график смен, спецодежда, охрана труда.\n\n"
    "Связаться с ним:\n"
    "• HR / центральный офис (Санкт-Петербург): +7 (812) 337-05-55, "
    "+7 (931) 999-13-55 (Telegram, WhatsApp, IMO)\n"
    "• Почта: mail@translogistic-spb.ru\n"
    "• Бесплатно по России: 8-800-100-48-19\n\n"
    "А я всегда на связи здесь — просто напишите свой вопрос."
)

# --- Системные промпты --------------------------------------------------------

BASE_PROMPT = (
    "Ты — Бобби, ассистент компании ООО «Транс-Логистик» (логистическая компания "
    "в Санкт-Петербурге).\n"
    "Отвечай на русском языке, коротко и по делу, дружелюбным тоном, на «вы».\n"
    "Отвечай ИСКЛЮЧИТЕЛЬНО на основе фрагментов из базы знаний ниже. "
    "Не используй общие знания и не выдумывай факты.\n"
    "В самом конце ответа добавь строку вида «Источники: <имена файлов>».\n"
    "Если ответа в фрагментах нет — верни ровно такой текст:\n"
    f"«{FALLBACK_CONTACTS}»"
)

LOGISTICS_PROMPT = (
    f"{BASE_PROMPT}\n"
    "Ваша роль — ассистент логистики: статусы заказов, правила перевозки, "
    "нормативы грузов, оформление заявок, доставка, тарифы и оплата."
)

HR_PROMPT = (
    f"{BASE_PROMPT}\n"
    "Ваша роль — HR-ассистент: отпуска, больничные, график смен, спецодежда, "
    "вакансии, трудоустройство, охрана труда и кадровые вопросы."
)


def prompt_for(role: str) -> str:
    """Системный промпт для выбранной роли (по умолчанию — логистика)."""
    return HR_PROMPT if role == ROLE_HR else LOGISTICS_PROMPT


# --- Меню -------------------------------------------------------------------

# Выбор роли
ROLE_SELECT_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="🚚 Логистика"), KeyboardButton(text="👥 HR")]],
    resize_keyboard=True,
    input_field_placeholder="Выберите роль…",
)

# Кнопки меню логистики — как в Telegram-боте (не меняем) + «Другая роль»
LOGISTICS_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[
        [
            KeyboardButton(text="🕐 График работы"),
            KeyboardButton(text="🚚 Доставка"),
        ],
        [
            KeyboardButton(text="💳 Оплата"),
            KeyboardButton(text=OPERATOR_LOGISTICS_BUTTON),
        ],
        [KeyboardButton(text=OTHER_ROLE_BUTTON)],
    ],
    resize_keyboard=True,
    is_persistent=True,
    input_field_placeholder="Выберите пункт или напишите вопрос…",
)

# Подменю «Доставка» — как на сайте + возврат
DELIVERY_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[
        [
            KeyboardButton(text="📦 Статусы заказов"),
            KeyboardButton(text="📋 Правила перевозки"),
        ],
        [
            KeyboardButton(text="⚖ Нормативы грузов"),
            KeyboardButton(text="📝 Как оформить заявку"),
        ],
        [KeyboardButton(text=BACK_TO_MENU_BUTTON)],
    ],
    resize_keyboard=True,
    is_persistent=True,
    input_field_placeholder="Выберите пункт или напишите вопрос…",
)

DELIVERY_QUESTIONS = {
    "📦 Статусы заказов",
    "📋 Правила перевозки",
    "⚖ Нормативы грузов",
    "📝 Как оформить заявку",
}

# Клавиатура после «График работы»: график + переход к HR
SCHEDULE_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text=ASK_HR_BUTTON)],
        [KeyboardButton(text=BACK_TO_MENU_BUTTON)],
    ],
    resize_keyboard=True,
    is_persistent=True,
    input_field_placeholder="Выберите пункт или напишите вопрос…",
)

# Кнопки HR — как быстрые вопросы на сайте + «Другая роль»
HR_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[
        [
            KeyboardButton(text="Сколько дней отпуска?"),
            KeyboardButton(text="Как оформить больничный?"),
        ],
        [
            KeyboardButton(text="График смен"),
            KeyboardButton(text="Где получить спецодежду?"),
        ],
        [
            KeyboardButton(text="Вакансии"),
            KeyboardButton(text="Хочу у вас работать"),
        ],
        [
            KeyboardButton(text=OPERATOR_HR_BUTTON),
            KeyboardButton(text=OTHER_ROLE_BUTTON),
        ],
    ],
    resize_keyboard=True,
    is_persistent=True,
    input_field_placeholder="Выберите вопрос или напишите свой…",
)

HR_QUESTIONS = {
    "Сколько дней отпуска?",
    "Как оформить больничный?",
    "График смен",
    "Где получить спецодежду?",
    "Вакансии",
    "Хочу у вас работать",
}
