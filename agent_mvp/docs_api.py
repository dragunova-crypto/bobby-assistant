"""
Серёга — закладка «Анализ документов»: договоры, счёт-фактуры, акты, чеки,
ДИ/регламенты. Три режима: соответствие типовым шаблонам, финансовые риски,
краткое содержание (10-15 предложений).

Принимает PDF, фото и скрины (JPG/PNG). PDF обрабатываются текстом через
PyMuPDF; если текста мало (скан) — страницы рендерятся в картинки и уходят
в vision-модель. Фото и скрины идут напрямую в vision-модель (Ranvik/Claude).
"""
from __future__ import annotations

import base64
import json
import os
import traceback

import fitz  # PyMuPDF
import httpx
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

try:
    import config as cfg
except Exception:
    cfg = None


def _cfg(name, default):
    return getattr(cfg, name, default) if cfg else default


BIG_MODEL_API_KEY = _cfg("BIG_MODEL_API_KEY", os.getenv("RANVIK_API_KEY", ""))
BIG_MODEL_BASE_URL = _cfg("BIG_MODEL_BASE_URL", "https://api.ranvik.ru").rstrip("/")
BIG_MODEL_NAME = _cfg("BIG_MODEL_NAME", "claude-sonnet-5")
BIG_MODEL_ENABLED = _cfg("BIG_MODEL_ENABLED", True)

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2")

router = APIRouter()

# --- ограничения ---
MAX_FILES = 5
MAX_BYTES = 15 * 1024 * 1024
MAX_PAGES = 8            # сколько страниц скана отправляем на зрение
TEXT_MIN = 200           # меньше символов текста — считаем документ сканом

IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
DOC_EXT = {".pdf"} | IMG_EXT | {".txt"}

# --- типы документов ---
DOC_TYPES = {
    "contract": "договор",
    "invoice": "счёт-фактура",
    "act": "акт выполненных работ / оказанных услуг",
    "receipt": "чек",
    "regulation": "должностная инструкция / регламент",
    "other": "другой документ (определи тип сам)",
}

# --- типовые шаблоны для режима «соответствие» ---
TEMPLATE_RULES = {
    "contract": [
        "наименование и реквизиты сторон (полные: ИНН, ОГРН/паспорт, адреса)",
        "предмет договора (что именно поставляется/выполняется)",
        "цена и порядок оплаты (сумма, валюта, НДС, этапы)",
        "сроки исполнения и сроки оплаты",
        "ответственность сторон (неустойки, пени)",
        "порядок приёмки и подписания (акты, ТОРГ-12, УПД)",
        "условия расторжения",
        "подписи уполномоченных лиц и печати",
    ],
    "invoice": [
        "номер и дата документа",
        "поставщик и покупатель с ИНН/КПП",
        "грузоотправитель и грузополучатель",
        "наименование товаров/услуг с единицами измерения",
        "количество и цена за единицу",
        "ставка и сумма НДС",
        "итоговая сумма с НДС и без НДС",
        "подписи руководителя, главного бухгалтера, ИП/иное",
    ],
    "act": [
        "номер и дата акта",
        "ссылка на договор-основание",
        "исполнитель и заказчик с реквизитами",
        "перечень выполненных работ/оказанных услуг",
        "период выполнения",
        "стоимость работ и НДС",
        "отметка об отсутствии претензий",
        "подписи обеих сторон",
    ],
    "receipt": [
        "наименование организации/ИП и ИНН",
        "дата и время покупки",
        "номер чека/фискального документа",
        "перечень позиций, количество, цены",
        "итоговая сумма и способ оплаты",
        "признак применения ККТ (QR-код, фискальный признак)",
    ],
    "regulation": [
        "наименование документа и организации",
        "дата утверждения и реквизиты утверждающего лица",
        "область применения (на кого распространяется)",
        "термины и определения (если положено)",
        "обязанности и ответственность",
        "порядок контроля исполнения",
        "подпись/утверждение",
    ],
    "other": [],
}

# --- промпты по режимам ---
PROMPT_COMPLIANCE = (
    "Ты — специалист по документообороту. Оцени документ на соответствие типовой структуре «{dtype}».\n"
    "Типовая структура (обязательные элементы):\n{rules}\n"
    "Для каждого элемента вынеси вердикт: ЕСТЬ / НЕТ / НЕВИДИМО (не читается на скане).\n"
    "В конце: итоговая оценка документа (кратко: какие элементы отсутствуют и чем это грозит)."
)

PROMPT_RISKS = (
    "Ты — специалист по финансовым рискам. Проанализируй документ «{dtype}».\n"
    "Найди и перечисли финансовые условия и риски: суммы (с НДС/без НДС), порядок и сроки оплаты,\n"
    "неустойки и штрафы, условия расторжения, валюта, авансы, подписант и его полномочия.\n"
    "Каждый пункт пометь: [КРИТИЧНО] / [СПОРНО] / [ОК] и одной строкой поясни почему.\n"
    "Если в документе есть арифметика (итог = сумма позиций ± НДС) — проверь её и укажи расхождения.\n"
    "Не выдумывай факты: если условие не видно, пишешь «в документе не видно»."
)

PROMPT_SUMMARY = (
    "Ты — аналитик. Сделай краткое содержание документа «{dtype}».\n"
    "Ровно 10-15 предложений простым языком: о чём документ, кто стороны, ключевые суммы и сроки,\n"
    "главные условия и обязательства. Без воды и без юридических цитат."
)

MODE_INFO = {
    "template": ("Соответствие шаблону", PROMPT_COMPLIANCE),
    "risks": ("Финансовые риски", PROMPT_RISKS),
    "summary": ("Краткое содержание", PROMPT_SUMMARY),
}


# --- вызов модели ---------------------------------------------------------------
def _post_chat(messages, timeout):
    with httpx.Client(timeout=timeout) as client:
        r = client.post(
            BIG_MODEL_BASE_URL + "/v1/chat/completions",
            headers={"Authorization": "Bearer " + BIG_MODEL_API_KEY},
            json={"model": BIG_MODEL_NAME, "messages": messages,
                  "temperature": 0.2, "max_tokens": 4000},
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


def _chat_document(text, images_b64, prompt, timeout=150.0, log=print):
    """Один вызов. Если есть картинки — vision (big model). Если она недоступна
    и есть извлечённый текст — повтор без картинок."""
    errors = []
    if images_b64:
        content = [{"type": "text", "text": prompt}]
        for b64 in images_b64:
            content.append({
                "type": "image_url",
                "image_url": {"url": "data:image/png;base64," + b64},
            })
        if BIG_MODEL_ENABLED and BIG_MODEL_API_KEY:
            try:
                out = _post_chat([{"role": "user", "content": content}], timeout)
                if log:
                    log("[DOCS] vision ok")
                return out
            except Exception as e:
                errors.append("vision: %s" % e)
                if log:
                    log("[DOCS] vision недоступна: %s" % e)
        if not text.strip():
            raise RuntimeError("; ".join(errors) or "нет доступной модели с поддержкой зрения")
    # текстовый путь: цепочка big -> deepseek -> ollama (как в financial-конвейере)
    def _plain(messages, timeout2, url, key, model):
        with httpx.Client(timeout=timeout2) as client:
            r = client.post(
                url + "/v1/chat/completions",
                headers={"Authorization": "Bearer " + key},
                json={"model": model, "messages": messages,
                      "temperature": 0.2, "max_tokens": 4000},
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]

    chain = []
    if BIG_MODEL_ENABLED and BIG_MODEL_API_KEY:
        chain.append((BIG_MODEL_BASE_URL, BIG_MODEL_API_KEY, BIG_MODEL_NAME, timeout))
    if DEEPSEEK_API_KEY:
        chain.append((DEEPSEEK_BASE_URL, DEEPSEEK_API_KEY, DEEPSEEK_MODEL, 90.0))
    chain.append((OLLAMA_URL, "ollama", OLLAMA_MODEL, 60.0))
    errors2 = []
    for url, key, model, t in chain:
        try:
            out = _plain([{"role": "user", "content": prompt}], t, url, key, model)
            if log:
                log("[DOCS] модель %s ок" % model)
            return out
        except Exception as e:
            errors2.append("%s: %s" % (model, e))
            if log:
                log("[DOCS] модель %s недоступна: %s" % (model, e))
    raise RuntimeError("; ".join(errors2) or "нет доступных моделей")


# --- извлечение содержимого файла ------------------------------------------------
def _page_png(doc, index):
    page = doc[index]
    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
    return base64.b64encode(pix.tobytes("png")).decode("ascii")


def extract_content(raw: bytes, filename: str):
    """Возвращает (text, images_b64). PDF: текст; скан -> страницы как картинки.
    Фото/скрины: сразу картинка. TXT: текст."""
    name = (filename or "файл").lower()
    ext = "." + name.rsplit(".", 1)[-1] if "." in name else ""
    if ext == ".pdf":
        doc = fitz.open(stream=raw, filetype="pdf")
        try:
            text = "\n".join(page.get_text() for page in doc)
            if len(text.strip()) < TEXT_MIN and doc.page_count > 0:
                n = min(doc.page_count, MAX_PAGES)
                imgs = [_page_png(doc, i) for i in range(n)]
                return text, imgs
            return text, []
        finally:
            doc.close()
    if ext in IMG_EXT:
        # перекодируем в PNG для однородности (GIF/BMP пропускаем через fitz нельзя —
        # оставляем исходный формат, если он jpg/png, иначе конвертируем через fitz)
        if ext in (".jpg", ".jpeg", ".png", ".webp"):
            mime = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "webp": "webp"}[ext[1:]]
            return "", [("data:%s;base64," % mime) + base64.b64encode(raw).decode("ascii")]
        try:
            doc = fitz.open(stream=raw, filetype="png")
            b64 = _page_png(doc, 0)
            doc.close()
            return "", ["data:image/png;base64," + b64]
        except Exception:
            return "", []
    if ext == ".txt":
        try:
            return raw.decode("utf-8"), []
        except Exception:
            return raw.decode("cp1251", errors="replace"), []
    return "", []


# --- эндпоинт ----------------------------------------------------------------------
@router.post("/docs_analyze")
async def docs_analyze(
    doc_type: str = Form("other"),
    modes: str = Form("summary"),      # JSON-список: ["template","risks","summary"]
    files: list[UploadFile] = File(default=[]),
):
    if doc_type not in DOC_TYPES:
        doc_type = "other"
    try:
        mode_list = json.loads(modes)
    except Exception:
        mode_list = ["summary"]
    mode_list = [m for m in mode_list if m in MODE_INFO]
    if not mode_list:
        mode_list = ["summary"]
    if not files:
        raise HTTPException(400, "Не передано ни одного файла")
    files = files[:MAX_FILES]

    docs = []
    errors = []
    for f in files:
        raw = await f.read()
        if not raw:
            continue
        if len(raw) > MAX_BYTES:
            errors.append("%s: файл больше 15 МБ" % f.filename)
            continue
        if not any((f.filename or "").lower().endswith(e) for e in DOC_EXT):
            errors.append("%s: поддерживаются PDF, JPG/PNG, TXT" % f.filename)
            continue
        try:
            text, imgs = extract_content(raw, f.filename)
        except Exception as e:
            errors.append("%s: не удалось прочитать (%s)" % (f.filename, type(e).__name__))
            continue
        if not text.strip() and not imgs:
            errors.append("%s: нет читаемого содержимого" % f.filename)
            continue
        docs.append({"name": f.filename or "файл", "text": text[:30000], "images": imgs})

    if not docs:
        raise HTTPException(400, "; ".join(errors) or "нет читаемых файлов")

    rules = "\n".join("- " + r for r in TEMPLATE_RULES[doc_type]) or "- типовая структура не задана"
    dtype = DOC_TYPES[doc_type]

    results = []
    for doc in docs:
        for mode in mode_list:
            title, tpl = MODE_INFO[mode]
            prompt = (
                "Проанализируй документ пользователя. Тип документа: %s.\n" % dtype
                + tpl.format(dtype=dtype, rules=rules) + "\n\n"
                "=== ТЕКСТ ДОКУМЕНТА ===\n" + (doc["text"][:15000] or "(текст недоступен, смотри изображения)") + "\n"
            )
            try:
                answer = _chat_document(doc["text"], doc["images"], prompt)
                results.append({"file": doc["name"], "mode": title, "text": answer})
            except Exception as e:
                traceback.print_exc()
                errors.append("%s (%s): %s" % (doc["name"], title, e))

    return JSONResponse({"results": results, "errors": errors, "doc_type": dtype})
