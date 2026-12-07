# Version 21 (Premium Sales Page & Custom Coin Instructions)
import asyncio
import os
import aiohttp
import aiosqlite
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart, CommandObject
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

# --- НЕ ЗАБУДЬ ЗАМЕНИТЬ НА СВОЮ ССЫЛКУ PHANTOM ---
AFFILIATE_LINK = "https://phantom.com/r/nik658" 
START_PHOTO = "https://images.unsplash.com/photo-1621416894569-0f39ed31d247?q=80&w=1000&auto=format&fit=crop"

DEFAULT_TOKENS = {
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
    waiting_for_condition = State()
    waiting_for_type = State()
    waiting_for_coin = State()
    waiting_for_value = State()

class PortfolioState(StatesGroup):
    waiting_for_coin = State()
    waiting_for_amount = State()
    waiting_for_price = State()

class PriceCheckState(StatesGroup):
    waiting_for_mint = State()

def format_price(price: float) -> str:
    if price >= 1.0: return f"{price:.2f}"
    elif price >= 0.01: return f"{price:.4f}"
    elif price >= 0.0001: return f"{price:.6f}"
    else: return f"{price:.8f}"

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

TEXTS = {
    "ru": {
        "welcome": "👋 Привет! Я слежу за криптовалютой.\nВыбери действие:",
        "btn_add": "➕ Добавить алерт", "btn_list": "📋 Мои алерты",
        "btn_portfolio": "📁 Портфель", "btn_price": "💵 Текущая цена",
        "btn_top": "🔥 Топ за 24 часа", "btn_ref": "👥 Пригласить друга",
        "btn_stats": "📊 Статистика", "btn_lang": "🌐 Сменить язык",
        "btn_trade": "💸 Торговать в Phantom", "btn_premium": "⭐ Купить Premium",
        "choose_lang": "Выбери язык / Choose language:", "lang_set": "🇷🇺 Язык изменен на Русский!",
        "choose_curr": "Выбери валюту для алерта:", "curr_usd": "🇺🇸 В долларах ($)", "curr_eur": "🇪🇺 В евро (€)",
        "choose_cond": "Что должно произойти с ценой?", "cond_above": "📈 Цена вырастет", "cond_below": "📉 Цена упадет (Premium)",
        "cond_below_locked": "⚠️ Алерты на падение цены доступны только в Premium!",
        "choose_type": "Как задать цель?", "type_price": "💵 По цене", "type_pct": "📊 По проценту",
        "enter_coin": "Введи тикер монеты (SOL, JUP, BONK, WIF)\nИли отправь Mint-адрес (Premium):",
        "coin_not_found": "❌ Монета не найдена. Попробуй: SOL, JUP, BONK, WIF",
        "enter_price": "Введи целевую цену для {coin} в {symbol} (например: 150.5):",
        "enter_pct": "Введи процент изменения для {coin} (например: 5):",
        "invalid_num": "❌ Ошибка. Введи число:",
        "alert_created": "✅ Алерт создан!",
        "alert_above": "📈 **{coin}** вырос!\nЦена: {symbol}{current_price}\nЦель: {symbol}{target}",
        "alert_below": "📉 **{coin}** упал!\nЦена: {symbol}{current_price}\nЦель: {symbol}{target}",
        "alert_pct": "🔔 **{coin}** изменился на {pct:.2f}%!\nЦена: {symbol}{current_price}",
        "my_alerts_empty": "У тебя пока нет активных алертов.",
        "alert_deleted": "🗑 Алерт удален.",
        "price_title": "💵 Текущие цены:", "price_error": "Не удалось получить цены.",
        "choose_price_curr": "Выбери валюту для отображения цен:",
        "btn_price_custom": "🔍 Узнать цену по адресу (Premium)",
        "enter_mint_price": "Отправь мне Mint-адрес монеты (длинный код), чтобы узнать её цену:",
        "invalid_mint": "❌ Неверный формат адреса.",
        "price_not_found": "❌ Не удалось найти цену для этой монеты. Проверь адрес.",
        "top_title": "🔥 Топ движения за 24 часа:", "top_error": "Не удалось получить данные.",
        "stats_text": "📊 **Статистика:**\n👥 Юзеров: {users}\n⭐ Premium: {premium}\n📋 Алертов: {alerts}",
        
        "premium_sales_page": (
            "⭐ **Premium доступ**\n\n"
            "Всего за 50 Stars (≈ $1) ты получаешь:\n\n"
            "♾ **Безлимитные алерты** (вместо 3 штук)\n"
            "🔍 **Любые монеты** по адресу (даже те, что вышли вчера)\n"
            "⚡️ **Скорость 10 секунд** (обычные — 60 секунд)\n"
            "📉 **Алерты на падение** (лови откаты)\n"
            "🐋 **Сигналы о китах** (резкие движения цен)\n"
            "⏱ **Кулдаун 5 минут** (вместо 1 часа)\n\n"
            "👇 Жми кнопку ниже, чтобы оплатить!"
        ),
        "btn_pay_now": "💳 Оплатить 50 Stars",
        
        "premium_desc": "Premium: Безлимит, любые монеты, скорость 10 сек, алерты на падение, сигналы о китах!",
        "premium_success": "🎉 Спасибо! Premium активирован!",
        "limit_reached": "⚠️ Ты достиг лимита алертов ({limit} шт).\nКупи Premium или пригласи друга!",
        "premium_already": "✅ У тебя уже есть Premium!", "admin_granted": "👑 Ты админ!",
        "ref_text": "👥 **Твоя ссылка:**\n`{link}`\n\nДрузей: {count}\nЗа каждого +1 алерт!",
        "portfolio_title": "📁 **Твой портфель:**\n\n", "portfolio_empty": "Портфель пуст.",
        "portfolio_add": "Добавить монету", "pf_enter_coin": "Введи тикер:",
        "pf_enter_amount": "Количество:", "pf_enter_price": "Цена покупки в $:",
        "pf_added": "✅ Добавлено!",
        "pf_item": "🪙 **{coin}**: {amount} шт.\nКупил по: ${buy_price}\nСейчас: ${current_price}\nPnL: {pnl}% ({pnl_usd}$)",
        "whale_alert": "🐋 **КИТ-АЛЕРТ!**\n**{coin}** двинулась на {change}% за 15 минут!\nЦена: ${price}"
    },
    "en": {
        "welcome": "👋 Hello! I track cryptocurrencies.\nChoose an action:",
        "btn_add": "➕ Add Alert", "btn_list": "📋 My Alerts",
        "btn_portfolio": "📁 Portfolio", "btn_price": "💵 Current Price",
        "btn_top": "🔥 Top 24h", "btn_ref": "👥 Invite a friend",
        "btn_stats": "📊 Stats", "btn_lang": "🌐 Change Language",
        "btn_trade": "💸 Trade on Phantom", "btn_premium": "⭐ Buy Premium",
        "choose_lang": "Choose language / Выбери язык:", "lang_set": "🇬🇧 Language changed to English!",
        "choose_curr": "Choose currency for the alert:", "curr_usd": "🇺🇸 In dollars ($)", "curr_eur": "🇪🇺 In euros (€)",
        "choose_cond": "What should happen to the price?", "cond_above": "📈 Price goes up", "cond_below": "📉 Price goes down (Premium)",
        "cond_below_locked": "⚠️ Price drop alerts are Premium only!",
        "choose_type": "How to set the target?", "type_price": "💵 By price", "type_pct": "📊 By percent",
        "enter_coin": "Enter ticker (SOL, JUP, BONK, WIF)\nOr send Mint-address (Premium):",
        "coin_not_found": "❌ Coin not found. Try: SOL, JUP, BONK, WIF",
        "enter_price": "Enter target price for {coin} in {symbol} (e.g.: 150.5):",
        "enter_pct": "Enter percentage change for {coin} (e.g.: 5):",
        "invalid_num": "❌ Error. Enter a number:",
        "alert_created": "✅ Alert created!",
        "alert_above": "📈 **{coin}** reached target!\nPrice: {symbol}{current_price}\nTarget: {symbol}{target}",
        "alert_below": "📉 **{coin}** dropped!\nPrice: {symbol}{current_price}\nTarget: {symbol}{target}",
        "alert_pct": "🔔 **{coin}** changed by {pct:.2f}%!\nPrice: {symbol}{current_price}",
        "my_alerts_empty": "You have no active alerts yet.",
        "alert_deleted": "🗑 Alert deleted.",
        "price_title": "💵 Current prices:", "price_error": "Failed to fetch prices.",
        "choose_price_curr": "Choose currency for prices:",
        "btn_price_custom": "🔍 Check price by address (Premium)",
        "enter_mint_price": "Send me the Mint-address of the coin to check its price:",
        "invalid_mint": "❌ Invalid address format.",
        "price_not_found": "❌ Could not find price for this coin. Check the address.",
        "top_title": "🔥 Top 24h movers:", "top_error": "Failed to fetch data.",
        "stats_text": "📊 **Bot Stats:**\n👥 Users: {users}\n⭐ Premium: {premium}\n📋 Total alerts: {alerts}",
        
        "premium_sales_page": (
            "⭐ **Premium Access**\n\n"
            "For just 50 Stars you get:\n\n"
            "♾ **Unlimited alerts** (instead of 3)\n"
            "🔍 **Any coin by address** (even newly launched)\n"
            "⚡️ **10-second speed** (free is 60s)\n"
            "📉 **Price drop alerts** (catch the dips)\n"
            "🐋 **Whale signals** (big market moves)\n"
            "⏱ **5-minute cooldown** (instead of 1 hour)\n\n"
            "👇 Click below to pay!"
        ),
        "btn_pay_now": "💳 Pay 50 Stars",
        
        "premium_desc": "Premium: Unlimited, any coin, 10s checks, price drop alerts, whale signals!",
        "premium_success": "🎉 Thank you! Premium activated!",
        "limit_reached": "⚠️ Alert limit reached ({limit}).\nBuy Premium or invite a friend!",
        "premium_already": "✅ You already have Premium!", "admin_granted": "👑 You are admin!",
        "ref_text": "👥 **Your link:**\n`{link}`\n\nFriends: {count}\n+1 alert slot per friend!",
        "portfolio_title": "📁 **Your portfolio:**\n\n", "portfolio_empty": "Portfolio is empty.",
        "portfolio_add": "Add coin", "pf_enter_coin": "Enter ticker:",
        "pf_enter_amount": "Amount:", "pf_enter_price": "Buy price in $:",
        "pf_added": "✅ Added!",
        "pf_item": "🪙 **{coin}**: {amount} pcs.\nBought at: ${buy_price}\nCurrent: ${current_price}\nPnL: {pnl}% ({pnl_usd}$)",
        "whale_alert": "🐋 **WHALE ALERT!**\n**{coin}** moved {change}% in 15 mins!\nPrice: ${price}"
    }
}

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DROP TABLE IF EXISTS users")
        await db.execute("DROP TABLE IF EXISTS alerts")
        await db.execute("DROP TABLE IF EXISTS portfolio")
        
        await db.execute("""CREATE TABLE users (user_id INTEGER PRIMARY KEY, lang TEXT DEFAULT 'ru', is_premium INTEGER DEFAULT 0, referred_by INTEGER, ref_count INTEGER DEFAULT 0)""")
        await db.execute("""CREATE TABLE alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, coin TEXT, mint TEXT, condition TEXT, alert_type TEXT, target_value REAL, initial_price REAL, currency TEXT, last_triggered TEXT)""")
        await db.execute("""CREATE TABLE portfolio (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, coin TEXT, amount REAL, buy_price REAL)""")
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
    try:
        async with aiohttp.ClientSession() as session:
            for i in range(0, len(mints), 50):
                chunk = mints[i:i+50]
                url = f"https://api.jup.ag/price/v3?ids={','.join(chunk)}"
                async with session.get(url) as r:
                    data = await r.json()
                    for mint in chunk:
                        if mint in data: prices[mint] = float(data[mint]["usdPrice"])
    except Exception as e: logger.error(f"API error: {e}")
    return prices

async def process_alerts(is_premium_check: bool):
    async with aiosqlite.connect(DB_PATH) as db:
        query = """
            SELECT a.id, a.user_id, a.coin, a.mint, a.condition, a.alert_type, a.target_value, a.initial_price, a.currency, a.last_triggered 
            FROM alerts a JOIN users u ON a.user_id = u.user_id WHERE u.is_premium = ?
        """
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
            triggered = False; text = ""
            
            lang = "ru"

            if a_type == "price":
                if condition == "above" and current_price >= target: triggered = True
                elif condition == "below" and current_price <= target: triggered = True
                if triggered:
                    text = TEXTS[lang]["alert_above" if condition == "above" else "alert_below"].format(coin=coin, symbol=symbol, current_price=format_price(current_price), target=format_price(target))
            elif a_type == "percent":
                pct_change = ((current_price - init_price) / init_price) * 100
                if condition == "above" and pct_change >= target: triggered = True
                elif condition == "below" and pct_change <= -target: triggered = True
                if triggered:
                    text = TEXTS[lang]["alert_pct"].format(coin=coin, symbol=symbol, current_price=format_price(current_price), pct=pct_change)

            if triggered and (not last_trig or (now - datetime.fromisoformat(last_trig)) >= cooldown):
                try:
                    await bot.send_message(user_id, text, parse_mode="Markdown")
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
                    try: await bot.send_message(uid, text, parse_mode="Markdown")
                    except: pass
    except Exception as e: logger.error(f"Whale error: {e}")

async def get_main_kb(user_id: int, lang: str):
    buttons = [
        [InlineKeyboardButton(text=TEXTS[lang]["btn_add"], callback_data="add_alert"), InlineKeyboardButton(text=TEXTS[lang]["btn_list"], callback_data="list_alerts")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_portfolio"], callback_data="portfolio"), InlineKeyboardButton(text=TEXTS[lang]["btn_price"], callback_data="current_price")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_top"], callback_data="top_movers"), InlineKeyboardButton(text=TEXTS[lang]["btn_ref"], callback_data="referral")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_trade"], url=AFFILIATE_LINK)],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium"), InlineKeyboardButton(text=TEXTS[lang]["btn_lang"], callback_data="change_lang")]
    ]
    if user_id in ADMIN_IDS: buttons.insert(2, [InlineKeyboardButton(text=TEXTS[lang]["btn_stats"], callback_data="admin_stats")])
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
                await message.answer_photo(photo=START_PHOTO, caption=TEXTS["ru"]["choose_lang"], reply_markup=kb)
                return

    await message.answer_photo(photo=START_PHOTO, caption=TEXTS["ru"]["welcome"], reply_markup=await get_main_kb(user_id, "ru"))

@dp.callback_query(F.data == "referral")
async def show_ref(callback: CallbackQuery):
    bot_info = await bot.get_me()
    link = f"https://t.me/{bot_info.username}?start=ref_{callback.from_user.id}"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT ref_count FROM users WHERE user_id = ?", (callback.from_user.id,)) as cur:
            count = (await cur.fetchone())[0]
    await callback.message.answer(TEXTS["ru"]["ref_text"].format(link=link, count=count), parse_mode="Markdown"); await callback.answer()

@dp.callback_query(F.data == "portfolio")
async def show_portfolio(callback: CallbackQuery):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT coin, amount, buy_price FROM portfolio WHERE user_id = ?", (callback.from_user.id,)) as cur:
            items = await cur.fetchall()
    if not items:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["portfolio_add"], callback_data="pf_add")]])
        await callback.message.answer(TEXTS["ru"]["portfolio_empty"], reply_markup=kb)
    else:
        text = TEXTS["ru"]["portfolio_title"]
        mints = [DEFAULT_TOKENS[i[0]] for i in items if i[0] in DEFAULT_TOKENS]
        prices = await fetch_prices(mints)
        for coin, amount, buy_price in items:
            cur_price = prices.get(DEFAULT_TOKENS.get(coin), 0)
            pnl_usd = (cur_price - buy_price) * amount
            pnl_pct = ((cur_price - buy_price) / buy_price) * 100 if buy_price > 0 else 0
            text += TEXTS["ru"]["pf_item"].format(coin=coin, amount=amount, buy_price=buy_price, current_price=format_price(cur_price), pnl=f"{pnl_pct:.2f}", pnl_usd=f"{pnl_usd:.2f}") + "\n\n"
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["portfolio_add"], callback_data="pf_add")]])
        await callback.message.answer(text, reply_markup=kb, parse_mode="Markdown")
    await callback.answer()

@dp.callback_query(F.data == "pf_add")
async def pf_add_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer(TEXTS["ru"]["pf_enter_coin"]); await state.set_state(PortfolioState.waiting_for_coin); await callback.answer()

@dp.message(PortfolioState.waiting_for_coin)
async def pf_coin(message: types.Message, state: FSMContext):
    coin = message.text.upper().strip()
    if coin not in DEFAULT_TOKENS: await message.answer("❌ Неверный тикер"); return
    await state.update_data(coin=coin); await message.answer(TEXTS["ru"]["pf_enter_amount"]); await state.set_state(PortfolioState.waiting_for_amount)

@dp.message(PortfolioState.waiting_for_amount)
async def pf_amount(message: types.Message, state: FSMContext):
    try: amount = float(message.text.replace(",", "."))
    except: await message.answer("❌ Введи число"); return
    await state.update_data(amount=amount); await message.answer(TEXTS["ru"]["pf_enter_price"]); await state.set_state(PortfolioState.waiting_for_price)

@dp.message(PortfolioState.waiting_for_price)
async def pf_price(message: types.Message, state: FSMContext):
    try: price = float(message.text.replace(",", "."))
    except: await message.answer("❌ Введи число"); return
    data = await state.get_data()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO portfolio (user_id, coin, amount, buy_price) VALUES (?, ?, ?, ?)", (message.from_user.id, data["coin"], data["amount"], price)); await db.commit()
    await message.answer(TEXTS["ru"]["pf_added"]); await state.clear()

@dp.callback_query(F.data == "add_alert")
async def add_alert_start(callback: CallbackQuery, state: FSMContext):
    limit = await get_max_alerts(callback.from_user.id)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM alerts WHERE user_id = ?", (callback.from_user.id,)) as cur:
            if (await cur.fetchone())[0] >= limit:
                kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_premium"], callback_data="buy_premium")]])
                await callback.message.answer(TEXTS["ru"]["limit_reached"].format(limit=limit), reply_markup=kb); await callback.answer(); return

    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["curr_usd"], callback_data="curr_USD")], [InlineKeyboardButton(text=TEXTS["ru"]["curr_eur"], callback_data="curr_EUR")]])
    await callback.message.answer(TEXTS["ru"]["choose_curr"], reply_markup=kb); await state.set_state(AlertState.waiting_for_currency); await callback.answer()

@dp.callback_query(AlertState.waiting_for_currency, F.data.startswith("curr_"))
async def process_currency(callback: CallbackQuery, state: FSMContext):
    await state.update_data(currency=callback.data.split("_")[1])
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["cond_above"], callback_data="cond_above")], [InlineKeyboardButton(text=TEXTS["ru"]["cond_below"], callback_data="cond_below")]])
    await callback.message.answer(TEXTS["ru"]["choose_cond"], reply_markup=kb); await state.set_state(AlertState.waiting_for_condition); await callback.answer()

@dp.callback_query(AlertState.waiting_for_condition, F.data.startswith("cond_"))
async def process_condition(callback: CallbackQuery, state: FSMContext):
    cond = callback.data.split("_")[1]
    
    if cond == "below" and not await is_user_premium(callback.from_user.id):
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_premium"], callback_data="buy_premium")]])
        await callback.message.answer(TEXTS["ru"]["cond_below_locked"], reply_markup=kb)
        await callback.answer()
        return

    await state.update_data(condition=cond)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["type_price"], callback_data="type_price")], [InlineKeyboardButton(text=TEXTS["ru"]["type_pct"], callback_data="type_percent")]])
    await callback.message.answer(TEXTS["ru"]["choose_type"], reply_markup=kb); await state.set_state(AlertState.waiting_for_type); await callback.answer()

@dp.callback_query(AlertState.waiting_for_type, F.data.startswith("type_"))
async def process_type(callback: CallbackQuery, state: FSMContext):
    await state.update_data(alert_type=callback.data.split("_")[1])
    await callback.message.answer(TEXTS["ru"]["enter_coin"]); await state.set_state(AlertState.waiting_for_coin); await callback.answer()

@dp.message(AlertState.waiting_for_coin)
async def process_coin(message: types.Message, state: FSMContext):
    text_input = message.text.strip()
    if text_input.upper() in DEFAULT_TOKENS:
        await state.update_data(coin=text_input.upper(), mint=DEFAULT_TOKENS[text_input.upper()])
        await ask_for_value(message, state); return
    
    if len(text_input) >= 32 and len(text_input) <= 50:
        if not await is_user_premium(message.from_user.id): await message.answer(TEXTS["ru"]["coin_not_found"]); return
        await state.update_data(coin=text_input[:6] + "...", mint=text_input)
        await message.answer(f"✅ Добавлена: `{text_input}`", parse_mode="Markdown"); await ask_for_value(message, state)
    else: await message.answer(TEXTS["ru"]["coin_not_found"])

async def ask_for_value(message: types.Message, state: FSMContext):
    data = await state.get_data()
    symbol = "$" if data["currency"] == "USD" else "€"
    if data["alert_type"] == "price": await message.answer(TEXTS["ru"]["enter_price"].format(coin=data["coin"], symbol=symbol))
    else: await message.answer(TEXTS["ru"]["enter_pct"].format(coin=data["coin"]))
    await state.set_state(AlertState.waiting_for_value)

@dp.message(AlertState.waiting_for_value)
async def process_value(message: types.Message, state: FSMContext):
    try: val = float(message.text.replace(",", "."))
    except: await message.answer(TEXTS["ru"]["invalid_num"]); return
    
    data = await state.get_data()
    init_price = 0
    if data["alert_type"] == "percent":
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f"https://api.jup.ag/price/v3?ids={data['mint']}") as r:
                    init_price = float((await r.json())[data["mint"]]["usdPrice"])
        except: await message.answer(TEXTS["ru"]["price_error"]); return

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO alerts (user_id, coin, mint, condition, alert_type, target_value, initial_price, currency) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", 
                         (message.from_user.id, data["coin"], data["mint"], data["condition"], data["alert_type"], val, init_price, data["currency"]))
        await db.commit()
    await message.answer(TEXTS["ru"]["alert_created"]); await state.clear()

@dp.callback_query(F.data == "list_alerts")
async def list_alerts(callback: CallbackQuery):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, coin, condition, alert_type, target_value, currency FROM alerts WHERE user_id = ?", (callback.from_user.id,)) as cursor:
            alerts = await cursor.fetchall()
    if not alerts: await callback.message.answer(TEXTS["ru"]["my_alerts_empty"])
    else:
        for a_id, coin, cond, a_type, val, curr in alerts:
            icon = "📈" if cond == "above" else "📉"
            unit = "%" if a_type == "percent" else ("$" if curr == "USD" else "€")
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Удалить", callback_data=f"del_{a_id}")]])
            await callback.message.answer(f"{icon} **{coin}** → {val}{unit}", reply_markup=kb, parse_mode="Markdown")
    await callback.answer()

@dp.callback_query(F.data.startswith("del_"))
async def delete_alert(callback: CallbackQuery):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM alerts WHERE id = ? AND user_id = ?", (int(callback.data.split("_")[1]), callback.from_user.id)); await db.commit()
    await callback.message.edit_text(TEXTS["ru"]["alert_deleted"]); await callback.answer()

@dp.callback_query(F.data == "buy_premium")
async def buy_premium(callback: CallbackQuery):
    if await is_user_premium(callback.from_user.id): 
        await callback.message.answer(TEXTS["ru"]["premium_already"])
        await callback.answer()
        return
        
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS["ru"]["btn_pay_now"], callback_data="pay_premium")]
    ])
    await callback.message.answer(TEXTS["ru"]["premium_sales_page"], reply_markup=kb, parse_mode="Markdown")
    await callback.answer()

@dp.callback_query(F.data == "pay_premium")
async def pay_premium(callback: CallbackQuery):
    await bot.send_invoice(
        callback.from_user.id, 
        title="Premium", 
        description=TEXTS["ru"]["premium_desc"], 
        payload="premium", 
        provider_token="", 
        currency="XTR", 
        prices=[LabeledPrice(label="Premium", amount=50)]
    )
    await callback.answer()

@dp.pre_checkout_query()
async def process_pre_checkout(pre_checkout_q: PreCheckoutQuery): await bot.answer_pre_checkout_query(pre_checkout_q.id, ok=True)

@dp.message(F.successful_payment)
async def process_successful_payment(message: Message):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET is_premium = 1 WHERE user_id = ?", (message.from_user.id,)); await db.commit()
    await message.answer(TEXTS["ru"]["premium_success"])

@dp.callback_query(F.data == "admin_stats")
async def show_stats(callback: CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS: await callback.answer("Denied"); return
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM users") as c1: u = (await c1.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM users WHERE is_premium = 1") as c2: p = (await c2.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM alerts") as c3: a = (await c3.fetchone())[0]
    await callback.message.answer(TEXTS["ru"]["stats_text"].format(users=u, premium=p, alerts=a), parse_mode="Markdown"); await callback.answer()

@dp.callback_query(F.data == "top_movers")
async def top_movers(callback: CallbackQuery):
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&category=solana-ecosystem&order=price_change_percentage_24h_desc&per_page=5") as r: data = await r.json()
        text = TEXTS["ru"]["top_title"] + "\n\n"
        for c in data: text += f"{'🟢' if c['price_change_percentage_24h']>0 else '🔴'} **{c['symbol'].upper()}**: {c['price_change_percentage_24h']:.2f}%\n"
        await callback.message.answer(text, parse_mode="Markdown")
    except: await callback.message.answer(TEXTS["ru"]["top_error"])
    await callback.answer()

@dp.callback_query(F.data == "current_price")
async def current_price_menu(callback: CallbackQuery):
    buttons = [
        [InlineKeyboardButton(text="🇺🇸 $ USD", callback_data="price_curr_USD"), InlineKeyboardButton(text="🇪🇺 € EUR", callback_data="price_curr_EUR")]
    ]
    
    if await is_user_premium(callback.from_user.id):
        buttons.append([InlineKeyboardButton(text=TEXTS["ru"]["btn_price_custom"], callback_data="price_custom")])
        
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await callback.message.answer(TEXTS["ru"]["choose_price_curr"], reply_markup=kb)
    await callback.answer()

@dp.callback_query(F.data.startswith("price_curr_"))
async def show_current_prices(callback: CallbackQuery):
    currency = callback.data.split("_")[2]
    prices = await fetch_prices(list(DEFAULT_TOKENS.values()))
    if not prices: await callback.message.answer(TEXTS["ru"]["price_error"]); return
    
    eur_rate = await get_eur_rate()
    symbol = "$" if currency == "USD" else "€"
    
    text = TEXTS["ru"]["price_title"] + "\n\n"
    for ticker, mint in DEFAULT_TOKENS.items():
        if mint in prices:
            final_price = prices[mint] if currency == "USD" else prices[mint] * eur_rate
            text += f"🪙 **{ticker}**: {symbol}{format_price(final_price)}\n"
            
    await callback.message.answer(text, parse_mode="Markdown")
    await callback.answer()

@dp.callback_query(F.data == "price_custom")
async def ask_custom_price(callback: CallbackQuery, state: FSMContext):
    if not await is_user_premium(callback.from_user.id):
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS["ru"]["btn_premium"], callback_data="buy_premium")]])
        await callback.message.answer(TEXTS["ru"]["cond_below_locked"], reply_markup=kb)
        await callback.answer()
        return
    
    instruction = (
        "🔍 **Как узнать цену любой монеты:**\n\n"
        "1. Зайди на сайт **dexscreener.com**\n"
        "2. Найди там нужную монету (например, новую мем-монету).\n"
        "3. Скопируй её длинный адрес (он начинается с букв и цифр).\n"
        "4. Отправь этот адрес мне в чат!\n\n"
        "👇 Вот пример адреса:\n"
        "`DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263`"
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌐 Открыть DexScreener", url="https://dexscreener.com/solana")]
    ])
    
    await callback.message.answer(instruction, reply_markup=kb, parse_mode="Markdown")
    await state.set_state(PriceCheckState.waiting_for_mint)
    await callback.answer()

@dp.message(PriceCheckState.waiting_for_mint)
async def process_custom_price(message: types.Message, state: FSMContext):
    mint = message.text.strip()
    if len(mint) < 32 or len(mint) > 50:
        await message.answer(TEXTS["ru"]["invalid_mint"])
        return
        
    prices = await fetch_prices([mint])
    if mint in prices:
        usd_price = prices[mint]
        eur_rate = await get_eur_rate()
        eur_price = usd_price * eur_rate
        
        text = f"🪙 Токен: `{mint[:6]}...{mint[-4:]}`\n\n"
        text += f"💵 Цена: **${format_price(usd_price)}**\n"
        text += f"💶 Цена: **€{format_price(eur_price)}**"
        
        await message.answer(text, parse_mode="Markdown")
    else:
        await message.answer(TEXTS["ru"]["price_not_found"])
        
    await state.clear()

@dp.callback_query(F.data.startswith("setlang_"))
async def process_setlang(callback: CallbackQuery):
    lang = callback.data.split("_")[1]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET lang = ? WHERE user_id = ?", (lang, callback.from_user.id)); await db.commit()
    await callback.message.answer(TEXTS[lang]["lang_set"], reply_markup=await get_main_kb(callback.from_user.id, lang)); await callback.answer()

@dp.callback_query(F.data == "change_lang")
async def change_lang(callback: CallbackQuery):
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🇷🇺 Русский", callback_data="setlang_ru"), InlineKeyboardButton(text="🇬🇧 English", callback_data="setlang_en")]])
    await callback.message.answer(TEXTS["ru"]["choose_lang"], reply_markup=kb); await callback.answer()

async def main():
    logger.info("Бот запускается (Версия 21: Продажа Премиума)...")
    await init_db()
    scheduler.add_job(check_slow, "interval", seconds=60)
    scheduler.add_job(check_fast, "interval", seconds=10)
    scheduler.add_job(check_whales, "interval", minutes=15)
    scheduler.start()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
