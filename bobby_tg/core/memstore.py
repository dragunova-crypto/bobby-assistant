"""
core/memstore.py — общая память трёх ассистентов (Гари, Боби, Серёга).

Краткосрочная память: последние MAX_HISTORY сообщений диалога.
Долгосрочная память: факты о пользователе (имя, компания, цели).
Хранение: JSON-файл, путь задаётся переменной окружения MEMORY_FILE
(по умолчанию data/memory.json рядом с проектом).

Модуль независим: не знает ни о GigaChat, ни о FastAPI — только данные.
"""

import json
import os
import threading
import time
from pathlib import Path

_LOCK = threading.Lock()
_MEMORY_FILE = Path(
    os.getenv("MEMORY_FILE",
              Path(__file__).resolve().parent.parent / "data" / "memory.json"))

MAX_HISTORY = 12   # сколько последних сообщений помним (краткосрочная)
MAX_FACTS = 30     # сколько фактов храним на пользователя (долгосрочная)


def _load() -> dict:
    if _MEMORY_FILE.is_file():
        try:
            return json.loads(_MEMORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass  # битый файл — начинаем с чистой памяти
    return {"users": {}}


def _save(data: dict) -> None:
    _MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(_MEMORY_FILE) + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    tmp.replace(_MEMORY_FILE)


def _user(data: dict, user_id: str) -> dict:
    return data["users"].setdefault(user_id, {"history": [], "facts": []})


# ------------------------- Краткосрочная память -------------------------

def history_messages(user_id: str, limit: int = MAX_HISTORY) -> list:
    """Последние сообщения диалога — для подстановки в промпт."""
    with _LOCK:
        h = _user(_load(), user_id)["history"]
        return [{"role": m["role"], "content": m["content"]} for m in h[-limit:]]


def add_message(user_id: str, role: str, content: str, agent: str = "") -> None:
    """Добавляет сообщение в краткосрочную память."""
    with _LOCK:
        data = _load()
        u = _user(data, user_id)
        u["history"].append({"role": role, "content": content,
                             "agent": agent, "ts": time.time()})
        u["history"] = u["history"][-MAX_HISTORY:]
        _save(data)


# ------------------------- Долгосрочная память -------------------------

def remember(user_id: str, fact: str, source: str = "auto") -> None:
    """Добавляет факт, если такого ещё нет (без дублей)."""
    fact = (fact or "").strip()
    if not fact:
        return
    with _LOCK:
        data = _load()
        u = _user(data, user_id)
        if fact.lower() not in [f["text"].lower() for f in u["facts"]]:
            u["facts"].append({"text": fact, "source": source, "ts": time.time()})
            u["facts"] = u["facts"][-MAX_FACTS:]
            _save(data)


def get_facts(user_id: str) -> list:
    with _LOCK:
        return [f["text"] for f in _user(_load(), user_id)["facts"]]


def facts_block(user_id: str) -> str:
    """Готовый блок для промпта: что мы знаем о пользователе."""
    facts = get_facts(user_id)
    if not facts:
        return ""
    return "Известные факты о пользователе (учитывай их):\n- " + "\n- ".join(facts)


def forget(user_id: str) -> None:
    """«Забыть всё»: чистит и историю, и факты."""
    with _LOCK:
        data = _load()
        data["users"].pop(user_id, None)
        _save(data)


# ------------- Долгосрочная память: выделение фактов моделью -------------

_EXTRACT_PROMPT = (
    "Ты помогаешь вести память чат-ассистента. Прочитай фрагмент диалога "
    "и выпиши УСТОЙЧИВЫЕ факты о пользователе: имя, компанию, должность, "
    "постоянные цели и предпочтения. Разовые вопросы («какая погода?») "
    "фактами не считаются. Верни максимум 3 факта, по одному на строку, "
    "кратко и от третьего лица. Если фактов нет — верни ровно слово NONE."
)


def extract_facts(user_id: str, user_text: str, assistant_text: str,
                  ask_llm) -> None:
    """
    Выделяет факты из пары сообщений через модель и сохраняет их.
    Вызывается в фоне (BackgroundTasks). ask_llm — функция, принимающая
    список сообщений и возвращающая текст ответа модели.
    """
    try:
        answer = ask_llm([
            {"role": "system", "content": _EXTRACT_PROMPT},
            {"role": "user",
             "content": f"Пользователь: {user_text}\nАссистент: {assistant_text}"},
        ])
    except Exception:
        return  # сбой памяти не должен ломать основной ответ
    for line in (answer or "").splitlines():
        line = line.strip().lstrip("-•* ").strip()
        if not line or line.upper() == "NONE":
            continue
        remember(user_id, line, source="auto")
