import json
import os
import threading
from typing import Any

USER_METRICS_PATH = os.path.join(os.path.dirname(__file__), "user_metrics.json")
_lock = threading.Lock()   # FastAPI обрабатывает запросы конкурентно

_DEFAULTS = {
    "min_value": 0.0,
    "max_sanity": 10**12,
    "unit": "млн",
}


def load_user_metrics() -> dict[str, dict[str, Any]]:
    if os.path.exists(USER_METRICS_PATH):
        try:
            with open(USER_METRICS_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_user_metrics(metrics: dict[str, dict[str, Any]]) -> None:
    with _lock:
        with open(USER_METRICS_PATH, "w", encoding="utf-8") as f:
            json.dump(metrics, f, ensure_ascii=False, indent=2)


def merge_user_metrics(METRIC_DEFS: dict, LABEL_ALIASES: dict) -> int:
    """Мержит пользовательские метрики в общие реестры. Возвращает число добавленных."""
    added = 0
    for key, m in load_user_metrics().items():
        if key not in METRIC_DEFS:
            added += 1
        METRIC_DEFS[key] = {
            "title": m["title"],
            "expected_scale": None,  # эталона нет — работает режим «без эталона»
            "min_value": m.get("min_value", _DEFAULTS["min_value"]),
            "max_sanity": m.get("max_sanity", _DEFAULTS["max_sanity"]),
            "unit": m.get("unit", _DEFAULTS["unit"]),
            "user_defined": True,    # пометка, чтобы отличать от встроенных
        }
        LABEL_ALIASES[key] = [a.lower().strip() for a in m["aliases"] if a.strip()]
    return added
