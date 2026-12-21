"""
Серёга — универсальный анализ документов, версия 4.3.

Сценарии (выбирает пользователь на странице):
  annual   — сравнение за год с конкурентами, оценка потенциала, план развития;
  forecast — прогноз за квартал / полугодие / 9 мес по году, прогноз итогов года, мероприятия;
  both     — оба сценария параллельно.

Показатели: выбирает пользователь (чипы на странице) либо вписывает вручную
в поле «Другое…» — модель дополняет перечень сама.
Калибровка (EXPECTED_FACTS / EXPECTED_SCALE / EXPECTED_FACTS_6M) — опциональна:
без неё работают общие границы разумности и арбитраж моделью.

Новое в 4.2:
  - единицы определяются по шапкам страниц («в тысячах…» / «в миллионах…»),
    денежные значения приводятся к МИЛЛИОНАМ руб.;
  - период документа определяется автоматически (годовой / промежуточный 6 мес);
    для промежуточных отчётов факты берутся из EXPECTED_FACTS_6M;
  - числа в скобках распознаются как убытки (отрицательные значения);
  - анти-ловушки: сегменты сетей Х5 и примечание Магнита о рекламе/упаковке
    отсекаются стоп-листом и продублированы в промптах.
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import threading
import time
import traceback
import uuid
from typing import Optional

import fitz  # PyMuPDF
import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

# --- конфигурация ---------------------------------------------------------------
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
EXPECTED_SCALE = _cfg("EXPECTED_SCALE", {}) or {}
EXPECTED_FACTS = _cfg("EXPECTED_FACTS", {}) or {}
EXPECTED_FACTS_6M = _cfg("EXPECTED_FACTS_6M", {}) or {}
EBITDA_CALC_COMPANIES = _cfg("EBITDA_CALC_COMPANIES", ()) or ()

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1")

app = FastAPI()
JOBS = {}
_JOBS_LOCK = threading.Lock()

# --- справочник показателей ------------------------------------------------------
METRICS = {
    "sales": {
        "label": "Объём продаж (товарооборот)", "units": "млн руб.",
        "synonyms": ["объём продаж", "объем продаж", "товарооборот",
                     "розничные продажи", "продажи"],
        "sanity": (100, 100_000_000),
    },
    "revenue": {
        "label": "Выручка", "units": "млн руб.",
        "synonyms": ["выручка", "чистая выручка", "total revenue"],
        "sanity": (100, 100_000_000),
    },
    "ebitda": {
        "label": "EBITDA", "units": "млн руб.",
        "synonyms": ["ebitda"],
        "sanity": (10, 10_000_000),
    },
    "net_profit": {
        "label": "Чистая прибыль (убыток)", "units": "млн руб.",
        "synonyms": ["чистая прибыль", "чистый убыток", "прибыль за период",
                     "убыток за период", "чистая (убыток)",
                     "прибыль за год", "убыток за год"],
        "sanity": (-1_000_000, 10_000_000),
    },
    "operating_profit": {
        "label": "Операционная прибыль", "units": "млн руб.",
        "synonyms": ["операционная прибыль", "прибыль от операционной"],
        "sanity": (10, 10_000_000),
    },
    "capex": {
        "label": "Capex (кап. расходы)", "units": "млн руб.",
        "synonyms": ["capex", "капитальные расходы", "инвестиции в основные"],
        "sanity": (0, 5_000_000),
    },
    "debt": {
        "label": "Долг (кредиты и займы)", "units": "млн руб.",
        "synonyms": ["кредиты и займы", "долг", "заёмные средства", "заемные средства"],
        "sanity": (0, 10_000_000),
    },
    "avg_check": {
        "label": "Средний чек", "units": "руб.",
        "synonyms": ["средний чек", "средний размер чека"],
        "sanity": (10, 1_000_000),
    },
    "ebitda_margin": {
        "label": "Рентабельность по EBITDA", "units": "%",
        "synonyms": ["рентабельность по ebitda", "маржа ebitda", "ebitda margin"],
        "sanity": (0, 100),
    },
}

DEFAULT_METRICS = ["sales", "revenue", "ebitda", "net_profit"]

# строки, которые никогда не дают кандидатов (мусор из чужих разделов отчёта).
# пятерочка/перекресток/чижик — сегменты Х5; реклама/упаковка — примечание Магнита
# о выручке с побочными доходами (Прим. 24 годового и 6-мес отчетов).
STOP_PATTERNS = [
    r"основных средств",
    r"инвестиционной деятельности",
    r"финансовой деятельности",
    r"операционной деятельности",
    r"текущей деятельности",
    r"пят[её]рочк",
    r"пятерочк",
    r"перекр[её]сток",
    r"чижик",
    r"карусель",
    r"реклама",
    r"упаковк",
    r"на\s+акцию",
    r"дивиденд",
    r"купли-продаж",
    r"цены\s+продажи",
    r"сделк[аи]\s+продажи",
    r"если\s+бы",
    r"составил[аи]?\s+бы",
    r"для\s+продажи",
    r"возможн\w*\s+цен\w*\s+продажи",
    r"перепродаж",
    r"объединение\s+произошло",
    r"приобретенн",
    r"от\s+продажи\s+прав",
]

INTERIM_MARKERS = ["6 мес", "полугод", "9 мес", "3 мес", "квартал", "полгода",
                   "шесть месяцев", "три месяца", "девять месяцев"]

# признаки промежуточного (квартального/полугодового) отчёта в целом
DOC_INTERIM_KEYS = ["промежуточн", "шесть месяцев", "полугод", "6 мес",
                    "9 мес", "три месяца"]

# шапки единиц на страницах отчётов
UNIT_TH = re.compile(r"в\s+тысячах(?:\s+\S+)*?\s*(?:руб|рубл)|в\s+тыс\.?\s*(?:руб|рубл)", re.I)
UNIT_MLN = re.compile(r"в\s+миллионах(?:\s+\S+)*?\s*(?:руб|рубл)|в\s+млн\s*(?:руб|рубл)", re.I)

_NUM_NEG = re.compile(
    r"\((\d{1,3}(?:[ \u00A0]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)\)")
_NUM_GROUP = re.compile(r"\d{1,3}(?:[ \u00A0]\d{3})+(?:[.,]\d+)?")
_NUM_PLAIN = re.compile(r"\d+(?:[.,]\d+)?")

SCENARIO_PROMPTS = {
    "annual": (
        "Сценарий «Итоги года». Сделай по данным компаний: "
        "1) сравнение показателей за последний полный отчётный год — кто лидер по каждому показателю; "
        "2) оценку потенциала каждой компании — планы, инвестиционные программы, экспансия из текстов отчётов; "
        "3) план развития (краткие рекомендации)."
    ),
    "forecast": (
        "Сценарий «Прогноз». Сделай по данным компаний: "
        "1) прогноз показателей на оставшиеся периоды текущего года (квартал, полугодие, 9 месяцев) "
        "на основе имеющейся динамики — с оговоркой, что это оценка; "
        "2) прогноз итогов года; "
        "3) мероприятия — конкретные шаги для каждой компании."
    ),
    "both": (
        "Сценарий «Оба параллельно». Сделай обе части: "
        "Часть 1 — итоги года: сравнение за последний полный год, потенциал каждой компании, план развития. "
        "Часть 2 — прогноз: квартал, полугодие, 9 месяцев, итоги года, мероприятия."
    ),
}


# --- утилиты разбора чисел -------------------------------------------------------
def _to_float(s):
    s = s.replace("\u00A0", " ").replace(" ", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _numbers_from_line(line):
    """Числа строки. Групповые: «1 103 662 719» — группы по 3 цифры с одним
    пробелом/nbsp между ними; двойной пробел считается границей колонки.
    Числа в скобках — это убытки: добавляем и отрицательный, и положительный
    вариант (скобки могут оказаться частью соседней колонки).
    Если группа начинается коротким блоком (код формы «16», «25»), добавляем
    вариант разбора без него."""
    raw = []
    for m in _NUM_NEG.finditer(line):
        v = _to_float(m.group(1))
        if v is not None and abs(v) > 1:
            raw.append(-abs(v))
            raw.append(abs(v))
    for m in _NUM_GROUP.finditer(line):
        grp = m.group(0).replace("\u00A0", " ")
        v = _to_float(grp)
        if v is not None:
            raw.append(v)
        toks = grp.split()
        n = len(toks)
        for i in range(n):
            for length in range(1, min(4, n - i) + 1):
                seg = toks[i:i + length]
                if not re.fullmatch(r"\d{1,3}", seg[0]):
                    continue
                if len(seg[0]) > 1 and seg[0].startswith("0"):
                    continue
                if not all(re.fullmatch(r"[1-9]\d{2}", t) for t in seg[1:]):
                    continue
                v2 = _to_float(" ".join(seg))
                if v2 is not None:
                    raw.append(v2)
    for m in _NUM_PLAIN.finditer(line):
        s = m.group(0)
        if len(s) > 1 and s.startswith("0"):
            continue
        v = _to_float(s)
        if v is not None:
            raw.append(v)
    return raw


def _is_interim(line):
    low = line.lower()
    return any(k in low for k in INTERIM_MARKERS)


def _year_in_line(line):
    m = re.search(r"\b(20\d\d)\b", line)
    return int(m.group(1)) if m else None


def _is_noise_line(line):
    low = line.lower()
    return any(re.search(p, low) for p in STOP_PATTERNS)


def is_interim_doc(text, filename=""):
    """Промежуточный отчёт (6 мес / квартал) или годовой.
    Сначала смотрим имя файла («6 мес» против «годовой»), затем текст:
    титул промежуточного отчёта содержит «промежуточная … финансовая…»
    в начале документа. Упоминания «шесть месяцев» в примечаниях годового
    отчёта больше не считают документ промежуточным."""
    name = (filename or "").lower()
    if any(k in name for k in INTERIM_MARKERS):
        return True
    if "годов" in name or "12 мес" in name:
        return False
    head = text[:2000].lower()
    if "промежуточн" in head and "финансов" in head:
        return True
    return False


def _line_is_data_row(ln):
    """Строка таблицы, почти целиком состоящая из чисел (название — на другой строке)."""
    if not ln:
        return False
    digits = len(re.findall(r"[\d\u00A0 ]", ln))
    return digits >= max(6, int(len(ln) * 0.5))


def _numbers_below(lines, idx, span=4):
    """Числа ближайшей строки-данных ниже: сначала чисто числовая строка,
    иначе первая текстовая строка с числами. Годы (1900–2100) отбрасываются —
    это даты периодов, а не значения. Возвращает (числа, номер строки)."""
    fallback = None
    for j in range(1, span + 1):
        k = idx + j
        if k >= len(lines):
            break
        nxt = lines[k].strip()
        if len(nxt) < 3:
            continue
        nums = [v for v in _numbers_from_line(nxt)
                if not (1900.0 <= v <= 2100.0 and float(v).is_integer())]
        if not nums:
            continue
        if _line_is_data_row(nxt):
            return nums, k + 1
        if fallback is None:
            fallback = (nums, k + 1)
    return fallback if fallback is not None else ([], None)


def extract_candidates(text, metric_key):
    """Кандидаты значения показателя: числа из строк с упоминанием показателя.
    Единицы берутся из ближайшей шапки страницы выше по тексту. Денежные
    показатели при известном масштабе «в тысячах» приводятся к млн руб.
    (в списке остаётся только приведённое значение)."""
    meta = METRICS.get(metric_key)
    if not meta:
        return []
    syn = [s.lower() for s in meta["synonyms"]]
    money = meta["units"] == "млн руб."
    out = []
    unit = None  # 1000.0 — «в тысячах», 1.0 — «в миллионах», None — не определено
    lines = text.splitlines()
    for lineno, line in enumerate(lines, 1):
        ln = line.strip()
        if UNIT_TH.search(ln):
            unit = 1000.0
        elif UNIT_MLN.search(ln):
            unit = 1.0
        if len(ln) < 4 or _is_noise_line(ln):
            continue
        low = ln.lower()
        if not any(s in low for s in syn):
            continue
        nums, src_lineno = _numbers_from_line(ln), lineno
        if not nums:
            # название строки и её числа разнесены по строкам —
            # берём числа ближайшей строки-данных ниже
            nums, src_lineno = _numbers_below(lines, lineno)
        if not nums:
            continue
        variants = set()
        for v in nums:
            if unit == 1000.0 and money:
                if abs(v) > 1:
                    variants.add(round(v / 1000.0, 3))
            elif unit == 1.0:
                variants.add(v)
            else:
                variants.add(v)
                if abs(v) >= 1_000_000:
                    variants.add(round(v / 1000.0, 3))
        if not variants:
            continue
        out.append({
            "values": sorted(variants),
            "line": ln[:220],
            "lineno": src_lineno,
            "interim": _is_interim(ln),
            "year": _year_in_line(ln),
            "unit": unit,
        })
    return out


def harvest_plans(text, limit=24):
    """Строки о планах/инвестициях/экспансии — для сценария «Итоги года»."""
    keys = ["планирует", "план", "инвест", "экспан", "открытие", "развитие",
            "строительств", "расширени", "приобрела", "стратегия"]
    out = []
    for line in text.splitlines():
        ln = line.strip()
        if len(ln) < 25:
            continue
        low = ln.lower()
        if any(k in low for k in keys):
            out.append(ln[:200])
        if len(out) >= limit:
            break
    return out


# --- выбор значения: факт -> диапазон -> арбитр -----------------------------------
def _in_sanity(metric_key, v):
    lo, hi = METRICS[metric_key]["sanity"]
    return lo <= v <= hi


def _flat_values(cands, metric_key):
    out = []
    for c in cands:
        for v in c["values"]:
            if _in_sanity(metric_key, v):
                out.append((v, c))
    return out


def _facts_for(clow, interim):
    src = EXPECTED_FACTS_6M if interim else EXPECTED_FACTS
    return (src.get(clow) or {})


def select_value(company, metric_key, cands, interim, arbiter):
    vals = _flat_values(cands, metric_key)
    if not vals:
        return None
    clow = company.lower()
    # 1) факт — ближайшее к подтверждённому значению (годовые или 6-мес факты)
    fact = _facts_for(clow, interim).get(metric_key)
    if fact is not None:
        pool = [(v, c) for v, c in vals if c["interim"] == interim] or vals
        v, c = min(pool, key=lambda t: abs(t[0] - fact))
        if abs(v - fact) / max(abs(fact), 1.0) < 0.35:
            return {"value": v, "source": "fact", "line": c["line"], "lineno": c["lineno"]}
    # 2) эталонный диапазон (годовые масштабы; для промежуточного периода —
    #    только если факт за 6 мес не задан)
    rng = (EXPECTED_SCALE.get(clow) or {}).get(metric_key)
    if rng:
        if interim:
            pool = [(v, c) for v, c in vals if c["interim"]]
        else:
            pool = [(v, c) for v, c in vals if not c["interim"]]
        if not pool:
            pool = vals
        in_rng = [(v, c) for v, c in pool if rng[0] <= v <= rng[1]]
        if in_rng:
            center = (rng[0] + rng[1]) / 2.0
            v, c = min(in_rng, key=lambda t: abs(t[0] - center))
            return {"value": v, "source": "range", "line": c["line"], "lineno": c["lineno"]}
        if not _facts_for(clow, interim):
            return None  # для промежуточного периода без фактов не тянемся к годовым масштабам
    # 3) арбитраж моделью
    pick = arbiter(company, metric_key, vals, interim)
    if pick is not None:
        return pick
    return None


ARBITER_RULES = (
    "Правила выбора:\n"
    "- строки с названиями сетей («Пятёрочка», «Перекрёсток», «Чижик») — это сегменты группы, а не группа в целом; для группы ищите строку с «Итого»;\n"
    "- строки с упоминанием рекламы или упаковки — примечание о выручке с побочными доходами, это НЕ основная выручка отчёта о прибыли и убытке;\n"
    "- отрицательное число (со знаком минус) — это убыток; не путайте его с положительными числами соседних колонок;\n"
    "- если у числа две колонки (текущий и предыдущий период), выбирайте значение ТЕКУЩЕГО периода (более позднего года).\n"
)


def make_arbiter(log):
    def arbiter(company, metric_key, vals, interim):
        meta = METRICS[metric_key]
        lines = []
        seen = set()
        for v, c in vals:
            if c["line"] in seen:
                continue
            seen.add(c["line"])
            lines.append(c["line"])
            if len(lines) >= 8:
                break
        period = ("за промежуточный период (6 месяцев текущего года)"
                  if interim else "за последний полный отчётный год")
        prompt = (
            "Ты — арбитр финансовых данных. В отчёте компании «%s» найдено несколько чисел "
            "для показателя «%s». Выбери значение %s.\n%s"
            "Строки отчёта:\n%s\n"
            "Ответь только числом (в млн руб., если показатель в млн руб.; в процентах — если в процентах; "
            "убыток — со знаком минус). Если ни одно число не подходит — ответь НЕТ." %
            (company, meta["label"], period, ARBITER_RULES,
             "\n".join("- " + s for s in lines))
        )
        try:
            text = _chat_simple(prompt)
        except Exception as e:
            log("[ARBITER] модель недоступна: %s" % e)
            return None
        m = re.search(r"-?\d[\d\s]*(?:[.,]\d+)?", text.replace("\u00A0", " "))
        if not m:
            return None
        v = _to_float(m.group(0))
        if v is None:
            return None
        for cand_v, c in vals:
            if abs(cand_v - v) <= max(abs(v) * 0.01, 0.5):
                log("[ARBITER] %s/%s: выбрано %s (строка %s)" % (company, metric_key, v, c["lineno"]))
                return {"value": cand_v, "source": "arbiter", "line": c["line"], "lineno": c["lineno"]}
        return None
    return arbiter


# --- модели: Клауд (Ranvik) -> DeepSeek -> Ollama -----------------------------------
def _post_chat(base_url, api_key, model, messages, timeout):
    with httpx.Client(timeout=timeout) as client:
        r = client.post(
            base_url + "/v1/chat/completions",
            headers={"Authorization": "Bearer " + api_key},
            json={"model": model, "messages": messages, "temperature": 0.2,
                  "max_tokens": 2500},
        )
        r.raise_for_status()
        data = r.json()
        return data["choices"][0]["message"]["content"]


def _chat(messages, timeout=300.0, log=print):
    chain = []
    if BIG_MODEL_ENABLED and BIG_MODEL_API_KEY:
        chain.append(("big", lambda: _post_chat(BIG_MODEL_BASE_URL, BIG_MODEL_API_KEY,
                                                BIG_MODEL_NAME, messages, timeout)))
    if DEEPSEEK_API_KEY:
        chain.append(("deepseek", lambda: _post_chat(DEEPSEEK_BASE_URL, DEEPSEEK_API_KEY,
                                                     DEEPSEEK_MODEL, messages, timeout)))
    chain.append(("ollama", lambda: _post_chat(OLLAMA_URL, "ollama", OLLAMA_MODEL, messages, 60.0)))
    errors = []
    for name, fn in chain:
        try:
            out = fn()
            if log:
                log("[MODEL] %s ok" % name)
            return out
        except Exception as e:
            errors.append("%s: %s" % (name, e))
            if log:
                log("[MODEL] %s недоступна: %s" % (name, e))
    raise RuntimeError("нет доступных моделей: " + "; ".join(errors))


def _chat_simple(prompt):
    return _chat([{"role": "user", "content": prompt}], timeout=90.0, log=None)


# --- график -----------------------------------------------------------------------
def build_chart(table, companies):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.rcParams["font.family"] = ["DejaVu Sans"]
    except Exception:
        return None
    metrics = [k for k, row in table.items()
               if any(row.get(c) and isinstance(row[c].get("annual"), (int, float)) for c in companies)]
    if not metrics:
        return None
    n = len(metrics)
    cols = min(3, n)
    rows = math.ceil(n / cols)
    fig, axes = plt.subplots(rows, cols, figsize=(6 * cols, 4.5 * rows), squeeze=False)
    colors = ["#7c6cf0", "#4ecdb4", "#f5a35c", "#e05c8a", "#5cb8f5", "#b88cf5"]
    flat = [a for r in axes for a in r]
    for i, mk in enumerate(metrics):
        ax = flat[i]
        vals, labels = [], []
        for cname in companies:
            cell = table[mk].get(cname) or {}
            v = cell.get("annual")
            vals.append(v if isinstance(v, (int, float)) else 0.0)
            labels.append(cname if isinstance(v, (int, float)) else "нет данных")
        ax.bar(labels, vals, color=colors[: len(labels)])
        for x, v in enumerate(vals):
            if v:
                ax.text(x, v, format(v, ",.0f").replace(",", " "), ha="center", va="bottom", fontsize=9)
        ax.set_title(METRICS[mk]["label"] + ", " + METRICS[mk]["units"], fontsize=11)
        pos = [v for v in vals if v > 0]
        if pos and min(pos) > 0 and max(pos) / min(pos) > 100:
            ax.set_yscale("log")
        ax.tick_params(axis="x", labelrotation=12, labelsize=9)
    fig.tight_layout()
    for k in range(n, len(flat)):
        flat[k].axis("off")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130)
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


# --- конвейер задачи ---------------------------------------------------------------
def _log_job(job_id, msg):
    print("[JOB %s] %s" % (job_id, msg), flush=True)
    with _JOBS_LOCK:
        job = JOBS.get(job_id)
        if job:
            job.setdefault("progress", []).append(msg)


def run_job(job_id, companies, scenario, metric_keys, custom_metrics, user_query):
    try:
        log = lambda m: _log_job(job_id, m)
        log("[PIPE] конвейер 4.3 — извлечение с lookahead и периодом по имени файла")
        arbiter = make_arbiter(log)

        # регистрируем пользовательские показатели
        for cm in custom_metrics:
            key = "custom_" + str(abs(hash(cm)) % 10**8)
            METRICS.setdefault(key, {
                "label": cm, "units": "—", "synonyms": [cm.lower()],
                "sanity": (-1e13, 1e13),
            })
            if key not in metric_keys:
                metric_keys.append(key)

        # период каждого документа: годовой или промежуточный (6 мес / квартал)
        for comp in companies:
            comp["doc_interim"] = is_interim_doc(comp["text"], comp.get("filename", ""))
            log("[DOC] %s: период %s" % (
                comp["name"],
                "промежуточный (6 месяцев / квартал)" if comp["doc_interim"] else "полный год"))

        # извлечение и выбор значений
        table = {}
        for mk in metric_keys:
            meta = METRICS.get(mk)
            if not meta:
                continue
            row = {}
            for comp in companies:
                cands = extract_candidates(comp["text"], mk)
                # в годовом отчёте промежуточного значения нет, в промежуточном — годового
                annual = None if comp["doc_interim"] else select_value(
                    comp["name"], mk, cands, interim=False, arbiter=arbiter)
                inter = select_value(
                    comp["name"], mk, cands, interim=True, arbiter=arbiter) if comp["doc_interim"] else None
                cell = {}
                if annual:
                    cell["annual"] = annual["value"]
                    cell["source"] = annual["source"]
                if inter:
                    cell["interim"] = inter["value"]
                    cell["source"] = inter["source"]
                row[comp["name"]] = cell or None
                log("[SELECT] %s/%s: год=%s период=%s (%s)" % (
                    comp["name"], mk, cell.get("annual"), cell.get("interim"),
                    cell.get("source", "нет данных")))
            table[mk] = row

        # данные для модели
        data = {"companies": [], "table": table}
        for comp in companies:
            entry = {"name": comp["name"], "period": "6 месяцев" if comp["doc_interim"] else "год"}
            if scenario in ("annual", "both"):
                entry["plans"] = harvest_plans(comp["text"])
            entry["interim_context"] = [
                c["line"] for mk in metric_keys
                for c in extract_candidates(comp["text"], mk) if c["interim"]
            ][:12]
            data["companies"].append(entry)

        scen_text = SCENARIO_PROMPTS.get(scenario, SCENARIO_PROMPTS["annual"])
        prompt = (
            "Ты — финансовый аналитик. Пользователь загрузил отчёты компаний.\n"
            "Запрос пользователя: «" + (user_query or "") + "»\n" +
            scen_text + "\n\n"
            "Важно про данные:\n"
            "- все денежные значения приведены к МИЛЛИОНАМ руб. (тысячные пересчитаны автоматически);\n"
            "- убытки переданы отрицательными числами (например, у Магнита в 2025 и 1П2026 — убыток);\n"
            "- период у каждой компании указан в поле period: у годовых отчётов — год, у промежуточных — 6 месяцев;\n"
            "- не путайте значения за полный год и за промежуточный период — сравнивайте сопоставимые периоды;\n"
            "- если у компании в таблице только interim — это данные за 6 месяцев, экстраполируйте аккуратно и с оговоркой.\n\n"
            "Извлечённые данные (JSON):\n" + json.dumps(data, ensure_ascii=False)[:12000] +
            "\n\nПравила: опирайся только на приведённые данные; если показателя нет — пиши «нет данных», "
            "не выдумывай; рост/падение считай по парам значений текущий/предыдущий период.\n"
            'Ответь строго в JSON: {"sections": [{"title": "...", "text": "..."}], '
            '"leaders": {"<показатель>": "<компания>"}, "summary": "..."} — без markdown-обёрток.'
        )
        log("[MODEL] обращение к большой модели…")
        raw = _chat([{"role": "user", "content": prompt}], log=log)
        narrative = None
        try:
            m = re.search(r"\{.*\}", raw, re.S)
            narrative = json.loads(m.group(0)) if m else None
        except Exception:
            narrative = None
        if not narrative:
            narrative = {"sections": [{"title": "Ответ модели", "text": raw[:4000]}],
                         "leaders": {}, "summary": ""}

        chart_png = build_chart(table, [c["name"] for c in companies])
        result = {
            "scenario": scenario,
            "companies": [c["name"] for c in companies],
            "metrics_used": [METRICS[mk]["label"] for mk in metric_keys if mk in METRICS],
            "table": table,
            "narrative": narrative,
            "chart_png": chart_png,
        }
        with _JOBS_LOCK:
            if job_id in JOBS:
                JOBS[job_id]["result"] = result
                JOBS[job_id]["status"] = "done"
        log("Готово.")
    except Exception as e:
        traceback.print_exc()
        with _JOBS_LOCK:
            if job_id in JOBS:
                JOBS[job_id]["status"] = "error"
                JOBS[job_id]["error"] = type(e).__name__ + ": " + str(e)


# --- эндпоинты ----------------------------------------------------------------------
@app.get("/sergei_health")
def health():
    return {"ok": True}


def _parse_custom(s):
    return [p.strip() for p in re.split(r"[;,]", s or "") if p.strip()][:6]


@app.post("/analyzereports_start")
async def analyzereports_start(
    query: str = Form(""),
    scenario: str = Form("annual"),
    metrics: str = Form("[]"),
    custom_metrics: str = Form(""),
    names: str = Form("[]"),
    files: list[UploadFile] = File(default=[]),
):
    try:
        metric_keys = json.loads(metrics)
        if not isinstance(metric_keys, list):
            metric_keys = list(DEFAULT_METRICS)
    except Exception:
        metric_keys = list(DEFAULT_METRICS)
    metric_keys = [k for k in metric_keys if k in METRICS or k.startswith("custom_")]
    if not metric_keys and not _parse_custom(custom_metrics):
        metric_keys = list(DEFAULT_METRICS)
    if scenario not in ("annual", "forecast", "both"):
        scenario = "annual"

    try:
        nm = json.loads(names)
    except Exception:
        nm = []

    companies = []
    for i, f in enumerate(files):
        raw = await f.read()
        if not raw:
            continue
        try:
            doc = fitz.open(stream=raw, filetype="pdf")
            text = "\n".join(page.get_text() for page in doc)
            doc.close()
        except Exception:
            text = ""
        if not text.strip():
            raise HTTPException(400, "Не удалось извлечь текст из " + (f.filename or "файла"))
        cname = nm[i] if i < len(nm) and nm[i] else (f.filename or "Файл %d" % (i + 1))
        companies.append({"name": cname[:60], "text": text,
                          "filename": f.filename or ""})

    if not companies:
        raise HTTPException(400, "Не передано ни одного документа")
    if len(companies) > 6:
        companies = companies[:6]

    job_id = "job_%s_%s" % (time.strftime("%Y%m%d_%H%M%S"), str(uuid.uuid4())[:4])
    with _JOBS_LOCK:
        JOBS[job_id] = {"status": "running", "progress": ["Старт анализа"],
                        "started": time.time(), "result": None, "error": None}
    threading.Thread(
        target=run_job,
        args=(job_id, companies, scenario, metric_keys,
              _parse_custom(custom_metrics), query or ""),
        daemon=True,
    ).start()
    return {"job_id": job_id}


@app.get("/analysis_status/{job_id}")
def analysis_status(job_id: str):
    with _JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            raise HTTPException(404, "задача не найдена")
        out = {"status": job["status"],
               "progress": job.get("progress", []),
               "elapsed": round(time.time() - job.get("started", time.time()))}
        if job["status"] == "done":
            out["result"] = job["result"]
        if job["status"] == "error":
            out["error"] = job.get("error", "")
    return JSONResponse(out)


@app.post("/analyzereports")
async def analyzereports_legacy(
    query: str = Form(""),
    scenario: str = Form("annual"),
    metrics: str = Form("[]"),
    custom_metrics: str = Form(""),
    names: str = Form("[]"),
    files: list[UploadFile] = File(default=[]),
):
    start = await analyzereports_start(query, scenario, metrics,
                                       custom_metrics, names, files)
    job_id = start["job_id"]
    for _ in range(600):
        st = analysis_status(job_id)
        if st["status"] in ("done", "error"):
            if st["status"] == "error":
                raise HTTPException(500, st.get("error", "ошибка анализа"))
            return st["result"]
        time.sleep(2.0)
    raise HTTPException(504, "анализ не завершился за отведённое время")
