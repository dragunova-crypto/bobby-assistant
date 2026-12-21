"""
Конфигурация парсера конкурентов и Big Model.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# URL конкурентов для мониторинга
COMPETITOR_URLS: list[str] = [
    "https://www.mvideo.ru",
    "https://www.dns-shop.ru",
    "https://www.eldorado.ru",
]

# Путь к папке с данными (JSON-история)
DATA_DIR: str = "data"

# Имя файла истории
HISTORY_FILE: str = "competitor_history.json"

# ---------------------------------------------------------------
# Big Model (Ranvik / Claude Sonnet 5)
# ---------------------------------------------------------------
BIG_MODEL_NAME = "claude-sonnet-5"
BIG_MODEL_BASE_URL = "https://api.ranvik.ru"
BIG_MODEL_API_KEY = os.getenv("RANVIK_API_KEY", "")
BIG_MODEL_ENABLED = os.getenv("BIG_MODEL_ENABLED", "true").lower() == "true"

# Эталонные диапазоны показателей, млн руб.
# Значения вне диапазона считаются чужой строкой.
EXPECTED_SCALE: dict = {
    "лента": {
        "sales":      (900_000, 1_250_000),
        "revenue":    (950_000, 1_300_000),
        "ebitda":     (80_000, 150_000),
        "net_profit": (20_000, 40_000),
    },
    "х5": {
        "revenue":    (2_900_000, 4_800_000),
        "sales":      (2_900_000, 4_800_000),
        "ebitda":     (200_000, 320_000),      # факт: 273 109 (Прим. 32)
        "net_profit": (10_000, 120_000),
    },
    "магнит": {
        "revenue":    (1_400_000, 4_200_000),
        "sales":      (1_400_000, 4_200_000),
        "ebitda":     (250_000, 340_000),      # факт: ~299 639 (расчёт)
        "net_profit": (-60_000, 150_000),      # 2025: убыток 31 576
    },
}

# Эталонные ФАКТЫ за 2025 год, млн руб. Когда в годовом отчёте рядом
# с показателем стоит сразу два числа (2025 и 2024), код выбирает
# то, что ближе к факту, — а не первое попавшееся или центр диапазона.
# Задавайте факт только там, где он подтверждён отчётом.
EXPECTED_FACTS: dict = {
    "лента": {
        "revenue": 1_103_662.7,
        "ebitda":  113_015.4,
    },
    "х5": {
        "revenue": 3_614_594.0,
        "ebitda":  273_109.0,        # Прим. 32 годового отчёта
    },
    "магнит": {
        "revenue": 3_043_433.5,
        "ebitda":  299_639.3,        # расчётная EBITDA (EBITDA_CALC_COMPANIES)
    },
}

# Компании, у которых EBITDA в отчёте НЕ выделена отдельной строкой:
# считается расчётом (операционная прибыль + амортизация из ОДДС).
EBITDA_CALC_COMPANIES: tuple = ("магнит",)
