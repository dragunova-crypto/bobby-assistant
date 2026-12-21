"""
Конфигурация парсера конкурентов и Big Model.
Все эталонные значения — в МИЛЛИОНАХ руб. (PDF Ленты и Магнита — в тысячах,
Х5 — в миллионах; приведение единиц делает код, см. units_from_text в main.py).
"""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

COMPETITOR_URLS: list[str] = [
    "https://www.mvideo.ru",
    "https://www.dns-shop.ru",
    "https://www.eldorado.ru",
]

DATA_DIR: str = "data"
HISTORY_FILE: str = "competitor_history.json"

# ---------------------------------------------------------------
# Big Model (Ranvik / Claude Sonnet 5)
# ---------------------------------------------------------------
BIG_MODEL_NAME = "claude-sonnet-5"
BIG_MODEL_BASE_URL = "https://api.ranvik.ru"
BIG_MODEL_API_KEY = os.getenv("RANVIK_API_KEY", "")
BIG_MODEL_ENABLED = os.getenv("BIG_MODEL_ENABLED", "true").lower() == "true"

EXPECTED_SCALE: dict = {
    "лента": {
        "sales":      (900_000, 1_250_000),
        "revenue":    (950_000, 1_300_000),
        "ebitda":     (80_000, 150_000),
        "net_profit": (20_000, 40_000),
    },
    "х5": {
        "revenue":    (3_800_000, 5_200_000),   # итого по группе, не сегмент «Пятёрочка»
        "sales":      (3_800_000, 5_200_000),
        "ebitda":     (200_000, 320_000),
        "net_profit": (10_000, 120_000),
    },
    "магнит": {
        "revenue":    (3_200_000, 4_000_000),   # строка P&L, не Прим. 24 (там + реклама)
        "sales":      (3_200_000, 4_000_000),
        "ebitda":     (250_000, 340_000),
        "net_profit": (-60_000, 150_000),       # 2025: убыток -31 576
    },
}

# ФАКТЫ за 2025 год, млн руб. — сверены с PDF 26-29
EXPECTED_FACTS: dict = {
    "лента": {
        "revenue": 1_103_662.7,   # P&L: 1 103 662 719 тыс.
        "ebitda":  113_015.4,     # Прим. 12: 113 015 443 тыс.
        "net_profit": 34_851.3,   # 34 851 311 тыс.
    },
    "х5": {
        "revenue": 4_642_034.0,   # Прим. 6, итого по сегментам (было 3 614 594 — сегмент «Пятёрочка»)
        "ebitda":  273_109.0,     # Прим. 32 — перепроверить по примечанию
        "net_profit": 83_080.0,   # на долю акционеров материнской компании
    },
    "магнит": {
        "revenue": 3_509_226.0,   # P&L 2025: 3 509 225 556 тыс. (было 3 043 433.5 — это 2024 год)
        "ebitda":  286_874.0,     # расчёт по ОДДС 2025; сверить с прошлым значением 299 639.3
        "net_profit": -31_576.0,  # убыток (31 575 703) тыс.
    },
}

# ФАКТЫ за 6 месяцев 2026, млн руб. (заполнено по Ленте; Магнит/Х5 добрать)
EXPECTED_FACTS_6M: dict = {
    "лента": {
        "revenue": 648_488.1,    # 648 488 059 тыс.
        "ebitda":  58_289.5,     # Прим. 9: 58 289 515 тыс.
        "net_profit": 10_668.9,  # 10 668 930 тыс.
    },
    "магнит": {},
    "х5": {},
}

EBITDA_CALC_COMPANIES: tuple = ("магнит",)