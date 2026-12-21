# Деплой сайта Боби на Render (публичная ссылка)

1. Распаковать архив в корень репозитория bobby-assistant (рядом с папкой bobby_tg).
2. git add . ; git commit -m "Веб-версия Боби: FastAPI + RAG" ; git push
3. На render.com: Sign in with GitHub → New → Web Service → выбрать репозиторий bobby-assistant.
4. Настройки:
   - Language: Python 3
   - Build Command: pip install -r requirements-web.txt
   - Start Command: uvicorn server:app --host 0.0.0.0 --port $PORT
   - Instance Type: Free
   - Variables → Add Environment Variable: GIGACHAT_API_KEY = ключ авторизации GigaChat
   - Advanced: переменная PYTHON_VERSION = 3.11.10
5. Create Web Service → ждать сборку 3-5 минут → адрес вида bobby-assistant.onrender.com
6. Проверка: /bobby/stats → hr/logistics счётчики; страница корня и /bobby.html.

Примечания:
- .env в облаке не нужен: ключ задаётся в панели Render (Environment Variables).
- Free-инстанс засыпает после ~15 минут простоя; первый запрос после сна занимает до минуты.
- JSON-память пользователей и индекс живут в контейнере: при рестарте сервиса очищаются — нормально для бесплатного тарифа.
