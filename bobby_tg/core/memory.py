"""core/memory.py — память Боби: история диалога + факты о пользователе.

Одна память на оба канала (сайт и Telegram) и обе роли (логистика / HR):
факт «работаю в ООО Поставка, меня зовут Аня» переживает переход из ТГ на сайт.

Хранение: agents/bobby/data/user_memory.json (история, факты, состояние диалога)
Заявки соискателей: agents/bobby/data/applicants.json
"""
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

_BASE = Path(__file__).resolve().parents[1]   # корень проекта (рядом с core/)
MEM_FILE = _BASE / "agents" / "bobby" / "data" / "user_memory.json"
APPLICANTS_FILE = _BASE / "agents" / "bobby" / "data" / "applicants.json"

_MAX_HIST = 12    # пар вопрос-ответ в краткосрочной памяти
_MAX_FACTS = 20   # долговременных фактов на пользователя

_lock = threading.Lock()


def _read() -> dict:
    if MEM_FILE.exists():
        try:
            return json.loads(MEM_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _write(data: dict) -> None:
    MEM_FILE.parent.mkdir(parents=True, exist_ok=True)
    MEM_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def load(user_id: str) -> dict:
    """Возвращает память пользователя: история, факты, состояние, роль."""
    with _lock:
        data = _read()
    rec = data.get(str(user_id)) or {}
    rec.setdefault("history", [])   # [{q, a, role, ts}]
    rec.setdefault("facts", [])     # [str]
    rec.setdefault("state", None)   # текущее состояние диалога
    rec.setdefault("role", None)    # logistics | hr
    rec.setdefault("apply", None)   # черновик анкеты соискателя
    return rec


def save(user_id: str, rec: dict) -> None:
    rec["history"] = rec["history"][-_MAX_HIST:]
    rec["facts"] = rec["facts"][-_MAX_FACTS:]
    with _lock:
        data = _read()
        data[str(user_id)] = rec
        _write(data)


def add_history(user_id: str, question: str, answer: str, role: str | None) -> None:
    rec = load(user_id)
    rec["history"].append(
        {"q": question, "a": answer, "role": role, "ts": _now()}
    )
    save(user_id, rec)


def add_fact(user_id: str, fact: str) -> bool:
    """Добавляет факт, если такого ещё нет. Возвращает True, если добавлен."""
    fact = (fact or "").strip()
    if not fact or len(fact) > 200:
        return False
    rec = load(user_id)
    low = fact.lower()
    if any(f.lower() == low for f in rec["facts"]):
        return False
    rec["facts"].append(fact)
    save(user_id, rec)
    return True


def reset_context(user_id: str) -> None:
    """Сброс истории диалога. Долговременные факты остаются —
    это ключевой скриншот домашки: /reset → «как меня зовут?» → отвечает."""
    rec = load(user_id)
    rec["history"] = []
    rec["state"] = None
    save(user_id, rec)


def facts_text(user_id: str) -> str:
    rec = load(user_id)
    if not rec["facts"]:
        return ""
    return "Известно о пользователе:\n" + "\n".join(f"- {f}" for f in rec["facts"])


def history_text(user_id: str, limit: int = 6) -> str:
    rec = load(user_id)
    rows = rec["history"][-limit:]
    if not rows:
        return ""
    return "\n".join(f"Пользователь: {r['q']}\nБоби: {r['a']}" for r in rows)


def save_applicant(record: dict) -> None:
    """Сохраняет заявку соискателя."""
    record["ts"] = _now()
    with _lock:
        data = []
        if APPLICANTS_FILE.exists():
            try:
                data = json.loads(APPLICANTS_FILE.read_text(encoding="utf-8"))
            except Exception:
                data = []
        data.append(record)
        APPLICANTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        APPLICANTS_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def list_applicants() -> list:
    if APPLICANTS_FILE.exists():
        try:
            return json.loads(APPLICANTS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []
