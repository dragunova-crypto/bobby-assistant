import sys
from pypdf import PdfReader

KEYWORDS = ["ebitda", "аморт", "операционная прибыль",
            "прибыль от операционной деятельности", "прибыль до налогообложения"]

def main(path):
    reader = PdfReader(path)
    pages = []
    for n, p in enumerate(reader.pages):
        try:
            pages.append(p.extract_text() or "")
        except Exception as e:
            print(f"[страница {n + 1}] не читается: {e}")
            pages.append("")
    text = "\n".join(pages)
    lines = text.splitlines()
    for i, l in enumerate(lines):
        if any(k in l.lower().replace("ё", "е") for k in KEYWORDS):
            print(f"--- строка {i} ---")
            for j in range(max(0, i - 2), min(len(lines), i + 10)):
                print(f"{j}: {lines[j]}")

if __name__ == "__main__":
    main(sys.argv[1])
