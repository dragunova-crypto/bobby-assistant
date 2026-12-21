#!/usr/bin/env python3
"""
gary_cli.py — CLI-помощник с двумя режимами:
  1. Кухня   — по описанию ингредиентов предлагает рецепт и генерирует фото блюда
  2. Документы — по фото документа расшифровывает поля и даёт рекомендации

Ключ GigaChat берётся из .env (переменная GIGACHAT_API_KEY).
Ответы сохраняются в outputs/, логи в logs/app.log.
"""

import argparse
import base64
import logging
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Пути и инициализация
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent          # tools\
GARY_WEB = BASE_DIR.parent                           # gary_web\
OUTPUTS_DIR = BASE_DIR / "outputs"                   # результаты — в tools\outputs
LOGS_DIR = BASE_DIR / "logs"

def _find(name: str) -> Path:
    """Ресурс рядом с файлом или в корне gary_web."""
    for d in (BASE_DIR, GARY_WEB):
        if (d / name).is_file():
            return d / name
    return BASE_DIR / name

ENV_PATH = _find(".env")
CA_BUNDLE_PATH = _find("ca_bundle.pem")
PROMPTS_FILE = _find("prompts/gary_system.md")       # промпт лежит в gary_web\prompts

load_dotenv(ENV_PATH)
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

logger = logging.getLogger("gary_cli")
logger.setLevel(logging.DEBUG)

file_handler = logging.FileHandler(LOGS_DIR / "app.log", encoding="utf-8", mode="a")
file_handler.setLevel(logging.DEBUG)
file_handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
logger.addHandler(file_handler)

console_handler = logging.StreamHandler(sys.stdout)
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(logging.Formatter("%(message)s"))
logger.addHandler(console_handler)

MODE_KITCHEN = "кухня"
MODE_DOCS = "документы"

# ---------------------------------------------------------------------------
# GigaChat-клиент
# ---------------------------------------------------------------------------

def _get_client():
    """Создаёт клиент GigaChat с ключом из .env, моделью и НУЦ Минцифры."""
    api_key = os.getenv("GIGACHAT_API_KEY")
    if not api_key:
        logger.error("GIGACHAT_API_KEY не найдена в %s. Впишите ключ в .env.", ENV_PATH)
        sys.exit(1)
    try:
        from gigachat import GigaChat
        return GigaChat(
            credentials=api_key,
            scope="GIGACHAT_API_PERS",
            model="GigaChat-2-Pro",
            ca_bundle_file=str(CA_BUNDLE_PATH),
        )
    except Exception as exc:
        logger.error("Не удалось инициализировать GigaChat: %s", exc)
        sys.exit(1)


def _timed_chat(chat, payload):
    """Выполняет запрос с замером времени."""
    start = time.perf_counter()
    response = chat.chat(payload)
    elapsed = time.perf_counter() - start
    logger.info("Запрос к GigaChat выполнен за %.2fs", elapsed)
    return response

# ---------------------------------------------------------------------------
# Промпты — загружаются из prompts/gary_system.md

def _load_system_prompt() -> str:
    """Читает системный промпт из файла; если нет — падает с понятной ошибкой."""
    if not PROMPTS_FILE.is_file():
        logger.error("Не найден промпт: prompts/gary_system.md")
        print("Ошибка: не найден файл системного промпта prompts/gary_system.md")
        sys.exit(1)
    return PROMPTS_FILE.read_text(encoding="utf-8")


SYSTEM_PROMPT = _load_system_prompt()

# ---------------------------------------------------------------------------
# Сохранение изображения из ответа SDK (совместимо с разными версиями gigachat)
# ---------------------------------------------------------------------------

def _save_image(img, photo_path: Path) -> None:
    """Сохраняет изображение независимо от формата, который вернул SDK."""
    if isinstance(img, (bytes, bytearray)):
        photo_path.write_bytes(img)
        return
    if hasattr(img, "save"):  # PIL.Image
        img.convert("RGB").save(photo_path, "JPEG")
        return
    data = None
    for attr in ("b64_json", "content", "data", "image"):
        if hasattr(img, attr):
            data = getattr(img, attr)
            break
    if isinstance(data, str):
        data = base64.b64decode(data)
    if data is None:
        raise TypeError(
            f"Неизвестный формат изображения: {type(img).__name__}, "
            f"атрибуты: {[a for a in dir(img) if not a.startswith('_')]}"
        )
    photo_path.write_bytes(data)

# ---------------------------------------------------------------------------
# Режим «Кухня»: ингредиенты -> рецепт -> генерация фото
# ---------------------------------------------------------------------------

def run_kitchen(chat, ingredients: str, skip_photo: bool) -> None:
    logger.info("=" * 60)
    logger.info("РЕЖИМ: Кухня | Ингредиенты: %s", ingredients)

    # Шаг 1. Рецепт по ингредиентам
    try:
        response = _timed_chat(chat, {
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Ингредиенты: {ingredients}"},
            ],
            "max_tokens": 4096,
        })
        recipe = (response.choices[0].message.content or "").strip()
    except Exception as exc:
        logger.error("Ошибка при запросе к GigaChat API: %s", exc)
        print("⚠️ Не удалось получить рецепт от GigaChat API.")
        print(f"Причина: {exc}")
        print("Проверьте GIGACHAT_API_KEY в .env и подключение к интернету.")
        return

    if not recipe:
        logger.warning("GigaChat вернул пустой рецепт")
        recipe = "(Пустой ответ от модели)"

    # Название блюда — из первой строки вида '# Название' или просто первая строка
    m = re.search(r"^#\s+(.+)$", recipe, re.MULTILINE)
    dish_name = m.group(1).strip() if m else recipe.splitlines()[0].strip()
    dish_name = dish_name[:100]
    logger.info("Блюдо: %s", dish_name)

    # Шаг 2. Генерация фото блюда
    photo_path = None
    if not skip_photo:
        try:
            draw_resp = _timed_chat(chat, {
                "messages": [{"role": "user", "content": f"Нарисуй: {dish_name}"}],
                "function_call": "auto",
            })
            content = draw_resp.choices[0].message.content or ""
            match = re.search(r'<img src="([^"]+)"', content)
            if match:
                image_id = match.group(1)
                img = chat.get_image(image_id)
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                photo_path = OUTPUTS_DIR / f"dish_{timestamp}.jpg"
                logger.info("Тип объекта изображения: %s", type(img))
                _save_image(img, photo_path)
                logger.info("Фото блюда сохранено: %s", photo_path)
                print(f"✓ Фото блюда сохранено: {photo_path}")
            else:
                logger.warning("В ответе нет тега img — модель не сгенерировала фото")
                print("⚠️ Фото сгенерировать не удалось — рецепт сохранён без картинки.")
        except Exception as exc:
            logger.warning("Генерация фото не удалась: %s", exc)
            print("⚠️ Фото сгенерировать не удалось — рецепт сохранён без картинки.")

    _save_output(MODE_KITCHEN, source_desc=ingredients, answer=recipe, photo_path=photo_path)

# ---------------------------------------------------------------------------
# Режим «Документы»: фото -> расшифровка полей
# ---------------------------------------------------------------------------

def run_documents(chat, image_path: str) -> None:
    logger.info("=" * 60)
    logger.info("РЕЖИМ: Документы | Файл: %s", image_path)

    # Шаг 1. Загрузка изображения в хранилище GigaChat
    try:
        with open(image_path, "rb") as f:
            file = chat.upload_file(f, purpose="general")
        image_id = file.id_
        logger.info("Файл загружен: %s", image_id)
    except Exception as exc:
        logger.error("Не удалось загрузить изображение: %s", exc)
        print(f"⚠️ Не удалось загрузить изображение: {exc}")
        return

    # Шаг 2. Запрос: изображение передаётся через attachments,
    # для vision нужна модель, принимающая картинки
    try:
        response = _timed_chat(chat, {
            "model": "GigaChat-2-Max",
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": "Расшифруй все видимые поля и данные на этом документе.",
                    "attachments": [image_id],
                },
            ],
            "max_tokens": 4096,
        })
        answer = (response.choices[0].message.content or "").strip()
    except Exception as exc:
        logger.error("Ошибка при запросе к GigaChat API: %s", exc)
        print("⚠️ Не удалось получить ответ от GigaChat API.")
        print(f"Причина: {exc}")
        print("Проверьте GIGACHAT_API_KEY в .env и подключение к интернету.")
        return

    if not answer:
        logger.warning("GigaChat вернул пустой ответ")
        answer = "(Пустой ответ от модели)"

    _save_output(MODE_DOCS, source_desc=image_path, answer=answer, photo_path=None)

# ---------------------------------------------------------------------------
# Сохранение результатов
# ---------------------------------------------------------------------------

def _save_output(mode: str, source_desc: str, answer: str, photo_path) -> None:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_name = re.sub(r"[^\w\- ]", "", source_desc)[:40].strip().replace(" ", "_") or "result"

    prefix = "kitchen" if mode == MODE_KITCHEN else "documents"
    output_path = OUTPUTS_DIR / f"{prefix}_{safe_name}_{timestamp}.md"

    header = (
        f"# Результат: {mode.upper()}\n"
        f"---\n"
        f"**Источник:** {source_desc}\n"
        f"**Дата:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
    )
    if photo_path:
        header += f"**Фото блюда:** {photo_path.name}\n"
    header += "---\n\n"

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(header + answer)

    logger.info("Результат сохранён: %s", output_path)
    print(f"\n✓ Ответ сохранён в: {output_path}")

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        prog="gary_cli",
        description="Gary — Кухня (рецепт и фото по ингредиентам) и Документы (расшифровка по фото)",
    )
    parser.add_argument("mode", choices=[MODE_KITCHEN, MODE_DOCS], help="Режим работы")
    parser.add_argument("target", help="Кухня: текст с ингредиентами (в кавычках). Документы: путь к фото")
    parser.add_argument("--no-photo", action="store_true", help="Кухня: не генерировать фото блюда")

    args = parser.parse_args()
    chat = _get_client()

    logger.info("Запуск gary_cli — режим: %s", args.mode)

    if args.mode == MODE_KITCHEN:
        run_kitchen(chat, args.target, args.no_photo)
    else:
        if not Path(args.target).is_file():
            logger.error("Файл не найден: %s", args.target)
            sys.exit(1)
        run_documents(chat, args.target)

    logger.info("Завершение работы.")


if __name__ == "__main__":
    main()
