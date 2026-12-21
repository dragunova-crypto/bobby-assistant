import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# --- Пути ---
BASE_DIR = Path(__file__).parent          # bobby_tg: server.py, core/, html-страницы
GARY_DIR = BASE_DIR.parent                # gary_web (корень репозитория: витрина и страницы)
STUDIO_DIR = GARY_DIR / "sites" / "studio_nataly"   # витрина «AI Студия Натали»
SERGEI_DIR = GARY_DIR / "agent_mvp"       # здесь живёт main.py Серёги (анализ отчётов)

# .env: сначала переменные Серёги, затем Боби (уже найденные не перезаписываем)
load_dotenv(SERGEI_DIR / ".env", override=False)
load_dotenv(BASE_DIR / ".env", override=False)

# чтобы import core.api_bobby работал при любом способе запуска
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from gigachat import GigaChat

CA_BUNDLE_PATH = BASE_DIR / "ca_bundle.pem"

# Папка сайта «AI Студия Натали» (на ПК). На Рендере её нет — используем
# sites/studio_nataly из репозитория, затем bobby_tg (запасная заглушка).
SITE_DIR = Path(os.environ.get(
    "SITE_DIR", str(Path.home() / "sites" / "AI studio Nataly")))

# Главная страница сайта: варианты по порядку приоритета
SITE_HOME_CANDIDATES = ("index_site.html", "index.html", "index_page.html")

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.post("/chat")
async def chat(message: dict):
    text = message.get("message", "")

    payload = {
        "messages": [
            {
                "role": "system",
                "content": (
                    "Ты — Gary, цифровой помощник AI Студии Натали. "
                    "При первом сообщении пользователя коротко представься и расскажи, "
                    "чем можешь помочь: идеи, тексты, вопросы про ИИ. "
                    "Отвечай дружелюбно, живо и по-русски."
                ),
            },
            {"role": "user", "content": text},
        ]
    }

    giga_kwargs = {"credentials": os.environ["GIGACHAT_API_KEY"], "model": "GigaChat-2-Pro"}
    if CA_BUNDLE_PATH.is_file():
        giga_kwargs["ca_bundle_file"] = str(CA_BUNDLE_PATH)
    with GigaChat(**giga_kwargs) as session:
        response = session.chat(payload)

    reply = response.choices[0].message.content

    return {"reply": reply}


# --- Боби: подключаем ДО «ловца всего» ниже ---
from core.api_bobby import router as bobby_router
app.include_router(bobby_router)


# --- Старый адрес страницы Сергея ведёт на новое имя ---
@app.get("/analytics.html")
async def analytics_redirect():
    return RedirectResponse(url="/sergei.html")


# --- Корень сайта: витрина студии, затем заглушка Боби ---
@app.get("/")
async def site_root():
    for d in (SITE_DIR, STUDIO_DIR, BASE_DIR):
        for name in SITE_HOME_CANDIDATES:
            f = d / name
            if f.is_file():
                return FileResponse(f)
    # Запасной вариант — страница Боби из папки проекта
    return FileResponse(BASE_DIR / "bobby.html")


# --- Статика обычным маршрутом, без StaticFiles и его сюрпризов ---
# Ищем файл в папке сайта, в витрине студии, в bobby_tg, в корне репозитория,
# потом у Серёги (agent_mvp). Отдаём только веб-файлы — чтобы .env, .py и .pem
# не были доступны по ссылке.
WEB_EXT = {".html", ".css", ".js", ".mjs", ".png", ".jpg", ".jpeg",
           ".gif", ".svg", ".ico", ".webp", ".mp3", ".mp4", ".woff", ".woff2", ".ttf"}


def find_file(rel: str) -> Path | None:
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        return None
    if p.suffix.lower() not in WEB_EXT:
        return None
    for d in (SITE_DIR, STUDIO_DIR, BASE_DIR, GARY_DIR, SERGEI_DIR):
        full = (d / p).resolve()
        try:
            full.relative_to(d)
        except ValueError:
            continue
        if full.is_file():
            return full
    return None


# ВАЖНО: этот маршрут объявлен ДО маунта Серёги — он перехватывает всё, что похоже
# на файл. Если файл не нашёлся, запрос уходит к Серёге (например /analysis_status/...).
@app.get("/{file_path:path}")
async def static_any(file_path: str, request: Request):
    f = find_file(file_path)
    if f:
        return FileResponse(f)
    if sergei_app is not None:
        return await forward_to_sergei(request)
    return JSONResponse({"detail": "Not Found"}, status_code=404)


async def forward_to_sergei(request: Request):
    """Переправляет запрос в приложение Серёги, когда в статике ответа нет."""
    from starlette.responses import Response

    scope = dict(request.scope)
    body = await request.body()
    got_body = False

    async def receive():
        nonlocal got_body
        if not got_body:
            got_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    out = {"status": 500, "headers": [], "body": b""}

    async def send(message):
        if message["type"] == "http.response.start":
            out["status"] = message["status"]
            out["headers"] = message["headers"]
        else:
            out["body"] += message.get("body", b"")

    await sergei_app(scope, receive, send)
    headers = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in out["headers"]]
    return Response(out["body"], status_code=out["status"], headers=headers)


# --- Серёга: подключаем анализ отчётов из agent_mvp/main.py ---
# Маунт объявлен ПОСЛЕ static_any: сначала пробуем отдать файл, и только если
# файла нет — запрос попадает в приложение Серёги.
SERGEI_STATUS = "main.py не найден"
sergei_app = None
for cand in (SERGEI_DIR, BASE_DIR, GARY_DIR):
    if (cand / "main.py").is_file():
        if str(cand) not in sys.path:
            sys.path.insert(0, str(cand))  # чтобы main.py видел свои config/check_pdf и т.п.
        try:
            from main import app as sergei_app  # noqa: E211
            SERGEI_STATUS = f"подключён ({cand / 'main.py'})"
        except Exception as e:  # noqa: BLE001
            SERGEI_STATUS = f"ошибка подключения: {type(e).__name__}: {e}"
        break

if sergei_app is not None:
    app.mount("/", sergei_app)


# --- запуск сервера ---
if __name__ == "__main__":
    import uvicorn

    line = "=" * 60

    def mark(path: Path) -> str:
        return "(есть)" if path.is_file() else "(НЕ НАЙДЕН!)"

    home = None
    for d in (SITE_DIR, STUDIO_DIR, BASE_DIR):
        for name in SITE_HOME_CANDIDATES:
            f = d / name
            if f.is_file():
                home = f
                break
        if home:
            break
    print(line)
    if home:
        print(f"Сайт   : {home}  (есть)")
    else:
        print(f"Сайт   : {SITE_DIR}\\index_site.html  (НЕ НАЙДЕН!)")
        print("         ищем index_site.html / index.html / index_page.html в папке сайта")
    print(f"Гари   : chat.html    {mark(BASE_DIR / 'chat.html')}")
    print(f"Боби   : bobby.html   {mark(BASE_DIR / 'bobby.html')}")
    print(f"Сергей : sergei.html  {mark(BASE_DIR / 'sergei.html')}")
    print(f"Серёга : /analyzereports  {SERGEI_STATUS}")
    ranvik = [k for k in os.environ if "RANVIK" in k.upper()]
    print(f"Ranvik : ключ {', '.join(ranvik) if ranvik else 'НЕ найден в .env'}")
    site_html = sorted(x.name for x in SITE_DIR.glob("*.html")) if SITE_DIR.is_dir() else []
    studio_html = sorted(x.name for x in STUDIO_DIR.glob("*.html")) if STUDIO_DIR.is_dir() else []
    proj_html = sorted(x.name for x in BASE_DIR.glob("*.html"))
    print(f"HTML в папке сайта : {', '.join(site_html) if site_html else '—'}")
    print(f"HTML в studio_nataly: {', '.join(studio_html) if studio_html else '—'}")
    print(f"HTML в bobby_tg    : {', '.join(proj_html) if proj_html else '—'}")
    print("Адрес  : http://127.0.0.1:8000")
    print(line)

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
