import asyncio
import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from loguru import logger

from app.config import settings
from app.db.models import Base
from app.db.session import engine
from app.services.jupiter import JupiterClient
from app.services.price_checker import check_alerts
from app.bot.handlers import start

async def main():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    bot = Bot(settings.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.include_router(start.router)

    async with aiohttp.ClientSession() as http:
        jupiter = JupiterClient(http)
        scheduler = AsyncIOScheduler()
        scheduler.add_job(check_alerts, "interval", seconds=60, args=[bot, jupiter])
        scheduler.start()

        logger.info("Bot started")
        await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
