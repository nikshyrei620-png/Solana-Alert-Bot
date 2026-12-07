# Version 7 (Multi-language & Current Price)
import asyncio
import os
import aiohttp
import aiosqlite
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from loguru import logger

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    logger.error("BOT_TOKEN не найден!")
    exit(1)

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

class AlertState(StatesGroup):
    waiting_for_currency = State()
    waiting_for_coin = State()
    waiting_for_price = State()

# --- СЛОВАРИ ДЛЯ ПЕРЕВОДА ---
TEXTS = {
    "ru": {
        "welcome": "👋 Привет! Я слежу за криптовалютой на Solana.\nВыбери действие:",
        "btn_add": "➕ Добавить алерт",
        "btn_list": "📋 Мои алерты",
        "btn_price": "💵 Текущая цена",
        "btn_lang": "🌐 Сменить язык",
        "choose_lang": "Выбери язык / Choose language:",
        "lang_set": "🇷🇺 Язык изменен на Русский!",
        "choose_curr": "Выбери валюту для алерта:",
        "curr_usd": "🇺🇸 В долларах ($)",
        "curr_eur": "🇪🇺 В евро (€)",
        "enter_coin": "Теперь введи тикер монеты (например: SOL, JUP, BONK, WIF):",
        "coin_not_found": "❌ Монета не найдена. Попробуй: SOL, JUP, BONK, WIF",
        "enter_price": "Введи целевую цену для {coin} в {symbol} (например: 150.5):",
        "invalid_price": "❌ Ошибка. Введи просто число (например: 150.5):",
        "alert_created": "✅ Алерт создан!\nЯ пришлю сообщение, когда {coin} достигнет {symbol}{price}",
        "alert_triggered": "🔔 **{coin}** достиг цели!\nТекущая цена: {symbol}{current_price:.4f}\nТвоя цель: {symbol}{target:.4f}",
        "my_alerts_empty": "У тебя пока нет активных алертов.",
        "my_alerts": "📋 Твои алерты:\n\n",
        "price_title": "💵 Текущие цены на Solana:",
        "price_error": "Не удалось получить цены. Попробуй позже."
    },
    "en": {
        "welcome": "👋 Hello! I track Solana cryptocurrencies.\nChoose an action:",
        "btn_add": "➕ Add Alert",
        "btn_list": "📋 My Alerts",
        "btn_price": "💵 Current Price",
        "btn_lang": "🌐 Change Language",
        "choose_lang": "Choose language / Выбери язык:",
        "lang_set": "🇬🇧 Language changed to English!",
        "choose_curr": "Choose currency for the alert:",
        "curr_usd": "🇺🇸 In dollars ($)",
        "curr_eur": "🇪🇺 In euros (€)",
        "enter_coin": "Now enter the coin ticker (e.g.: SOL, JUP, BONK, WIF):",
        "coin_not_found": "❌ Coin not found. Try: SOL, JUP, BONK, WIF",
        "enter_price": "Enter target price for {coin} in {symbol} (e.g.: 150.5):",
        "invalid_price": "❌ Error. Enter just a number (e.g.: 150.5):",
        "alert_created": "✅ Alert created!\nI will message you when {coin} reaches {symbol}{price}",
        "alert_triggered": "🔔 **{coin}** reached the target!\nCurrent price: {symbol}{current_price:.4f}\nYour target: {symbol}{target:.4f}",
        "my_alerts_empty": "You have no active alerts yet.",
        "my_alerts": "📋 Your alerts:\n\n",
        "price_title": "💵 Current Solana prices:",
        "price_error": "Failed to fetch prices. Try again later."
    }
}

# --- РАБОТА С БАЗОЙ ДАННЫХ ---
async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DROP TABLE IF EXISTS alerts") # Пересоздаем для новой версии
        await db.execute("""
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                coin TEXT,
                target_price REAL,
                currency TEXT,
                last_triggered TEXT
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                lang TEXT DEFAULT 'ru'
            )
        """)
        await db.commit()

async def get_user_lang(user_id: int) -> str:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT lang FROM users WHERE user_id = ?", (user_id,)) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else "ru"

async def set_user_lang(user_id: int, lang: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO users (user_id, lang) VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET lang = ?", (user_id, lang, lang))
        await db.commit()

# --- API ---
async def get_eur_rate():
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get("https://open.er-api.com/v6/latest/USD") as r:
                data = await r.json()
                return float(data["rates"]["EUR"])
    except:
        return 0.92

async def fetch_prices():
    mints = list(TOKENS.values())
    prices = {}
    try:
        async with aiohttp.ClientSession() as session:
            url = f"https://api.jup.ag/price/v3?ids={','.join(mints)}"
            async with session.get(url) as r:
                data = await r.json()
                for ticker, mint in TOKENS.items():
                    if mint in data:
                        prices[ticker] = float(data[mint]["usdPrice"])
    except Exception as e:
        logger.error(f"API error: {e}")
    return prices

async def check_prices():
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, user_id, coin, target_price, currency, last_triggered FROM alerts") as cursor:
            alerts = await cursor.fetchall()
        if not alerts: return

        prices_usd = await fetch_prices()
        eur_rate = await get_eur_rate()
        now = datetime.utcnow()

        for alert_id, user_id, coin, target, currency, last_trig in alerts:
            price_usd = prices_usd.get(coin)
            if not price_usd: continue
            
            current_price = price_usd if currency == "USD" else price_usd * eur_rate
            symbol = "$" if currency == "USD" else "€"

            if current_price >= target:
                if last_trig and (now - datetime.fromisoformat(last_trig)) < timedelta(hours=1): continue
                
                lang = await get_user_lang(user_id)
                text = TEXTS[lang]["alert_triggered"].format(
                    coin=coin, symbol=symbol, current_price=current_price, target=target
                )
                try:
                    await bot.send_message(user_id, text, parse_mode="Markdown")
                    await db.execute("UPDATE alerts SET last_triggered = ? WHERE id = ?", (now.isoformat(), alert_id))
                    await db.commit()
                except Exception as e:
                    logger.error(f"Send error: {e}")

# --- ХЭНДЛЕРЫ ---
async def get_main_kb(lang: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["btn_add"], callback_data="add_alert")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_list"], callback_data="list_alerts")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_price"], callback_data="current_price")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_lang"], callback_data="change_lang")]
    ])

@dp.message(CommandStart())
async def start_cmd(message: types.Message):
    lang = await get_user_lang(message.from_user.id)
    # При первом запуске сразу предложим выбрать язык
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT 1 FROM users WHERE user_id = ?", (message.from_user.id,)) as cur:
            if not await cur.fetchone():
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="setlang_ru"), InlineKeyboardButton(text="🇬🇧 English", callback_data="setlang_en")]
                ])
                await message.answer(TEXTS["ru"]["choose_lang"], reply_markup=kb)
                return

    await message.answer(TEXTS[lang]["welcome"], reply_markup=await get_main_kb(lang))

@dp.callback_query(F.data.startswith("setlang_"))
async def process_setlang(callback: CallbackQuery):
    lang = callback.data.split("_")[1]
    await set_user_lang(callback.from_user.id, lang)
    await callback.message.answer(TEXTS[lang]["lang_set"], reply_markup=await get_main_kb(lang))
    await callback.answer()

@dp.callback_query(F.data == "change_lang")
async def change_lang(callback: CallbackQuery):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="setlang_ru"), InlineKeyboardButton(text="🇬🇧 English", callback_data="setlang_en")]
    ])
    await callback.message.answer(TEXTS["ru"]["choose_lang"], reply_markup=kb)
    await callback.answer()

@dp.callback_query(F.data == "current_price")
async def current_price(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    prices = await fetch_prices()
    if not prices:
        await callback.message.answer(TEXTS[lang]["price_error"])
        return
    
    text = TEXTS[lang]["price_title"] + "\n\n"
    for coin, price in prices.items():
        text += f"🪙 **{coin}**: ${price:.4f}\n"
    
    await callback.message.answer(text, parse_mode="Markdown")
    await callback.answer()

@dp.callback_query(F.data == "add_alert")
async def add_alert_start(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["curr_usd"], callback_data="curr_USD")],
        [InlineKeyboardButton(text=TEXTS[lang]["curr_eur"], callback_data="curr_EUR")]
    ])
    await callback.message.answer(TEXTS[lang]["choose_curr"], reply_markup=kb)
    await state.set_state(AlertState.waiting_for_currency)
    await callback.answer()

@dp.callback_query(AlertState.waiting_for_currency, F.data.startswith("curr_"))
async def process_currency(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    currency = callback.data.split("_")[1]
    await state.update_data(currency=currency)
    await callback.message.answer(TEXTS[lang]["enter_coin"])
    await state.set_state(AlertState.waiting_for_coin)
    await callback.answer()

@dp.message(AlertState.waiting_for_coin)
async def process_coin(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    coin = message.text.upper().strip()
    if coin not in TOKENS:
        await message.answer(TEXTS[lang]["coin_not_found"])
        return
    
    await state.update_data(coin=coin)
    data = await state.get_data()
    symbol = "$" if data["currency"] == "USD" else "€"
    
    await message.answer(TEXTS[lang]["enter_price"].format(coin=coin, symbol=symbol))
    await state.set_state(AlertState.waiting_for_price)

@dp.message(AlertState.waiting_for_price)
async def process_price(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    try:
        price = float(message.text.replace(",", "."))
    except ValueError:
        await message.answer(TEXTS[lang]["invalid_price"])
        return
    
    data = await state.get_data()
    coin = data["coin"]
    currency = data["currency"]
    symbol = "$" if currency == "USD" else "€"

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO alerts (user_id, coin, target_price, currency) VALUES (?, ?, ?, ?)", (message.from_user.id, coin, price, currency))
        await db.commit()

    await message.answer(TEXTS[lang]["alert_created"].format(coin=coin, symbol=symbol, price=price))
    await state.clear()

@dp.callback_query(F.data == "list_alerts")
async def list_alerts(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT coin, target_price, currency FROM alerts WHERE user_id = ?", (callback.from_user.id,)) as cursor:
            alerts = await cursor.fetchall()

    if not alerts:
        await callback.message.answer(TEXTS[lang]["my_alerts_empty"])
    else:
        text = TEXTS[lang]["my_alerts"]
        for coin, price, curr in alerts:
            symbol = "$" if curr == "USD" else "€"
            text += f"• {coin} → {symbol}{price}\n"
        await callback.message.answer(text)
    await callback.answer()

async def main():
    logger.info("Бот запускается (Версия 7: Языки и Цены)...")
    await init_db()
    scheduler.add_job(check_prices, "interval", seconds=60)
    scheduler.start()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
