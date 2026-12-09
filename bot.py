# Version 38 (Fixed Button Conflict & State Reset)
import asyncio
import os
import aiohttp
import aiosqlite
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart, CommandObject, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery,
    LabeledPrice, PreCheckoutQuery, Message
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from loguru import logger

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    logger.error("BOT_TOKEN не найден!")
    exit(1)

ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()]

AFFILIATE_LINK = "https://phantom.com/r/blair05" 
START_PHOTO = "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe?q=80&w=1000&auto=format&fit=crop" 

DEFAULT_TOKENS = {
    "SOL": "So11111111111111111111111111111111111111112",
    "JUP": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
    "BTC": "3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh", 
    "ETH": "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs", 
    "TRUMP": "6p6xgHyF7AeE6TZkSmFsko444wqoP15icUSqi2jfGiPN", 
    "GRAM": "COINGECKO_GRAM", 
    "BONK": "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
    "WIF": "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm"
}

COIN_EMOJIS = {
    "SOL": "🟣", "JUP": "🪐", "BTC": "₿", "ETH": "💎",
    "TRUMP": "🇺🇸", "GRAM": "💠", "BONK": "🦴", "WIF": "🐶"
}

COINGECKO_IDS = {
    "SOL": "solana", "JUP": "jupiter-exchange-solana", "BTC": "bitcoin",
    "ETH": "ethereum", "TRUMP": "official-trump", "GRAM": "the-open-network",
    "BONK": "bonk", "WIF": "dogwifcoin"
}

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
scheduler = AsyncIOScheduler()
DB_PATH = "alerts.db"

class AlertState(StatesGroup):
    waiting_for_currency = State()
    waiting_for_condition = State()
    waiting_for_type = State()
    waiting_for_coin = State()
    waiting_for_custom_mint = State()
    waiting_for_value = State()

class PortfolioState(StatesGroup):
    waiting_for_currency = State()
    waiting_for_coin = State()
    waiting_for_custom_mint = State()
    waiting_for_amount = State()
    waiting_for_price = State()

class PriceCheckState(StatesGroup):
    waiting_for_mint = State()

def format_price(price: float) -> str:
    if price >= 1.0: return f"{price:.2f}"
    elif price >= 0.01: return f"{price:.4f}"
    elif price >= 0.0001: return f"{price:.6f}"
    else: return f"{price:.8f}"

def format_change(change: float) -> str:
    if change > 0: return f"🟢 +{change:.2f}%"
    elif change < 0: return f"🔴 {change:.2f}%"
    else: return f"⚪️ 0.00%"

async def is_user_premium(user_id: int) -> bool:
    if user_id in ADMIN_IDS: return True
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT is_premium FROM users WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
            return bool(row and row[0] == 1)

async def get_max_alerts(user_id: int) -> int:
    if await is_user_premium(user_id): return 9999
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT ref_count FROM users WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
            return 3 + (row[0] if row else 0)

async def send_styled_menu(callback: CallbackQuery, caption: str, reply_markup: InlineKeyboardMarkup):
    try: await callback.message.delete()
    except: pass
    await bot.send_photo(
        chat_id=callback.from_user.id,
        photo=START_PHOTO,
        caption=caption,
        reply_markup=reply_markup,
        parse_mode="HTML"
    )

TEXTS = {
    "ru": {
        "welcome": "👋 <b>Привет! Я твой личный крипто-помощник.</b>\n\n💠 Слежу за рынком Solana 24/7, чтобы ты не пропустил важные движения.\n\n👇 Выбери действие на клавиатуре ниже:",
        "btn_add": "➕ Алерты", "btn_list": "📋 Мои алерты",
        "btn_portfolio": "💼 Портфель", "btn_price": "💵 Цены",
        "btn_auto": "⏱ Авто-цена",
        "btn_top": "🔥 Топ 24ч", "btn_ref": "👥 Рефералка",
        "btn_stats": "📊 Статы", "btn_lang": "🌐 Язык",
        "btn_trade": "🪄 Торговать в Phantom", "btn_premium": "⭐ Premium",
        "btn_back": "⬅️ Назад", "btn_chart": "📈 График",
        
        "choose_lang": "🌐 <b>Выбери язык / Choose language:</b>", "lang_set": "🟣 Язык изменен на Русский!",
        "choose_curr": "💠 <b>Выбери валюту для алерта:</b>", "curr_usd": "🇺🇸 В долларах ($)", "curr_eur": "🇪🇺 В евро (€)",
        "choose_cond": "🔮 <b>Что должно произойти с ценой?</b>", "cond_above": "📈 Цена вырастет", "cond_below": "📉 Цена упадет (Premium)",
        "cond_below_locked": "⚠️ <b>Алерты на падение цены доступны только в Premium!</b>",
        "choose_type": "🪄 <b>Как задать цель?</b>", "type_price": "💵 По цене", "type_pct": "📊 По проценту",
        
        "choose_coin_menu": "🟣 <b>Выбери монету из списка:</b>\n\n💠 Или нажми кнопку ниже, чтобы ввести адрес вручную (Premium).",
        "btn_custom_mint": "🔗 Ввести адрес (Premium)",
        
        "enter_custom_mint": "🔗 <b>Отправь мне Mint-адрес монеты:</b>\n\n<i>Пример:</i> <code>DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263</code>",
        "invalid_mint": "❌ Неверный формат адреса.",
        
        "enter_price": "💵 <b>Введи целевую цену для {coin} в {symbol}:</b>\n\n<i>Например: 150.5</i>",
        "enter_pct": "📊 <b>Введи процент изменения для {coin}:</b>\n\n<i>Например: 5</i>",
        "invalid_num": "❌ Ошибка. Введи число:",
        "alert_created": "🟢 <b>Алерт успешно создан!</b>\n\nЖди уведомления, когда цена достигнет цели.",
        
        "alert_above": "<blockquote>📈 <b>Цель достигнута!</b></blockquote>\n🟣 Монета: <b>{coin}</b>\n━━━━━━━━━━━━━\n💵 Цена: <code>{symbol}{current_price}</code>\n🎯 Твоя цель: <code>{symbol}{target}</code>",
        "alert_below": "<blockquote>📉 <b>Цель достигнута!</b></blockquote>\n🟣 Монета: <b>{coin}</b>\n━━━━━━━━━━━━━\n💵 Цена: <code>{symbol}{current_price}</code>\n🎯 Твоя цель: <code>{symbol}{target}</code>",
        "alert_pct": "<blockquote>🔔 <b>Изменение цены!</b></blockquote>\n🟣 Монета: <b>{coin}</b>\n━━━━━━━━━━━━━\n📊 Изменение: <b>{pct:.2f}%</b>\n💵 Цена: <code>{symbol}{current_price}</code>",
        
        "my_alerts_empty": "📋 <b>У тебя пока нет активных алертов.</b>",
        "alert_deleted": "🗑 Алерт удален.",
        "price_title": "💵 <b>Рынок Solana</b>\n━━━━━━━━━━━━━", "price_error": "❌ Не удалось получить цены.",
        "choose_price_curr": "💠 <b>Выбери валюту для отображения цен:</b>",
        "btn_price_custom": "🔍 Узнать цену по адресу (Premium)",
        "price_not_found": "❌ Не удалось найти цену для этой монеты.",
        "top_title": "🔥 <b>Топ движения за 24 часа</b>\n━━━━━━━━━━━━━", "top_error": "❌ Не удалось получить данные.",
        "stats_text": "<blockquote>📊 <b>Статистика проекта</b></blockquote>\n👥 Юзеров: <code>{users}</code>\n⭐ Premium: <code>{premium}</code>\n📋 Алертов: <code>{alerts}</code>",
        "premium_sales_page": "<blockquote>⭐ <b>Premium доступ</b></blockquote>\n\nВсего за 50 Stars (≈ $1) ты получаешь:\n\n♾ <b>Безлимитные алерты</b>\n🔍 <b>Любые монеты</b> по адресу\n⚡️ <b>Скорость 10 секунд</b>\n📉 <b>Алерты на падение</b>\n🐋 <b>Сигналы о китах</b>\n⏱ <b>Безлимитные Авто-цены</b>\n\n👇 Жми кнопку ниже, чтобы оплатить!",
        "btn_pay_now": "💳 Оплатить 50 Stars",
        "premium_desc": "Premium: Безлимит, любые монеты, скорость 10 сек, алерты на падение, сигналы о китах!",
        "premium_success": "🎉 Спасибо! Premium активирован!",
        "limit_reached": "⚠️ <b>Ты достиг лимита алертов ({limit} шт).</b>\nКупи Premium или пригласи друга!",
        "premium_already": "✅ У тебя уже есть Premium!", "admin_granted": "👑 Ты админ!",
        "ref_text": "<blockquote>👥 <b>Твоя ссылка:</b></blockquote>\n<code>{link}</code>\n\nДрузей: {count}\nЗа каждого +1 алерт!",
        "portfolio_title": "💼 <b>Твой портфель:</b>\n", "portfolio_empty": "💼 <b>Портфель пуст.</b>",
        "portfolio_add": "➕ Добавить монету", 
        "pf_choose_curr": "💠 <b>Выбери валюту, в которой ты покупал монету:</b>",
        "pf_choose_coin": "🟣 <b>Выбери монету для портфеля:</b>",
        "pf_enter_amount": "🔢 <b>Введи количество (например: 10.5):</b>", 
        "pf_enter_price": "💵 <b>Введи цену покупки в {symbol} (например: 150):</b>",
        "pf_added": "🟢 <b>Монета добавлена в портфель!</b>",
        "pf_deleted": "🗑 Монета удалена из портфеля.",
        "pf_item": "📦 <b>{coin}</b>\n━━━━━━━━━━━━━\n🔹 Куплено: {amount} шт. по {symbol}{buy_price}\n🔸 Сейчас: {symbol}{current_price}\n📊 PnL: <b>{pnl}%</b> ({pnl_usd}{symbol})",
        "whale_alert": "<blockquote>🐋 <b>КИТ-АЛЕРТ!</b></blockquote>\n🪙 Монета: <b>{coin}</b>\n━━━━━━━━━━━━━\n📊 Движение: <b>{change}%</b> за 15 мин\n💵 Цена: <code>${price}</code>",
        
        "auto_price_title": "⏱ <b>Авто-цена</b>\n\nВыбери монету из списка ниже, и я буду присылать тебе её цену каждые 5 минут!",
        "auto_price_list": "⏱ <b>Твои Авто-цены:</b>\n\nНажми 🟢/🔴 чтобы включить или выключить уведомления.",
        "auto_price_created": "🟢 <b>Подписка оформлена!</b>\nЯ буду присылать цену {coin} каждые 5 минут.",
        "auto_price_msg": "<blockquote>⏱ <b>Авто-цена</b></blockquote>\n🪙 Монета: <b>{coin}</b>\n━━━━━━━━━━━━━\n💵 Цена: <code>{symbol}{price}</code>",
        "auto_price_deleted": "🗑 Авто-цена удалена.",
        "auto_price_limit": "⚠️ Бесплатно можно следить только за 1 монетой (Авто-цена).\nКупи Premium для безлимита!",
        "auto_already": "⚠️ Ты уже подписан на {coin}.",
        "auto_add_new": "➕ Добавить монету",
        "auto_paused": "🔴 Выкл",
        "auto_active": "🟢 Вкл",
        "auto_paused_msg": "⏸ Уведомления для {coin} приостановлены.",
        "auto_resumed_msg": "▶️ Уведомления для {coin} возобновлены."
    }
}

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, lang TEXT DEFAULT 'ru', is_premium INTEGER DEFAULT 0, referred_by INTEGER, ref_count INTEGER DEFAULT 0)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, coin TEXT, mint TEXT, condition TEXT, alert_type TEXT, target_value REAL, initial_price REAL, currency TEXT, last_triggered TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS portfolio (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, coin TEXT, mint TEXT, amount REAL, buy_price REAL, currency TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS auto_prices (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, coin TEXT, mint TEXT, is_active INTEGER DEFAULT 1, last_sent TEXT)""")
        
        for admin_id in ADMIN_IDS:
            await db.execute("INSERT INTO users (user_id, is_premium) VALUES (?, 1) ON CONFLICT(user_id) DO UPDATE SET is_premium = 1", (admin_id,))
        await db.commit()

async def get_eur_rate():
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get("https://open.er-api.com/v6/latest/USD") as r:
                return float((await r.json())["rates"]["EUR"])
    except: return 0.92

async def fetch_prices(mints: list) -> dict:
    prices = {}
    if not mints: return prices
    jupiter_mints = [m for m in mints if m != "COINGECKO_GRAM"]
    try:
        async with aiohttp.ClientSession() as session:
            if jupiter_mints:
                for i in range(0, len(jupiter_mints), 50):
                    chunk = jupiter_mints[i:i+50]
                    url = f"https://api.jup.ag/price/v3?ids={','.join(chunk)}"
                    async with session.get(url) as r:
                        data = await r.json()
                        for mint in chunk:
                            if mint in data: prices[mint] = float(data[mint]["usdPrice"])
            if "COINGECKO_GRAM" in mints:
                cg_url = "https://api.coingecko.com/api/v3/simple/price?ids=the-open-network&vs_currencies=usd"
                async with session.get(cg_url) as r:
                    data = await r.json()
                    if "the-open-network" in data:
                        prices["COINGECKO_GRAM"] = float(data["the-open-network"]["usd"])
    except Exception as e: logger.error(f"API error: {e}")
    return prices

async def fetch_24h_changes() -> dict:
    changes = {}
    try:
        ids = ",".join(COINGECKO_IDS.values())
        url = f"https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&ids={ids}"
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as r:
                data = await r.json()
                for item in data:
                    for ticker, cg_id in COINGECKO_IDS.items():
                        if item["id"] == cg_id:
                            changes[ticker] = item.get("price_change_percentage_24h", 0)
    except Exception as e:
        logger.error(f"24h change error: {e}")
    return changes

async def check_auto_prices():
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, user_id, coin, mint, last_sent FROM auto_prices WHERE is_active = 1") as cursor:
            subs = await cursor.fetchall()
        if not subs: return

        prices = await fetch_prices(list(set([row[3] for row in subs])))
        now = datetime.utcnow()

        for sub_id, user_id, coin, mint, last_sent in subs:
            price_usd = prices.get(mint)
            if not price_usd: continue
            
            if not last_sent or (now - datetime.fromisoformat(last_sent)) >= timedelta(minutes=5):
                text = TEXTS["ru"]["auto_price_msg"].format(coin=coin, symbol="$", price=format_price(price_usd))
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text=TEXTS["ru"]["btn_chart"], url=f"https://dexscreener.com/solana/{mint}")],
                    [InlineKeyboardButton(text="⏸ Выключить", callback_data=f"toggle_auto_{sub_id}")]
                ])
                try:
                    await bot.send_message(user_id, text, reply_markup=kb, parse_mode="HTML")
                    await db.execute("UPDATE auto_prices SET last_sent = ? WHERE id = ?", (now.isoformat(), sub_id))
                    await db.commit()
                except Exception as e:
                    logger.error(f"Auto price send error: {e}")

async def process_alerts(is_premium_check: bool):
    async with aiosqlite.connect(DB_PATH) as db:
        query = "SELECT a.id, a.user_id, a.coin, a.mint, a.condition, a.alert_type, a.target_value, a.initial_price, a.currency, a.last_triggered FROM alerts a JOIN users u ON a.user_id = u.user_id WHERE u.is_premium = ?"
        async with db.execute(query, (1 if is_premium_check else 0,)) as cursor:
            alerts = await cursor.fetchall()
        if not alerts: return

        prices_usd = await fetch_prices(list(set([row[3] for row in alerts])))
        eur_rate = await get_eur_rate()
        now = datetime.utcnow()
        cooldown = timedelta(minutes=5) if is_premium_check else timedelta(hours=1)

        for alert_id, user_id, coin, mint, condition, a_type, target, init_price, currency, last_trig in alerts:
            price_usd = prices_usd.get(mint)
            if not price_usd: continue
            current_price = price_usd if currency == "USD" else price_usd * eur_rate
            symbol = "$" if currency == "USD" else "€"
            triggered = False
            text = ""
            if a_type == "price":
                if condition == "above" and current_price >= target: triggered = True
                elif condition == "below" and current_price <= target: triggered = True
                if triggered:
                    text = TEXTS["ru"]["alert_above" if condition == "above" else "alert_below"].format(coin=coin, symbol=symbol, current_price=format_price(current_price), target=format_price(target))
            elif a_type == "percent":
                pct_change = ((current_price - init_price) / init_price) * 100
                if condition == "above" and pct_change >= target: triggered = True
                elif condition == "below" and pct_change <= -target: triggered = True
                if triggered:
                    text = TEXTS["ru"]["alert_pct"].format(coin=coin, symbol=symbol, current_price=format_price(current_price), pct=pct_change)
            
            if triggered and (not last_trig or (now - datetime.fromisoformat(last_trig)) >= cooldown):
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text=TEXTS["ru"]["btn_chart"], url=f"https://dexscreener.com/solana/{mint}")]
                ])
                try:
                    await bot.send_message(user_id, text, reply_markup=kb, parse_mode="HTML")
                    await db.execute("UPDATE alerts SET last_triggered = ? WHERE id = ?", (now.isoformat(), alert_id))
                    await db.commit()
                except: pass

async def check_fast(): await process_alerts(True)
async def check_slow(): await process_alerts(False)

async def check_whales():
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&category=solana-ecosystem&per_page=10") as r:
                data = await r.json()
        for coin in data:
            change = coin.get('price_change_percentage_1h_in_currency', 0)
            if change and abs(change) >= 5.0:
                async with aiosqlite.connect(DB_PATH) as db:
                    async with db.execute("SELECT user_id FROM users WHERE is_premium = 1") as cur:
                        users = await cur.fetchall()
                text = TEXTS["ru"]["whale_alert"].format(coin=coin['symbol'].upper(), change=f"{change:.2f}", price=format_price(coin['current_price']))
                for (uid,) in users:
                    try: await bot.send_message(uid, text, parse_mode="HTML")
                    except: pass
    except Exception as e: logger.error(f"Whale error: {e}")

async def get_main_kb(user_id: int, lang: str):
    buttons = [
        [InlineKeyboardButton(text=TEXTS[lang]["btn_add"], callback_data="add_alert"), InlineKeyboardButton(text=TEXTS[lang]["btn_list"], callback_data="list_alerts")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_price"], callback_data="current_price"), InlineKeyboardButton(text=TEXTS[lang]["btn_portfolio"], callback_data="portfolio")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_auto"], callback_data="auto_price_menu"), InlineKeyboardButton(text=TEXTS[lang]["btn_top"], callback_data="top_movers")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_trade"], url=AFFILIATE_LINK)],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium"), InlineKeyboardButton(text=TEXTS[lang]["btn_ref"], callback_data="referral")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_lang"], callback_data="change_lang")]
    ]
    if user_id in ADMIN_IDS: buttons.insert(3, [InlineKeyboardButton(text=TEXTS[lang]["btn_stats"], callback_data="admin_stats")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

@dp.message(CommandStart())
async def start_cmd(message: types.Message, command: CommandObject):
    user_id = message.from_user.id
    ref_by = None
    if command.args and command.args.startswith("ref_"):
        try: ref_by = int(command.args.split("_")[1])
        except: pass
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,)) as cur:
            if not await cur.fetchone():
                await db.execute("INSERT INTO users (user_id, referred_by) VALUES (?, ?)", (user_id, ref_by))
                if ref_by and ref_by != user_id:
                    await db.execute("UPDATE users SET ref_count = ref_count + 1 WHERE user_id = ?", (ref_by,))
                await db.commit()
                kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🇷🇺 Русский", callback_data="setlang_ru"), InlineKeyboardButton(text="🇬🇧 English", callback_data="setlang_en")]])
                await message.answer_photo(photo=START_PHOTO, caption=TEXTS["ru"]["choose_lang"], reply_markup=kb, parse_mode="HTML")
                return
    await message.answer_photo(photo=START_PHOTO, caption=TEXTS["ru"]["welcome"], reply_markup=await get_main_kb(user_id, "ru"), parse_mode="HTML")

@dp.message(Command("give_premium"))
async def give_premium(message: types.Message):
    if message.from_user.id not in ADMIN_IDS: return
    try:
        target_id = int(message.text.split()[1])
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE users SET is_premium = 1 WHERE user_id = ?", (target_id,))
            await db.commit()
        await message.answer(f"✅ Premium выдан пользователю {target_id}")
    except: await message.answer("❌ Ошибка. Используй: /give_premium 123456789")

@dp.callback_query(F.data == "main_menu")
async def back_to_main(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await send_styled_menu(callback, TEXTS["ru"]["welcome"], await get_main_kb(callback.from_user.id, "ru"))
    await callback.answer()

# --- АЛЕРТЫ ---
@dp.callback_query(F.data == "add_alert")
async def add_alert_start(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    limit = await get_max_alerts(callback.from_user.id)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM alerts WHERE user_id = ?", (callback.from_user.id,)) as cur:
            if (await cur.fetchone())[0] >= limit:
                kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_premium"], callback_data="buy_premium")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
                await send_styled_menu(callback, TEXTS["ru"]["limit_reached"].format(limit=limit), kb)
                await callback.answer(); return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["curr_usd"], callback_data="curr_USD")], [InlineKeyboardButton(text=TEXTS["ru"]["curr_eur"], callback_data="curr_EUR")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS["ru"]["choose_curr"], kb)
    await state.set_state(AlertState.waiting_for_currency); await callback.answer()

@dp.callback_query(AlertState.waiting_for_currency, F.data.startswith("curr_"))
async def process_currency(callback: CallbackQuery, state: FSMContext):
    await state.update_data(currency=callback.data.split("_")[1])
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["cond_above"], callback_data="cond_above")], [InlineKeyboardButton(text=TEXTS["ru"]["cond_below"], callback_data="cond_below")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS["ru"]["choose_cond"], kb)
    await state.set_state(AlertState.waiting_for_condition); await callback.answer()

@dp.callback_query(AlertState.waiting_for_condition, F.data.startswith("cond_"))
async def process_condition(callback: CallbackQuery, state: FSMContext):
    cond = callback.data.split("_")[1]
    if cond == "below" and not await is_user_premium(callback.from_user.id):
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_premium"], callback_data="buy_premium")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
        await send_styled_menu(callback, TEXTS["ru"]["cond_below_locked"], kb)
        await callback.answer(); return
    await state.update_data(condition=cond)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["type_price"], callback_data="type_price")], [InlineKeyboardButton(text=TEXTS["ru"]["type_pct"], callback_data="type_percent")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS["ru"]["choose_type"], kb)
    await state.set_state(AlertState.waiting_for_type); await callback.answer()

@dp.callback_query(AlertState.waiting_for_type, F.data.startswith("type_"))
async def process_type(callback: CallbackQuery, state: FSMContext):
    await state.update_data(alert_type=callback.data.split("_")[1])
    kb = get_coin_selection_kb("alert")
    await send_styled_menu(callback, TEXTS["ru"]["choose_coin_menu"], kb)
    await state.set_state(AlertState.waiting_for_coin); await callback.answer()

def get_coin_selection_kb(prefix: str):
    buttons = [
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {c}", callback_data=f"{prefix}_pick_{c}") for c in ["SOL", "JUP", "BTC", "ETH"]],
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {c}", callback_data=f"{prefix}_pick_{c}") for c in ["TRUMP", "GRAM", "BONK", "WIF"]],
        [InlineKeyboardButton(text=TEXTS["ru"]["btn_custom_mint"], callback_data=f"{prefix}_pick_custom")],
        [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

@dp.callback_query(AlertState.waiting_for_coin, F.data.startswith("alert_pick_"))
async def alert_pick_coin(callback: CallbackQuery, state: FSMContext):
    choice = callback.data.split("_")[2]
    if choice == "custom":
        if not await is_user_premium(callback.from_user.id):
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_premium"], callback_data="buy_premium")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
            await send_styled_menu(callback, TEXTS["ru"]["cond_below_locked"], kb)
            await callback.answer(); return
        try: await callback.message.delete()
        except: pass
        await callback.message.answer(TEXTS["ru"]["enter_custom_mint"], parse_mode="HTML")
        await state.set_state(AlertState.waiting_for_custom_mint)
    else:
        await state.update_data(coin=choice, mint=DEFAULT_TOKENS[choice])
        data = await state.get_data()
        symbol = "$" if data["currency"] == "USD" else "€"
        try: await callback.message.delete()
        except: pass
        if data["alert_type"] == "price":
            await callback.message.answer(TEXTS["ru"]["enter_price"].format(coin=choice, symbol=symbol), parse_mode="HTML")
        else:
            await callback.message.answer(TEXTS["ru"]["enter_pct"].format(coin=choice), parse_mode="HTML")
        await state.set_state(AlertState.waiting_for_value)
    await callback.answer()

@dp.message(AlertState.waiting_for_custom_mint)
async def process_custom_mint_alert(message: types.Message, state: FSMContext):
    mint = message.text.strip()
    if len(mint) < 32 or len(mint) > 50:
        await message.answer(TEXTS["ru"]["invalid_mint"]); return
    coin = mint[:6] + "..."
    await state.update_data(coin=coin, mint=mint)
    data = await state.get_data()
    symbol = "$" if data["currency"] == "USD" else "€"
    if data["alert_type"] == "price":
        await message.answer(TEXTS["ru"]["enter_price"].format(coin=coin, symbol=symbol), parse_mode="HTML")
    else:
        await message.answer(TEXTS["ru"]["enter_pct"].format(coin=coin), parse_mode="HTML")
    await state.set_state(AlertState.waiting_for_value)

@dp.message(AlertState.waiting_for_value)
async def process_value(message: types.Message, state: FSMContext):
    try: val = float(message.text.replace(",", "."))
    except: await message.answer(TEXTS["ru"]["invalid_num"]); return
    data = await state.get_data()
    init_price = 0
    if data["alert_type"] == "percent":
        try:
            prices = await fetch_prices([data["mint"]])
            init_price = prices.get(data["mint"], 0)
            if not init_price: raise Exception()
        except: await message.answer(TEXTS["ru"]["price_error"]); return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO alerts (user_id, coin, mint, condition, alert_type, target_value, initial_price, currency) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (message.from_user.id, data["coin"], data["mint"], data["condition"], data["alert_type"], val, init_price, data["currency"])); await db.commit()
    await message.answer(TEXTS["ru"]["alert_created"], parse_mode="HTML")
    await state.clear()

@dp.callback_query(F.data == "list_alerts")
async def list_alerts(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, coin, condition, alert_type, target_value, currency FROM alerts WHERE user_id = ?", (callback.from_user.id,)) as cursor:
            alerts = await cursor.fetchall()
    if not alerts: 
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
        try: await callback.message.delete()
        except: pass
        await callback.message.answer(TEXTS["ru"]["my_alerts_empty"], reply_markup=kb)
    else:
        try: await callback.message.delete()
        except: pass
        for a_id, coin, cond, a_type, val, curr in alerts:
            icon = "📈" if cond == "above" else "📉"
            unit = "%" if a_type == "percent" else ("$" if curr == "USD" else "€")
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Удалить", callback_data=f"del_alert_{a_id}")]]) # ИСПРАВЛЕНО: del_alert_
            await callback.message.answer(f"{icon} <b>{coin}</b> → <code>{val}{unit}</code>", reply_markup=kb, parse_mode="HTML")
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
        await callback.message.answer("Выбери действие:", reply_markup=kb)
    await callback.answer()

@dp.callback_query(F.data.startswith("del_alert_")) # ИСПРАВЛЕНО: del_alert_
async def delete_alert(callback: CallbackQuery):
    a_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM alerts WHERE id = ? AND user_id = ?", (a_id, callback.from_user.id)); await db.commit()
    try: await callback.message.delete()
    except: pass
    await callback.message.answer(TEXTS["ru"]["alert_deleted"], parse_mode="HTML"); await callback.answer()

# --- ПОРТФЕЛЬ ---
@dp.callback_query(F.data == "portfolio")
async def show_portfolio(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, coin, mint, amount, buy_price, currency FROM portfolio WHERE user_id = ?", (callback.from_user.id,)) as cur:
            items = await cur.fetchall()
    
    if not items:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["portfolio_add"], callback_data="pf_add")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
        await send_styled_menu(callback, TEXTS["ru"]["portfolio_empty"], kb)
    else:
        try: await callback.message.delete()
        except: pass
        await callback.message.answer(TEXTS["ru"]["portfolio_title"], parse_mode="HTML")
        mints = [i[2] for i in items if i[2]]
        prices_usd = await fetch_prices(mints)
        eur_rate = await get_eur_rate()
        for pf_id, coin, mint, amount, buy_price, currency in items:
            price_usd = prices_usd.get(mint, 0)
            current_price = price_usd if currency == "USD" else price_usd * eur_rate
            symbol = "$" if currency == "USD" else "€"
            pnl_usd = (current_price - buy_price) * amount
            pnl_pct = ((current_price - buy_price) / buy_price) * 100 if buy_price > 0 else 0
            text = TEXTS["ru"]["pf_item"].format(coin=coin, amount=amount, buy_price=format_price(buy_price), current_price=format_price(current_price), pnl=f"{pnl_pct:+.2f}", pnl_usd=f"{pnl_usd:+.2f}", symbol=symbol)
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Удалить", callback_data=f"del_pf_{pf_id}")]])
            await callback.message.answer(text, reply_markup=kb, parse_mode="HTML")
        kb_add = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["portfolio_add"], callback_data="pf_add")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
        await callback.message.answer("Выбери действие:", reply_markup=kb_add)
    await callback.answer()

@dp.callback_query(F.data.startswith("del_pf_"))
async def delete_portfolio_item(callback: CallbackQuery):
    pf_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM portfolio WHERE id = ? AND user_id = ?", (pf_id, callback.from_user.id)); await db.commit()
    try: await callback.message.delete()
    except: pass
    await callback.message.answer(TEXTS["ru"]["pf_deleted"], parse_mode="HTML"); await callback.answer()

@dp.callback_query(F.data == "pf_add")
async def pf_add_start(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🇺🇸 $ USD", callback_data="pf_curr_USD"), InlineKeyboardButton(text="🇪🇺 € EUR", callback_data="pf_curr_EUR")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS["ru"]["pf_choose_curr"], kb)
    await state.set_state(PortfolioState.waiting_for_currency); await callback.answer()

@dp.callback_query(PortfolioState.waiting_for_currency, F.data.startswith("pf_curr_"))
async def pf_currency(callback: CallbackQuery, state: FSMContext):
    currency = callback.data.split("_")[2]
    await state.update_data(currency=currency)
    kb = get_coin_selection_kb("pf")
    await send_styled_menu(callback, TEXTS["ru"]["pf_choose_coin"], kb)
    await state.set_state(PortfolioState.waiting_for_coin); await callback.answer()

@dp.callback_query(PortfolioState.waiting_for_coin, F.data.startswith("pf_pick_"))
async def pf_pick_coin(callback: CallbackQuery, state: FSMContext):
    choice = callback.data.split("_")[2]
    if choice == "custom":
        if not await is_user_premium(callback.from_user.id):
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_premium"], callback_data="buy_premium")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
            await send_styled_menu(callback, TEXTS["ru"]["cond_below_locked"], kb)
            await callback.answer(); return
        try: await callback.message.delete()
        except: pass
        await callback.message.answer(TEXTS["ru"]["enter_custom_mint"], parse_mode="HTML")
        await state.set_state(PortfolioState.waiting_for_custom_mint)
    else:
        await state.update_data(coin=choice, mint=DEFAULT_TOKENS[choice])
        try: await callback.message.delete()
        except: pass
        await callback.message.answer(TEXTS["ru"]["pf_enter_amount"], parse_mode="HTML")
        await state.set_state(PortfolioState.waiting_for_amount)
    await callback.answer()

@dp.message(PortfolioState.waiting_for_custom_mint)
async def process_custom_mint_pf(message: types.Message, state: FSMContext):
    mint = message.text.strip()
    if len(mint) < 32 or len(mint) > 50:
        await message.answer(TEXTS["ru"]["invalid_mint"]); return
    coin = mint[:6] + "..."
    await state.update_data(coin=coin, mint=mint)
    await message.answer(TEXTS["ru"]["pf_enter_amount"], parse_mode="HTML")
    await state.set_state(PortfolioState.waiting_for_amount)

@dp.message(PortfolioState.waiting_for_amount)
async def pf_amount(message: types.Message, state: FSMContext):
    try: amount = float(message.text.replace(",", "."))
    except: await message.answer("❌ Введи число"); return
    await state.update_data(amount=amount)
    data = await state.get_data()
    symbol = "$" if data["currency"] == "USD" else "€"
    await message.answer(TEXTS["ru"]["pf_enter_price"].format(symbol=symbol), parse_mode="HTML")
    await state.set_state(PortfolioState.waiting_for_price)

@dp.message(PortfolioState.waiting_for_price)
async def pf_price(message: types.Message, state: FSMContext):
    try: price = float(message.text.replace(",", "."))
    except: await message.answer("❌ Введи число"); return
    data = await state.get_data()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO portfolio (user_id, coin, mint, amount, buy_price, currency) VALUES (?, ?, ?, ?, ?, ?)", (message.from_user.id, data["coin"], data["mint"], data["amount"], price, data["currency"]))
        await db.commit()
    await message.answer(TEXTS["ru"]["pf_added"], parse_mode="HTML"); await state.clear()

# --- АВТО-ЦЕНА ---
@dp.callback_query(F.data == "auto_price_menu")
async def auto_price_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, coin, is_active FROM auto_prices WHERE user_id = ?", (callback.from_user.id,)) as cur:
            items = await cur.fetchall()
            
    text = TEXTS["ru"]["auto_price_list"] if items else TEXTS["ru"]["auto_price_title"]
    kb_buttons = []
    if items:
        for sub_id, coin, is_active in items:
            status = TEXTS["ru"]["auto_active"] if is_active == 1 else TEXTS["ru"]["auto_paused"]
            kb_buttons.append([
                InlineKeyboardButton(text=f"{status} {coin}", callback_data=f"toggle_auto_{sub_id}"),
                InlineKeyboardButton(text=f"❌ Удалить", callback_data=f"del_auto_{sub_id}")
            ])
    kb_buttons.append([InlineKeyboardButton(text=TEXTS["ru"]["auto_add_new"], callback_data="auto_price_add")])
    kb_buttons.append([InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]) 
    kb = InlineKeyboardMarkup(inline_keyboard=kb_buttons)
    
    await send_styled_menu(callback, text, kb)
    await callback.answer()

@dp.callback_query(F.data.startswith("toggle_auto_"))
async def toggle_auto_price(callback: CallbackQuery):
    sub_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE auto_prices SET is_active = CASE WHEN is_active = 1 THEN 0 ELSE 1 END WHERE id = ? AND user_id = ?", (sub_id, callback.from_user.id))
        async with db.execute("SELECT is_active, coin FROM auto_prices WHERE id = ? AND user_id = ?", (sub_id, callback.from_user.id)) as cur:
            row = await cur.fetchone()
        await db.commit()
    
    if row:
        is_active, coin = row
        if is_active == 0:
            await callback.answer(TEXTS["ru"]["auto_paused_msg"].format(coin=coin), show_alert=True)
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except: pass
        else:
            await callback.answer(TEXTS["ru"]["auto_resumed_msg"].format(coin=coin), show_alert=True)
    else:
        await callback.answer("Ошибка: подписка не найдена.")

@dp.callback_query(F.data == "auto_price_add")
async def auto_price_add(callback: CallbackQuery, state: FSMContext):
    kb_buttons = [
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {c}", callback_data=f"auto_pick_{c}") for c in ["SOL", "JUP", "BTC", "ETH"]],
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {c}", callback_data=f"auto_pick_{c}") for c in ["TRUMP", "GRAM", "BONK", "WIF"]],
        [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")] 
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=kb_buttons)
    await send_styled_menu(callback, "👇 <b>Выбери монету для Авто-цены:</b>", kb)
    await callback.answer()

@dp.callback_query(F.data.startswith("auto_pick_"))
async def process_auto_coin(callback: CallbackQuery):
    coin = callback.data.split("_")[2]
    mint = DEFAULT_TOKENS[coin]
    
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT 1 FROM auto_prices WHERE user_id = ? AND coin = ?", (callback.from_user.id, coin)) as cur:
            if await cur.fetchone():
                await callback.answer(TEXTS["ru"]["auto_already"].format(coin=coin), show_alert=True); return
                
        if not await is_user_premium(callback.from_user.id):
            async with db.execute("SELECT COUNT(*) FROM auto_prices WHERE user_id = ?", (callback.from_user.id,)) as cur:
                if (await cur.fetchone())[0] >= 1:
                    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_premium"], callback_data="buy_premium")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
                    await send_styled_menu(callback, TEXTS["ru"]["auto_price_limit"], kb); return

        await db.execute("INSERT INTO auto_prices (user_id, coin, mint) VALUES (?, ?, ?)", (callback.from_user.id, coin, mint))
        await db.commit()
    
    await callback.answer(TEXTS["ru"]["auto_price_created"].format(coin=coin), show_alert=True)

@dp.callback_query(F.data.startswith("del_auto_"))
async def delete_auto_price(callback: CallbackQuery):
    sub_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM auto_prices WHERE id = ? AND user_id = ?", (sub_id, callback.from_user.id))
        await db.commit()
    await callback.answer(TEXTS["ru"]["auto_price_deleted"], show_alert=True)

# --- ЦЕНЫ ---
@dp.callback_query(F.data == "current_price")
async def current_price_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    buttons = [[InlineKeyboardButton(text="🇺🇸 $ USD", callback_data="price_curr_USD"), InlineKeyboardButton(text="🇪🇺 € EUR", callback_data="price_curr_EUR")]]
    if await is_user_premium(callback.from_user.id):
        buttons.append([InlineKeyboardButton(text=TEXTS["ru"]["btn_price_custom"], callback_data="price_custom")])
    buttons.append([InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")])
    await send_styled_menu(callback, TEXTS["ru"]["choose_price_curr"], InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()

@dp.callback_query(F.data.startswith("price_curr_"))
async def show_current_prices(callback: CallbackQuery):
    currency = callback.data.split("_")[2]
    prices = await fetch_prices(list(DEFAULT_TOKENS.values()))
    changes = await fetch_24h_changes()
    if not prices: await callback.answer(TEXTS["ru"]["price_error"], show_alert=True); return
    eur_rate = await get_eur_rate()
    symbol = "$" if currency == "USD" else "€"
    
    text = TEXTS["ru"]["price_title"] + "\n<code>"
    for ticker, mint in DEFAULT_TOKENS.items():
        if mint in prices:
            final_price = prices[mint] if currency == "USD" else prices[mint] * eur_rate
            change_str = format_change(changes.get(ticker, 0))
            text += f"{COIN_EMOJIS.get(ticker, '🪙')} {ticker.ljust(5)} | {symbol}{format_price(final_price).ljust(10)} | {change_str}\n"
    text += "</code>"
    
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, text, kb)
    await callback.answer()

@dp.callback_query(F.data == "price_custom")
async def ask_custom_price(callback: CallbackQuery, state: FSMContext):
    if not await is_user_premium(callback.from_user.id):
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_premium"], callback_data="buy_premium")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
        await send_styled_menu(callback, TEXTS["ru"]["cond_below_locked"], kb); return
    try: await callback.message.delete()
    except: pass
    await callback.message.answer(TEXTS["ru"]["enter_custom_mint"], parse_mode="HTML")
    await state.set_state(PriceCheckState.waiting_for_mint); await callback.answer()

@dp.message(PriceCheckState.waiting_for_mint)
async def process_custom_price(message: types.Message, state: FSMContext):
    mint = message.text.strip()
    if len(mint) < 32 or len(mint) > 50:
        await message.answer(TEXTS["ru"]["invalid_mint"]); return
    prices = await fetch_prices([mint])
    if mint in prices:
        usd_price = prices[mint]
        eur_rate = await get_eur_rate()
        eur_price = usd_price * eur_rate
        text = f"🪙 Токен: <code>{mint[:6]}...{mint[-4:]}</code>\n\n💵 Цена: <code>${format_price(usd_price)}</code>\n💶 Цена: <code>€{format_price(eur_price)}</code>"
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_chart"], url=f"https://dexscreener.com/solana/{mint}")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
    else: await message.answer(TEXTS["ru"]["price_not_found"])
    await state.clear()

# --- ТОП 24 ЧАСА ---
@dp.callback_query(F.data == "top_movers")
async def top_movers(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&category=solana-ecosystem&order=price_change_percentage_24h_desc&per_page=5") as r: data = await r.json()
        text = TEXTS["ru"]["top_title"] + "\n\n"
        for c in data: text += f"{'🟢' if c['price_change_percentage_24h']>0 else '🔴'} <b>{c['symbol'].upper()}</b>: {c['price_change_percentage_24h']:.2f}%\n"
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
        await send_styled_menu(callback, text, kb)
    except: await callback.answer(TEXTS["ru"]["top_error"], show_alert=True)
    await callback.answer()

# --- ПРЕМИУМ ---
@dp.callback_query(F.data == "buy_premium")
async def buy_premium(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    if await is_user_premium(callback.from_user.id): 
        await callback.answer(TEXTS["ru"]["premium_already"], show_alert=True); return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_pay_now"], callback_data="pay_premium")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS["ru"]["premium_sales_page"], kb)
    await callback.answer()

@dp.callback_query(F.data == "pay_premium")
async def pay_premium(callback: CallbackQuery):
    await bot.send_invoice(callback.from_user.id, title="Premium", description=TEXTS["ru"]["premium_desc"], payload="premium", provider_token="", currency="XTR", prices=[LabeledPrice(label="Premium", amount=50)]); await callback.answer()

@dp.pre_checkout_query()
async def process_pre_checkout(pre_checkout_q: PreCheckoutQuery): await bot.answer_pre_checkout_query(pre_checkout_q.id, ok=True)

@dp.message(F.successful_payment)
async def process_successful_payment(message: Message):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET is_premium = 1 WHERE user_id = ?", (message.from_user.id,)); await db.commit()
    await message.answer(TEXTS["ru"]["premium_success"])

# --- СТАТИСТИКА ---
@dp.callback_query(F.data == "admin_stats")
async def show_stats(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    if callback.from_user.id not in ADMIN_IDS: await callback.answer("Denied", show_alert=True); return
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM users") as c1: u = (await c1.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM users WHERE is_premium = 1") as c2: p = (await c2.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM alerts") as c3: a = (await c3.fetchone())[0]
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS["ru"]["stats_text"].format(users=u, premium=p, alerts=a), kb)
    await callback.answer()

# --- РЕФЕРАЛКА ---
@dp.callback_query(F.data == "referral")
async def show_ref(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    bot_info = await bot.get_me()
    link = f"https://t.me/{bot_info.username}?start=ref_{callback.from_user.id}"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT ref_count FROM users WHERE user_id = ?", (callback.from_user.id,)) as cur:
            count = (await cur.fetchone())[0]
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS["ru"]["ref_text"].format(link=link, count=count), kb)
    await callback.answer()

# --- ЯЗЫК ---
@dp.callback_query(F.data.startswith("setlang_"))
async def process_setlang(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = callback.data.split("_")[1]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET lang = ? WHERE user_id = ?", (lang, callback.from_user.id)); await db.commit()
    await callback.answer(TEXTS[lang]["lang_set"])
    await send_styled_menu(callback, TEXTS[lang]["welcome"], await get_main_kb(callback.from_user.id, lang))

@dp.callback_query(F.data == "change_lang")
async def change_lang(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🇷🇺 Русский", callback_data="setlang_ru"), InlineKeyboardButton(text="🇬🇧 English", callback_data="setlang_en")], [InlineKeyboardButton(text=TEXTS["ru"]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS["ru"]["choose_lang"], kb)
    await callback.answer()

async def main():
    logger.info("Бот запускается (Версия 38: Исправление кнопок)...")
    await init_db()
    scheduler.add_job(check_slow, "interval", seconds=60)
    scheduler.add_job(check_fast, "interval", seconds=10)
    scheduler.add_job(check_whales, "interval", minutes=15)
    scheduler.add_job(check_auto_prices, "interval", seconds=60) 
    scheduler.start()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
