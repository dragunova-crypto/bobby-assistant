import sys
from pypdf import PdfReader

KEYWORDS = ["выручк", "ebitda", "объем продаж", "продажи",
            "чистая прибыль", "прибыль за период"]

def main(path: str) -> None:
    reader = PdfReader(path)
    text = "\n".join(p.extract_text() or "" for p in reader.pages)
    lines = text.splitlines()
    hits = [i for i, l in enumerate(lines)
            if any(k in l.lower().replace("ё", "е") for k in KEYWORDS)]
    print(f"{path}: строк {len(lines)}, совпадений {len(hits)} (показаны первые 40)")
    for i in hits[:40]:
        print(f"--- строка {i} ---")
        for j in range(max(0, i - 1), min(len(lines), i + 4)):
            print(f"{j}: {lines[j]}")

if __name__ == "__main__":
    main(sys.argv[1])
