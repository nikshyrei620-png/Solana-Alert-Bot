import asyncio
import os
import aiohttp
from aiogram import Bot, Dispatcher, types
from aiogram.filters import CommandStart
from loguru import logger

# Берем токен из переменных Railway
BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    logger.error("BOT_TOKEN не найден в переменных окружения!")
    exit(1)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# Простая функция для получения цены SOL
async def get_sol_price():
    async with aiohttp.ClientSession() as session:
        url = "https://api.jup.ag/price/v3?ids=So11111111111111111111111111111111111111112"
        async with session.get(url) as r:
            data = await r.json()
            if "So11111111111111111111111111111111111111112" in data:
                return data["So11111111111111111111111111111111111111112"]["usdPrice"]
            return None

@dp.message(CommandStart())
async def start_cmd(message: types.Message):
    await message.answer("👋 Привет! Бот запущен и работает!")

# Фоновая задача, которая каждую минуту проверяет цену
async def background_worker():
    while True:
        try:
            price = await get_sol_price()
            if price:
                logger.info(f"Текущая цена SOL: ${price}")
        except Exception as e:
            logger.error(f"Ошибка при получении цены: {e}")
        await asyncio.sleep(60)

async def main():
    logger.info("Бот запускается...")
    # Запускаем фоновую задачу и бота одновременно
    asyncio.create_task(background_worker())
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
