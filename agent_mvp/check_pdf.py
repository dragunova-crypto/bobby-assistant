import glob
import os
import sys

from pypdf import PdfReader

# Если пути передали — берём их, иначе ищем все PDF в Загрузках
if len(sys.argv) > 1:
    paths = sys.argv[1:]
else:
    paths = sorted(glob.glob(os.path.join(os.path.expanduser("~"), "Downloads", "*.pdf")))

if not paths:
    print("PDF в папке Загрузки не найдены")
    sys.exit()

for path in paths:
    name = os.path.basename(path)
    try:
        r = PdfReader(path)
        text = "\n".join(p.extract_text() or "" for p in r.pages)
        print(f"{name}: страниц {len(r.pages)}, символов текста {len(text)}")
        print(repr(text[:200]))
    except Exception as e:
        print(f"{name}: ОШИБКА — {e}")
    print("-" * 40)
