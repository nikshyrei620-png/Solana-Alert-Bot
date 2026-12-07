# Version 3
import asyncio
import os
import aiohttp
import aiosqlite
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from loguru import logger

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    logger.error("BOT_TOKEN не найден!")
    exit(1)

# База популярных токенов (тикер: mint-адрес)
TOKENS = {
    "SOL": "So11111111111111111111111111111111111111112",
    "JUP": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
    "BONK": "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
    "WIF": "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm"
}

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
scheduler = AsyncIOScheduler()

DB_PATH = "alerts.db"

# --- СОСТОЯНИЯ ДЛЯ ДИАЛОГА ---
class AlertState(StatesGroup):
    waiting_for_coin = State()
    waiting_for_price = State()

# --- РАБОТА С БАЗОЙ ДАННЫХ ---
async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                coin TEXT,
                target_price REAL,
                last_triggered TEXT
            )
        """)
        await db.commit()

# --- ПРОВЕРКА ЦЕН (ФОНОВАЯ ЗАДАЧА) ---
async def check_prices():
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, user_id, coin, target_price, last_triggered FROM alerts") as cursor:
            alerts = await cursor.fetchall()

        if not alerts:
            return

        # Собираем уникальные монеты для запроса
        coins_to_check = list(set([row[2] for row in alerts]))
        mints = [TOKENS[c] for c in coins_to_check if c in TOKENS]
        
        if not mints:
            return

        # Получаем цены
        prices = {}
        try:
            async with aiohttp.ClientSession() as session:
                url = f"https://api.jup.ag/price/v3?ids={','.join(mints)}"
                async with session.get(url) as r:
                    data = await r.json()
                    for coin in coins_to_check:
                        mint = TOKENS.get(coin)
                        if mint and mint in data:
                            prices[coin] = float(data[mint]["usdPrice"])
        except Exception as e:
            logger.error(f"Ошибка API: {e}")
            return

        # Проверяем алерты
        now = datetime.utcnow()
        for alert_id, user_id, coin, target, last_trig in alerts:
            current_price = prices.get(coin)
            if not current_price:
                continue

            # Если цена достигла цели
            if current_price >= target:
                # Кулдаун 1 час
                if last_trig:
                    last_time = datetime.fromisoformat(last_trig)
                    if now - last_time < timedelta(hours=1):
                        continue

                try:
                    await bot.send_message(
                        user_id, 
                        f"🔔 **{coin}** достиг цели!\nТекущая цена: ${current_price:.4f}\nТвоя цель: ${target:.4f}"
                    )
                    await db.execute("UPDATE alerts SET last_triggered = ? WHERE id = ?", (now.isoformat(), alert_id))
                    await db.commit()
                except Exception as e:
                    logger.error(f"Не удалось отправить сообщение: {e}")

# --- ХЭНДЛЕРЫ БОТА ---
@dp.message(CommandStart())
async def start_cmd(message: types.Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Добавить алерт", callback_data="add_alert")],
        [InlineKeyboardButton(text="📋 Мои алерты", callback_data="list_alerts")]
    ])
    await message.answer("👋 Привет! Я слежу за криптовалютой на Solana.\nВыбери действие:", reply_markup=kb)

@dp.callback_query(F.data == "add_alert")
async def add_alert_start(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.answer("Введи тикер монеты (например: SOL, JUP, BONK, WIF):")
    await state.set_state(AlertState.waiting_for_coin)
    await callback.answer()

@dp.message(AlertState.waiting_for_coin)
async def process_coin(message: types.Message, state: FSMContext):
    coin = message.text.upper().strip()
    if coin not in TOKENS:
        await message.answer(f"❌ Монета {coin} не найдена в базе. Попробуй: SOL, JUP, BONK, WIF")
        return
    
    await state.update_data(coin=coin)
    await message.answer(f"Введи целевую цену в долларах для {coin} (например: 150.5):")
    await state.set_state(AlertState.waiting_for_price)

@dp.message(AlertState.waiting_for_price)
async def process_price(message: types.Message, state: FSMContext):
    try:
        price = float(message.text.replace(",", "."))
    except ValueError:
        await message.answer("❌ Ошибка. Введи просто число (например: 150.5):")
        return
    
    data = await state.get_data()
    coin = data["coin"]
    user_id = message.from_user.id

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO alerts (user_id, coin, target_price) VALUES (?, ?, ?)", (user_id, coin, price))
        await db.commit()

    await message.answer(f"✅ Алерт создан!\nЯ пришлю сообщение, когда {coin} достигнет ${price}")
    await state.clear()

@dp.callback_query(F.data == "list_alerts")
async def list_alerts(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT coin, target_price FROM alerts WHERE user_id = ?", (user_id,)) as cursor:
            alerts = await cursor.fetchall()

    if not alerts:
        await callback.message.answer("У тебя пока нет активных алертов.")
    else:
        text = "📋 Твои алерты:\n\n"
        for coin, price in alerts:
            text += f"• {coin} → ${price}\n"
        await callback.message.answer(text)
    await callback.answer()

# --- ЗАПУСК ---
async def main():
    logger.info("Бот запускается...")
    await init_db()
    
    # Запускаем проверку цен каждую минуту
    scheduler.add_job(check_prices, "interval", seconds=60)
    scheduler.start()
    
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
