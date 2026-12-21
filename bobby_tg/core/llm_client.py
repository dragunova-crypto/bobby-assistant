"""core/llm_client.py — единая точка вызова модели для Боби.

Порядок адаптеров:
1. GigaChat — через существующий bobby_tg/gigachat_client.py (он уже отлажен).
2. OpenAI-совместимый API (DeepSeek/Proxy) — по переменным окружения из .env:
   LLM_API_KEY, LLM_BASE_URL, LLM_MODEL (по умолчанию deepseek-chat).

Новые провайдеры добавляются одной функцией в список _adapters().
"""
import os

from dotenv import load_dotenv

load_dotenv()

_last_error = None


# ---------------- GigaChat ----------------
def _load_gigachat_module():
    """gigachat_client.py лежит в корне репозитория (рядом с server.py);
    старое имя пакета bobby_tg тоже поддерживаем."""
    try:
        import bobby_tg.gigachat_client as gc  # noqa: PLC0415
        return gc
    except ImportError:
        pass
    try:
        import gigachat_client as gc  # noqa: PLC0415
        return gc
    except ImportError:
        raise RuntimeError(
            "Не найден gigachat_client.py: положите его в корень проекта"
        )


def _ask_gigachat(system: str, user: str):
    import asyncio  # noqa: PLC0415
    import threading  # noqa: PLC0415

    gc = _load_gigachat_module()

    # основная обёртка бота: асинхронная get_chat_response(prompt, system_prompt).
    # Всегда запускаем в отдельном потоке со своим event loop: под uvicorn/FastAPI
    # цикл уже занят, а asyncio запрещает вложенные циклы.
    fn = getattr(gc, "get_chat_response", None)
    if callable(fn):
        holder = {}

        def _runner():
            loop = asyncio.new_event_loop()
            try:
                holder["value"] = loop.run_until_complete(
                    fn(user, system_prompt=system)
                )
            except BaseException as ex:  # noqa: BLE001
                holder["error"] = ex
            finally:
                loop.close()

        t = threading.Thread(target=_runner, daemon=True)
        t.start()
        t.join(timeout=120)
        if t.is_alive():
            raise RuntimeError("GigaChat не ответил за 120 секунд")
        if "error" in holder:
            raise holder["error"]
        return holder["value"]

    # подстраховка: пробуем распространённые имена функций клиента
    for name in ("ask", "get_answer", "chat", "generate", "answer", "get_response"):
        sfn = getattr(gc, name, None)
        if callable(sfn):
            try:
                return sfn(user, system=system)
            except TypeError:
                return sfn(user)

    raise RuntimeError(
        "В gigachat_client.py не найдена известная функция-обёртка; "
        "подключите её в core/llm_client.py (см. TODO)."
    )


# ---------------- OpenAI-совместимый (DeepSeek/Proxy) ----------------
def _ask_openai_compat(system: str, user: str):
    import requests  # noqa: PLC0415

    api_key = os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
    base_url = (os.getenv("LLM_BASE_URL") or
                os.getenv("DEEPSEEK_BASE_URL") or
                "https://api.deepseek.com").rstrip("/")
    model = os.getenv("LLM_MODEL", "deepseek-chat")
    if not api_key:
        raise RuntimeError("LLM_API_KEY не задан в .env")
    resp = requests.post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.3,
        },
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def _adapters():
    out = []
    # gigachat_client.py лежит в корне репозитория; пробуем оба пути импорта
    for module in ("gigachat_client", "bobby_tg.gigachat_client"):
        try:
            __import__(module)  # noqa: F401,PLC0415
            out.append(_ask_gigachat)
            break
        except ImportError:
            continue
    out.append(_ask_openai_compat)
    return out


def ask(system: str, user: str) -> str:
    """Задать вопрос модели. Бросает RuntimeError, если ни один адаптер не ответил."""
    global _last_error
    errors = []
    for adapter in _adapters():
        try:
            return adapter(system, user)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{type(e).__name__}: {e}")
    raise RuntimeError("Модель недоступна. Попытки: " + " | ".join(errors))


def extract_fact(message: str) -> str | None:
    """Выделяет устойчивый факт о пользователе или возвращает None."""
    try:
        ans = ask(
            "Выдели из сообщения пользователя устойчивые факты о нём самом "
            "(имя, компания, должность, смена) одним коротким предложением. "
            "Если таких фактов нет — ответь ровно: NO",
            message,
        )
    except Exception:
        return None
    ans = (ans or "").strip()
    if not ans or ans.upper().startswith("NO"):
        return None
    return ans[:200]
