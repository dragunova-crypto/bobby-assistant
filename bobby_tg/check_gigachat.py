"""Диагностика ключа GigaChat: формат, чистка, OAuth и Bearer.

Ключ берётся из GIGACHAT_API_KEY (или запасной GIGACHAT_CREDENTIALS).
Скрипт пробует несколько способов и говорит, какой работает.
Ключ нигде не печатается — только результат проверки.

Запуск из папки проекта:  python check_gigachat.py
"""

import base64
import json
import os
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid

from dotenv import load_dotenv

load_dotenv()

CREDENTIALS = os.getenv("GIGACHAT_API_KEY") or os.getenv("GIGACHAT_CREDENTIALS", "")

if not CREDENTIALS:
    print("Ключ не найден: в .env нет GIGACHAT_API_KEY (или запасной GIGACHAT_CREDENTIALS)")
    raise SystemExit(1)

print(f"Ключ найден, длина: {len(CREDENTIALS)} символов (сам ключ не показываю)")

# --- Диагностика значения ---------------------------------------------------

whitespace_count = len(re.findall(r"\s", CREDENTIALS))
quote_count = sum(CREDENTIALS.count(c) for c in "'\"")
print(f"Пробельных символов/переносов внутри значения: {whitespace_count}")
print(f"Кавычек внутри значения: {quote_count}")

clean = re.sub(r"\s+", "", CREDENTIALS).strip("'\"")

def base64_valid(s: str) -> bool:
    try:
        base64.b64decode(s, validate=True)
        return True
    except Exception:  # noqa: BLE001
        return False

print(f"Base64-валидность (очищенное значение): {base64_valid(clean)}")

# --- Инструменты запросов ----------------------------------------------------

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
MODELS_URL = "https://gigachat.devices.sberbank.ru/api/v1/models"
CHAT_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"
EMBEDDINGS_URL = "https://gigachat.devices.sberbank.ru/api/v1/embeddings"


def try_oauth(auth_header: str, scope: str) -> str:
    data = urllib.parse.urlencode({"scope": scope}).encode()
    request = urllib.request.Request(
        OAUTH_URL,
        data=data,
        headers={
            "Authorization": f"Basic {auth_header}",
            "RqUID": str(uuid.uuid4()),
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(request, context=ctx, timeout=20) as resp:
            return "OK"
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")[:120]
        return f"ошибка {e.code}: {body}"
    except Exception as e:  # noqa: BLE001
        return f"сетевая ошибка: {e}"


def try_bearer(token: str) -> str:
    request = urllib.request.Request(
        MODELS_URL,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, context=ctx, timeout=20) as resp:
            json.loads(resp.read().decode("utf-8"))
            return "OK"
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")[:120]
        return f"ошибка {e.code}: {body}"
    except Exception as e:  # noqa: BLE001
        return f"сетевая ошибка: {e}"


def try_embeddings(token: str) -> str:
    """Проверить доступность эмбеддингов — того, что использует /index."""
    payload = json.dumps({"model": "Embeddings", "input": ["проверка"]}).encode("utf-8")
    request = urllib.request.Request(
        EMBEDDINGS_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, context=ctx, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            dim = len(data.get("data", [{}])[0].get("embedding", []))
            return f"OK, размерность вектора: {dim}"
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")[:120]
        return f"ошибка {e.code}: {body}"
    except Exception as e:  # noqa: BLE001
        return f"сетевая ошибка: {e}"


def try_chat(token: str) -> str:
    """Проверить доступность chat/completions — то, что нужно для текстовых ответов."""
    payload = json.dumps(
        {"model": "GigaChat", "messages": [{"role": "user", "content": "ответь словом: ок"}]}
    ).encode("utf-8")
    request = urllib.request.Request(
        CHAT_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, context=ctx, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
            return f"OK, ответ модели: {content[:40]!r}"
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")[:120]
        return f"ошибка {e.code}: {body}"
    except Exception as e:  # noqa: BLE001
        return f"сетевая ошибка: {e}"


results: dict[str, str] = {}

for label, value in (("очищенный ключ", clean), ("ключ как в .env", CREDENTIALS)):
    for scope in ("GIGACHAT_API_PERS", "GIGACHAT_API_B2B"):
        results[f"OAuth Basic ({label}), {scope}"] = try_oauth(value, scope)

for label, value in (("очищенный ключ", clean), ("ключ как в .env", CREDENTIALS)):
    results[f"Bearer API-ключ напрямую ({label})"] = try_bearer(value)

# Отдельно проверяем эмбеддинги: берём OAuth-токен по рабочему способу
token_ok = None
for scope in ("GIGACHAT_API_PERS", "GIGACHAT_API_B2B"):
    data = urllib.parse.urlencode({"scope": scope}).encode()
    request = urllib.request.Request(
        OAUTH_URL,
        data=data,
        headers={
            "Authorization": f"Basic {clean}",
            "RqUID": str(uuid.uuid4()),
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(request, context=ctx, timeout=20) as resp:
            token_ok = json.loads(resp.read().decode("utf-8")).get("access_token")
            results[f"OAuth-токен получен ({scope})"] = "OK"
            break
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")[:120]
        results[f"OAuth-токен получен ({scope})"] = f"ошибка {e.code}: {body}"
    except Exception as e:  # noqa: BLE001
        results[f"OAuth-токен получен ({scope})"] = f"сетевая ошибка: {e}"

if token_ok:
    results["Эмбеддинги (то, что нужно для /index)"] = try_embeddings(token_ok)
    results["Чат-ответы (то, что нужно для текста и голоса)"] = try_chat(token_ok)
else:
    results["Эмбеддинги (то, что нужно для /index)"] = "не проверено: токен не получен"
    results["Чат-ответы (то, что нужно для текста и голоса)"] = "не проверено: токен не получен"

print()
for label, result in results.items():
    print(f"{label}: {result}")

print()
if any(r == "OK" for r in results.values()):
    good = [k for k, r in results.items() if r == "OK"]
    print("РАБОТАЮЩИЙ СПОСОБ НАЙДЕН:", good[0])
    if good[0].startswith("OAuth"):
        print("→ код оставляем как есть (OAuth + Basic), ключ валиден.")
    else:
        print("→ ваш ключ — статический API-ключ: bot будет работать по схеме Bearer.")
        print("  Напишите об этом Алисе — она переключит gigachat_client.py на Bearer.")

emb = results.get("Эмбеддинги (то, что нужно для /index)", "")
chat = results.get("Чат-ответы (то, что нужно для текста и голоса)", "")
if "402" in emb:
    print("\nЭмбеддинги дают 402 (Payment Required) — в кабинете Studio не активирована")
    print("бесплатная подписка на сервис. В Studio откройте проект → раздел «Подписки»")
    print("и убедитесь, что подписка GigaChat API (Freemium) активна (кнопка «Подключить»).")
if "402" in chat:
    print("\nЧат-ответы тоже дают 402 — активируйте подписку Freemium в проекте Studio.")
if "402" not in emb and "402" not in chat and "OK" in emb and "OK" in chat:
    print("\nВсё работает: можно запускать бота и выполнять /index.")
