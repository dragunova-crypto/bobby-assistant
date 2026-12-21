"""agents/bobby/router.py — логика Боби: две роли, меню, HR-анкета.

Цепочка заявки соискателя: ФИО → телефон → город → позиция → сохранение.
Кнопки-темы отвечают дословно из файлов базы знаний (kb/<роль>/*.txt).
"""
import re
from pathlib import Path

from core import memory, rag_index, llm_client

KB = Path("agents/bobby/kb")
PROMPTS = Path("agents/bobby/prompts")

CONTACT_FOOTER = (
    "⚠️ Точного ответа в базе знаний пока нет.\n"
    "📞 По всем вопросам вы можете обратиться к нам:\n"
    "• HR / центральный офис (Санкт-Петербург): +7 (812) 337-05-55, "
    "+7 (931) 999-13-55 (Telegram, WhatsApp, IMO), mail@translogistic-spb.ru\n"
    "• Общий телефон: 8-800-100-48-19"
)

DEMO_STATUS = (
    "📦 Демо-статусы заказов (интеграция с WMS появится позже):\n"
    "• Заказ №4821 — собран, отгрузка сегодня 18:00\n"
    "• Заказ №4822 — в пути, ETA завтра 09:30\n"
    "• Заказ №4823 — доставлен\n"
    "Настоящий статус — по номеру заказа у диспетчера: 8-800-100-48-19."
)

DEMO_ORDERS = {
    "4821": "собран, отгрузка сегодня 18:00",
    "4822": "в пути, ETA завтра 09:30",
    "4823": "доставлен",
}

LOG_MENU = ["Статусы заказов", "Правила перевозки", "Нормативы грузов", "Как оформить заявку"]
HR_MENU = [
    "Сколько дней отпуска?",
    "Как оформить больничный?",
    "График смен",
    "Где получить спецодежду?",
    "Вакансии",
    "Хочу у вас работать",
]

INTROS = {
    "logistics": (
        "👋 Я Боби — ассистент компании по логистике и трудоустройству.\n"
        "Могу рассказать:\n"
        "• о компании, услугах и режиме работы;\n"
        "• о статусах заказов;\n"
        "• о правилах перевозки грузов;\n"
        "• о нормативах грузов;\n"
        "• как оформить заявку.\n"
        "Выберите вопрос кнопкой или напишите свой."
    ),
    "hr": (
        "👋 Я Боби — HR-ассистент компании.\n"
        "Могу рассказать:\n"
        "• сколько дней отпуска положено;\n"
        "• как оформить больничный;\n"
        "• какой график смен;\n"
        "• где получить спецодежду;\n"
        "• какие вакансии открыты.\n"
        "А ещё помогу подать заявку на работу. Выберите вопрос кнопкой или напишите свой."
    ),
}


def _menu_buttons(role: str) -> list:
    return (LOG_MENU if role == "logistics" else HR_MENU) + ["🔄 Другая роль"]


def _out(text: str, buttons: list, role: str, sources: list, state=None) -> dict:
    return {
        "text": text,
        "reply": text,
        "buttons": buttons,
        "sources": sources,
        "state": state,
        "role": role,
    }


def _kb_text(role: str, fname: str):
    p = KB / role / fname
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    return None


def _load_prompt(role: str) -> str:
    p = PROMPTS / f"{role}.txt"
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    return "Ты — Боби, вежливый ассистент компании. Отвечай коротко, по делу, только по базе знаний."


def _ensure_index():
    """Ленивая индексация: если обе коллекции пусты — индексируем."""
    st = rag_index.stats()
    if st.get("hr", 0) == 0 and st.get("logistics", 0) == 0:
        rag_index.index_kb()


# ---------------- ответы логистики ----------------

def _logistics_answer(text: str):
    low = text.lower()
    # явный номер заказа
    m = re.search(r"(?:№|#)\s*([0-9]{3,6})", text)
    if not m and "заказ" in low:
        m = re.search(r"\b([0-9]{3,6})\b", text)
    if m:
        num = m.group(1)
        if num in DEMO_ORDERS:
            return f"Заказ №{num} — {DEMO_ORDERS[num]}.", []
        return (
            "По этому заказу сведений в базе сейчас нет. "
            "Вот актуальная информация по заказам:\n\n" + DEMO_STATUS
        ), []
    if "статус" in low:
        return DEMO_STATUS, []
    if "правил" in low and "перевоз" in low:
        t = _kb_text("logistics", "rules.txt")
        if t:
            return "🚚 Правила перевозки:\n\n" + t, ["rules.txt"]
        return CONTACT_FOOTER, []
    if "норматив" in low:
        t = _kb_text("logistics", "norms.txt")
        if t:
            return "⚖️ Нормативы грузов:\n\n" + t, ["norms.txt"]
        return CONTACT_FOOTER, []
    if "заявк" in low:
        t = _kb_text("logistics", "application.txt")
        if t:
            return "📝 Оформление заявки:\n\n" + t, ["application.txt"]
        return CONTACT_FOOTER, []
    return None  # ушло в RAG


# ---------------- ответы HR ----------------

def _hr_answer(text: str):
    frags = rag_index.search("hr", text, k=3)
    if not frags:
        return None
    # HR-вопросы тоже идут через LLM: модель переформулирует фрагменты по промпту роли
    return _rag_answer("hr", text, frags)


# ---------------- RAG-ответ ----------------

def _rag_answer(role: str, text: str, frags=None):
    if frags is None:
        frags = rag_index.search(role, text, k=4)
    if not frags:
        return None
    frag_block = "\n\n".join(f"[{f['source']}]\n{f['text']}" for f in frags)
    system = (
        f"{_load_prompt(role)}\n\n"
        f"=== Фрагменты базы ===\n{frag_block}\n=== Конец фрагментов ==="
    )
    try:
        answer = llm_client.ask(system, text)
    except Exception as e:
        # модель не ответила — не оставляем пользователя без информации
        answer = (
            "⚠️ Модель сейчас недоступна, отвечаю выдержками из базы.\n\n"
            + "\n\n".join(f["text"] for f in frags)
            + f"\n\n(техническая причина: {e})"
        )
    return answer, sorted({f["source"] for f in frags})


# ---------------- шаги HR-анкеты ----------------

def _apply_step(user_id: str, rec: dict, text: str) -> dict:
    state = rec["state"]
    apply = rec.get("apply") or {}

    if state == "apply_fio":
        apply["fio"] = text
        rec["apply"], rec["state"] = apply, "apply_phone"
        memory.save(user_id, rec)
        return _out(
            f"Приятно познакомиться, {text}! Укажите телефон для связи (одной строкой).",
            _menu_buttons("hr"), "hr", [], "apply_phone",
        )

    if state == "apply_phone":
        apply["phone"] = text
        rec["apply"], rec["state"] = apply, "apply_city"
        memory.save(user_id, rec)
        return _out("Телефон записал. Укажите ваш город.", _menu_buttons("hr"), "hr", [], "apply_city")

    if state == "apply_city":
        apply["city"] = text
        rec["apply"], rec["state"] = apply, "apply_position"
        memory.save(user_id, rec)
        return _out(
            "Город записал. Укажите позицию, о которой вы бы хотели пообщаться "
            "(например: водитель, диспетчер, логист, кладовщик).",
            _menu_buttons("hr"), "hr", [], "apply_position",
        )

    if state == "apply_position":
        apply["position"] = text
        memory.save_applicant(apply)
        fio, city, phone = apply.get("fio", ""), apply.get("city", ""), apply.get("phone", "")
        rec["apply"], rec["state"] = None, None
        memory.save(user_id, rec)
        return _out(
            f"✅ Заявка принята!\n\n{fio}, {city}, позиция: {text}.\n"
            f"С вами свяжется HR по телефону {phone}. Чем ещё помочь?",
            _menu_buttons("hr"), "hr", [], None,
        )

    rec["state"] = None
    memory.save(user_id, rec)
    return _out("Продолжим. Чем помочь?", _menu_buttons("hr"), "hr", [], None)


# ---------------- главная точка входа ----------------

def handle(user_id: str, text: str, channel: str = "web") -> dict:
    text = (text or "").strip()
    rec = memory.load(user_id)
    role = rec.get("role") or "logistics"
    state = rec.get("state")

    if not text:
        return _out(INTROS[role], _menu_buttons(role), role, [], None)

    # приветствие с сайта: страница отправляет "start" при открытии
    if text.lower() in ("start", "старт", "начать"):
        return _out(INTROS[role], _menu_buttons(role), role, [], None)

    # смена роли
    if "Другая роль" in text:
        new_role = "hr" if role == "logistics" else "logistics"
        rec["role"], rec["state"] = new_role, None
        memory.save(user_id, rec)
        _ensure_index()
        return _out(INTROS[new_role], _menu_buttons(new_role), new_role, [], None)

    # активная заявка — приоритет над всем
    if state and state.startswith("apply_"):
        if re.search(r"отмен|стоп|хватит", text.lower()):
            rec["apply"], rec["state"] = None, None
            memory.save(user_id, rec)
            return _out("Хорошо, заявку отменил. Чем ещё помочь?", _menu_buttons("hr"), "hr", [], None)
        return _apply_step(user_id, rec, text)

    # старт заявки (кнопка HR)
    if role == "hr" and "работать" in text.lower():
        rec["state"], rec["apply"] = "apply_fio", {}
        memory.save(user_id, rec)
        return _out(
            "Отлично! Напишите одной строкой ваше ФИО — я запомню (или напишите «отмена»).",
            _menu_buttons("hr"), "hr", [], "apply_fio",
        )

    _ensure_index()

    if role == "logistics":
        res = _logistics_answer(text)
        if res is None:
            res = _rag_answer(role, text)
        if res is None:
            answer, sources = CONTACT_FOOTER, []
        else:
            answer, sources = res
    else:
        res = _hr_answer(text) or _rag_answer(role, text)
        if res is None:
            answer, sources = CONTACT_FOOTER, []
        else:
            answer, sources = res

    try:
        fact = llm_client.extract_fact(text)
        if fact:
            memory.add_fact(user_id, fact)
    except Exception:
        pass

    memory.add_history(user_id, text, answer, role)
    return _out(answer, _menu_buttons(role), role, sources, None)
