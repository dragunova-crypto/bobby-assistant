import asyncio
import logging
import os
from logging.handlers import RotatingFileHandler

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from dotenv import load_dotenv

from handlers import router

load_dotenv()

# --- Логирование в файл (пункт 5 из отчёта) ---
os.makedirs("logs", exist_ok=True)

logger = logging.getLogger("bot")
logger.setLevel(logging.INFO)
file_handler = RotatingFileHandler(
    "logs/bot.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
)
file_handler.setFormatter(
    logging.Formatter("%(asctime)s — %(levelname)s — %(message)s")
)
logger.addHandler(file_handler)
# Логи aiogram тоже дублируем в файл
logging.getLogger("aiogram").addHandler(file_handler)

bot = Bot(
    token=os.getenv("BOT_TOKEN"),
    default=DefaultBotProperties(parse_mode=None),
)

dp = Dispatcher()
dp.include_router(router)


async def main():
    await bot.delete_my_commands()
    while True:
        try:
            await dp.start_polling(bot)
        except Exception as e:
            logger.exception("Сбой в цикле поллинга: %s", e)
            await asyncio.sleep(5)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Бот остановлен")

