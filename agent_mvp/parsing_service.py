"""
Парсер конкурентов на Selenium.
Открывает страницу, собирает товары (название + цена), распознаёт
анти-бот-заглушки, сохраняет в JSON-историю и возвращает только
записи текущего прогона.
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from config import DATA_DIR, COMPETITOR_URLS, HISTORY_FILE

# Сколько последних записей храним в истории
MAX_HISTORY = 500

TITLE_SELECTORS = [
    "h2.product-title", "h3.product-title", ".product-card__title",
    ".product-title", ".item-title", "[data-testid*='title']",
]
PRICE_SELECTORS = [
    ".price-value", ".price", ".cost", '[data-testid="price"]',
    ".product-price", "[class*='price']",
]
PRICE_RE = re.compile(r"(\d[\d\s\u00a0]*)\s*(?:₽|руб\.?)")

# Признаки анти-бот-заглушек и запретов (в заголовке или начале тела страницы)
BLOCK_MARKERS = [
    "безопасные платежи",
    "доступ к сайту",
    "http 403", "request id", "guru meditation",
    "доступ ограничен",
    "robot", "captcha",
]

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")


def _ensure_data_dir() -> Path:
    p = Path(DATA_DIR)
    p.mkdir(exist_ok=True)
    return p


def _load_history(path: Path) -> list[dict]:
    f = path / HISTORY_FILE
    if f.exists():
        try:
            return json.load(open(f, "r", encoding="utf-8"))
        except Exception:
            return []
    return []


def _save_history(path: Path, history: list[dict]) -> None:
    f = path / HISTORY_FILE
    with open(f, "w", encoding="utf-8") as fh:
        json.dump(history[-MAX_HISTORY:], fh, ensure_ascii=False, indent=2)


def _collect(driver, selectors: list[str], max_n: int = 30) -> list[str]:
    """Первый селектор, который что-то вернул."""
    for sel in selectors:
        try:
            elems = driver.find_elements(By.CSS_SELECTOR, sel)
            vals = [e.text.strip() for e in elems if e.text.strip()]
            if vals:
                return vals[:max_n]
        except Exception:
            continue
    return []


def _wait_for_content(driver, timeout: int = 20) -> bool:
    """Ждёт, пока на странице появятся цены или заголовки товаров
    (SPA-сайты рендерят их через JavaScript)."""
    def ready(d):
        for sel in PRICE_SELECTORS + TITLE_SELECTORS:
            try:
                if d.find_elements(By.CSS_SELECTOR, sel):
                    return True
            except Exception:
                pass
        body_text = d.find_element(By.TAG_NAME, "body").text
        return bool(PRICE_RE.search(body_text))
    try:
        WebDriverWait(driver, timeout).until(ready)
        return True
    except Exception:
        return False


def _is_blocked(driver) -> tuple[bool, str]:
    """Проверяет, не заглушка ли перед нами вместо каталога."""
    try:
        page_title = (driver.title or "").lower()
    except Exception:
        page_title = ""
    try:
        body_head = driver.find_element(By.TAG_NAME, "body").text[:600].lower()
    except Exception:
        body_head = ""
    blocked = any(m in page_title or m in body_head for m in BLOCK_MARKERS)
    return blocked, (driver.title or "" if blocked else "")


def _parse_page(driver: webdriver.Chrome, url: str) -> dict:
    driver.get(url)
    _wait_for_content(driver)

    now = datetime.now(timezone.utc).isoformat()

    # Распознаём блокировку: страница-заглушка вместо каталога
    blocked, title = _is_blocked(driver)
    if blocked:
        return {"url": url, "captured_at": now,
                "products": [], "blocked": True, "page_title": title}

    results = {"url": url, "captured_at": now, "products": []}

    titles = _collect(driver, TITLE_SELECTORS)
    prices_raw = _collect(driver, PRICE_SELECTORS)

    # Фолбэк по ценам: ищем «1 234 ₽» в тексте страницы
    if not prices_raw:
        try:
            body = driver.find_element(By.TAG_NAME, "body").text
            prices_raw = [m.group(0).strip()
                          for m in PRICE_RE.finditer(body)][:30]
        except Exception:
            pass

    # Фолбэк по заголовкам: осмысленные короткие строки из тела страницы
    if not titles:
        try:
            body = driver.find_element(By.TAG_NAME, "body").text
            titles = [ln.strip() for ln in body.splitlines()
                      if 10 < len(ln.strip()) < 80
                      and not PRICE_RE.search(ln)][:20]
        except Exception:
            pass

    def _price_num(s: str) -> float | None:
        m = PRICE_RE.search(s) or re.search(r"\d[\d\s\u00a0]*", s)
        if not m:
            return None
        digits = re.sub(r"[^\d]", "", m.group(1))
        return float(digits) if digits else None

    # Связываем название и цену по порядку — лучшее, что можно
    # сделать без знания конкретной вёрстки сайта
    for i in range(max(len(titles), len(prices_raw))):
        product = {}
        if i < len(titles):
            product["title"] = titles[i]
        if i < len(prices_raw):
            product["price_raw"] = prices_raw[i]
            product["price"] = _price_num(prices_raw[i])
        if product:
            results["products"].append(product)

    results["counts"] = {"titles": len(titles), "prices": len(prices_raw)}
    try:
        results["page_title"] = driver.title
    except Exception:
        results["page_title"] = ""
    return results


def parse_competitors(urls: list[str] | None = None) -> list[dict]:
    """Проходит по списку URL, собирает данные и дописывает в историю.
    Возвращает только записи ТЕКУЩЕГО прогона."""
    if urls is None:
        urls = COMPETITOR_URLS

    data_path = _ensure_data_dir()
    history = _load_history(data_path)

    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument(f"--user-agent={UA}")
    options.add_argument("--window-size=1400,900")

    new_results: list[dict] = []
    with webdriver.Chrome(options=options) as driver:
        for url in urls:
            try:
                result = _parse_page(driver, url)
            except Exception as exc:
                result = {
                    "url": url,
                    "captured_at": datetime.now(timezone.utc).isoformat(),
                    "error": str(exc)[:300],
                }
            new_results.append(result)
            history.append(result)

    _save_history(data_path, history)
    return new_results
