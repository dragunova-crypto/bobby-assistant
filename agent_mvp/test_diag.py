"""Диагностика: проверяем PDF и Ollama по отдельности."""
import io
import httpx
from pypdf import PdfReader

PATH = r"C:\Users\Наталья\VS Code products\gary_web\data\Отчетность за 6 мес 2026 Х5.pdf"

# Шаг 1: извлечение текста
try:
    reader = PdfReader(PATH)
    print(f"Шаг 1 OK: страниц {len(reader.pages)}")
    text = "\n".join(p.extract_text() or "" for p in reader.pages)
    print(f"Извлечено символов: {len(text)}")
    print("Первые 300 символов:")
    print(text[:300])
except Exception as e:
    print(f"Шаг 1 ПРОВАЛ (pypdf): {type(e).__name__}: {e}")

# Шаг 2: ответ Ollama на маленький кусок
try:
    chunk = text[:1000]
    resp = httpx.post(
        "http://localhost:11434/api/generate",
        json={"model": "qwen2.5vl:3b", "prompt": chunk, "stream": False},
        timeout=120.0,
    )
    print(f"\nШаг 2: статус {resp.status_code}")
    print("Ответ модели (первые 300 символов):")
    print(resp.json()["response"][:300])
except Exception as e:
    print(f"\nШаг 2 ПРОВАЛ (ollama): {type(e).__name__}: {e}")

# Шаг 3: мини-прогон логики эндпоинта (2 куска)
CHUNK_SIZE = 6000
ANALYST_PROMPT = (
    "Ты — аналитик розничной торговли. Тебе дан фрагмент отчёта ритейлера. "
    "Извлеки ключевые факты и цифры: выручка, EBITDA, чистая прибыль, "
    "динамика продаж, число магазинов, онлайн-продажи. "
    "Отвечай кратко, списком, только фактами из фрагмента. Без фантазий."
)

try:
    chunks = [text[i:i + CHUNK_SIZE] for i in range(0, len(text), CHUNK_SIZE)]
    print(f"\nШаг 3: всего кусков {len(chunks)}, тестируем первые 2")
    for i, chunk in enumerate(chunks[:2], 1):
        prompt = f"{ANALYST_PROMPT}\n\nФрагмент отчёта:\n{chunk}"
        r = httpx.post(
            "http://localhost:11434/api/generate",
            json={"model": "qwen2.5vl:3b", "prompt": prompt, "stream": False,
                  "options": {"num_predict": 1024}},
            timeout=300.0,
        )
        print(f"--- Кусок {i}: статус {r.status_code} ---")
        print(r.json()["response"][:500])
except Exception as e:
    print(f"\nШаг 3 ПРОВАЛ: {type(e).__name__}: {e}")
