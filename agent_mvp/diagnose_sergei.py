# -*- coding: utf-8 -*-
"""
diagnose_sergei.py — диагностика извлечения данных Серёгой (v4.3).

Запуск (из папки agent_mvp):
  python diagnose_sergei.py "C:\\путь\\к\\папке\\с\\отчетами"
"""

import sys
from pathlib import Path

import fitz  # PyMuPDF

from main import is_interim_doc, extract_candidates, METRICS

CHECK_METRICS = ("sales", "revenue", "ebitda", "net_profit")
RAW_KEYS = {
    "sales": ("объём продаж", "объем продаж", "товарооборот"),
    "revenue": ("выручка",),
    "ebitda": ("ebitda",),
    "net_profit": ("чистая прибыль", "чистый убыток"),
}
INTERIM_NAME_KEYS = ["6 мес", "полугод", "9 мес", "3 мес", "квартал",
                     "полгода", "шесть месяцев", "три месяца"]


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    pdfs = sorted(folder.glob("*.pdf"))
    if not pdfs:
        print("PDF-файлы в папке не найдены:", folder)
        return

    for pdf in pdfs:
        doc = fitz.open(pdf)
        text = "\n".join(page.get_text() for page in doc)
        doc.close()

        name_low = pdf.name.lower()
        name_interim = any(k in name_low for k in INTERIM_NAME_KEYS)

        print("=" * 78)
        print("ФАЙЛ:", pdf.name)
        print("  interim по тексту:", is_interim_doc(text),
              "| по имени файла:", name_interim,
              "| длина текста:", len(text))

        for mk in CHECK_METRICS:
            cands = extract_candidates(text, mk)
            print("-" * 78)
            print("  [%s] %s — кандидатов: %d" % (mk, METRICS[mk]["label"], len(cands)))
            for c in cands[:6]:
                print("    стр. %s | unit=%s | значения=%s" % (
                    c["lineno"], c["unit"], c["values"][:4]))
                print("      «%s»" % c["line"][:160])
            if not cands:
                shown = 0
                for i, ln in enumerate(text.splitlines(), 1):
                    low = ln.lower()
                    if any(k in low for k in RAW_KEYS[mk]) and len(ln.strip()) >= 4:
                        print("    [сырая строка %s] %s" % (i, ln.strip()[:160]))
                        shown += 1
                        if shown >= 8:
                            break
                if shown == 0:
                    print("    (строк с ключевым словом не найдено вовсе)")

    print("=" * 78)
    print("Диагностика завершена. Пришлите вывод целиком.")


if __name__ == "__main__":
    main()
