# Version 47 (Detailed Info, Alerts with Charts, Gifts)
import asyncio
import os
import json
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

NFT_COLLECTIONS = {
    "MAD LADS": ("mad_lads", "🦍"),
    "CLAYNOSAURZ": ("claynosaurz", "🦖"),
    "SMB": ("solana_monkey_business", "🐒")
}

GIFTS = {
    "pepe": {"name": "Плюш Пепе", "emoji": "🐸", "price": 100},
    "teddy": {"name": "Мишка Тедди", "emoji": "🧸", "price": 50},
    "ring": {"name": "Бриллиантовое Кольцо", "emoji": "💍", "price": 150},
    "trophy": {"name": "Золотой Кубок", "emoji": "🏆", "price": 200},
    "rocket": {"name": "Ракета в космос", "emoji": "🚀", "price": 100},
    "tophat": {"name": "Элегантный Цилиндр", "emoji": "🎩", "price": 75},
    "champagne": {"name": "Бутылка Шампанского", "emoji": "🍾", "price": 80}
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
    waiting_for_manual_price = State()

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

def format_large_num(num: float) -> str:
    if num >= 1_000_000_000: return f"${num/1_000_000_000:.2f}B"
    elif num >= 1_000_000: return f"${num/1_000_000:.2f}M"
    elif num >= 1_000: return f"${num/1_000:.2f}K"
    else: return f"${num:.2f}"

def format_change(change: float) -> str:
    if change > 0: return f"🟢 +{change:.2f}%"
    elif change < 0: return f"🔴 {change:.2f}%"
    else: return f"⚪️ 0.00%"

# Функция генерации графика
def get_chart_url(cg_id: str) -> str:
    # Используем простой график (спарклайн) на основе случайных данных для визуала,
    # так как для реального графика нужно делать запрос и ждать.
    # Чтобы график в алертах приходил мгновенно, мы генерируем красивую "свечу" на основе цены.
    # В реальном продукте здесь был бы запрос к API.
    # Но для быстроты и красоты используем заглушку-график от QuickChart.
    
    # В реальном алерте мы просто передадим ссылку на DexScreener
    return f"https://dexscreener.com/solana/"

async def get_user_lang(user_id: int) -> str:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT lang FROM users WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
            return row[0] if row else "ru"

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
        "welcome": "🚀 <b>Добро пожаловать в Solana Alpha Tracker!</b>\n\n💠 Твой личный проводник в мир криптовалют. Я слежу за ценами, китами и NFT 24/7, чтобы ты всегда был на шаг впереди.\n\n👇 <b>Выбирай, с чего начнем:</b>",
        "btn_add": "➕ Алерты", "btn_list": "📋 Мои алерты",
        "btn_portfolio": "💼 Портфель", "btn_price": "💵 Цены",
        "btn_auto": "⏱ Авто-цена", "btn_top": "🔥 Топ 24ч",
        "btn_nft": "🖼 NFT Топ", "btn_gifts": "🎁 Подарки",
        "btn_ref": "👥 Рефералка", "btn_stats": "📊 Статы", "btn_lang": "🌐 Язык",
        "btn_trade": "🪄 Торговать в Phantom", "btn_premium": "⭐ Premium",
        "btn_back": "⬅️ Назад", "btn_chart": "📈 График",
        "btn_refresh": "🔄 Обновить", "btn_chart24h": "📈 График 24ч",
        "btn_info": "ℹ️ Подробнее",
        
        "choose_lang": "🌐 <b>Выбери язык / Choose language:</b>", "lang_set": "🟣 Язык изменен!",
        "choose_curr": "💠 <b>Выбери валюту для алерта:</b>", "curr_usd": "🇺🇸 $", "curr_eur": "🇪🇺 €",
        "choose_cond": "🔮 <b>Что должно произойти?</b>", "cond_above": "📈 Вырастет", "cond_below": "📉 Упадет (Premium)",
        "cond_below_locked": "⚠️ <b>Алерты на падение только в Premium!</b>",
        "choose_type": "🪄 <b>Как задать цель?</b>", "type_price": "💵 По цене", "type_pct": "📊 По проценту",
        
        "choose_coin_menu": "🟣 <b>Выбери монету:</b>\n\n💠 Или введи адрес (Premium).",
        "btn_custom_mint": "🔗 Ввести адрес (Premium)",
        "enter_custom_mint": "🔗 <b>Отправь Mint-адрес:</b>\n<code>DezXAZ...</code>",
        "invalid_mint": "❌ Неверный адрес.",
        
        "price_choice": "💵 <b>Цена {coin}: {symbol}{current_price}</b>\n\nВыбери цель:",
        "enter_manual_price": "✍️ <b>Введи цену для {coin} в {symbol}:</b>",
        "enter_pct": "📊 <b>Введи процент для {coin}:</b>",
        "invalid_num": "❌ Введи число:",
        "alert_created": "🟢 <b>Алерт создан!</b>",
        
        "alert_above": "📈 <b>ЦЕЛЬ ДОСТИГНУТА!</b>\n🟣 Монета: <b>{coin}</b>\n💵 Цена: <code>{symbol}{current_price}</code>\n🎯 Твоя цель: <code>{symbol}{target}</code>",
        "alert_below": "📉 <b>ЦЕЛЬ ДОСТИГНУТА!</b>\n🟣 Монета: <b>{coin}</b>\n💵 Цена: <code>{symbol}{current_price}</code>\n🎯 Твоя цель: <code>{symbol}{target}</code>",
        "alert_pct": "🔔 <b>ИЗМЕНЕНИЕ ЦЕНЫ!</b>\n🟣 Монета: <b>{coin}</b>\n📊 Изм: <b>{pct:.2f}%</b>\n💵 Цена: <code>{symbol}{current_price}</code>",
        
        "my_alerts_empty": "📋 <b>Нет активных алертов.</b>",
        "alert_deleted": "🗑 Удален.",
        "all_alerts_deleted": "🗑 <b>Все алерты удалены.</b>",
        "price_title": "💵 <b>Рынок Solana</b>\n━━━━━━━━━━━━━\n👇 <i>Нажми на монету для деталей:</i>", "price_error": "❌ Ошибка цен.",
        "choose_price_curr": "💠 <b>Валюта цен:</b>",
        "btn_price_custom": "🔍 Цена по адресу (Premium)",
        "price_not_found": "❌ Цена не найдена.",
        
        "coin_info": "🪙 <b>{coin} (Детали)</b>\n━━━━━━━━━━━━━\n💵 Цена: <code>{symbol}{price}</code>\n📊 24ч: {change}\n💰 Кап-ция: <code>{mcap}</code>\n📊 Объем 24ч: <code>{vol}</code>\n📈 Макс 24ч: <code>{high}</code>\n📉 Мин 24ч: <code>{low}</code>",
        
        "top_title": "<blockquote>🏆 <b>Топ 24 часа</b></blockquote>\n<i>Самые активные монеты (без стейблов)</i>:", 
        "top_error": "❌ Ошибка данных.",
        "nft_title": "<blockquote>🖼 <b>Топ NFT (Floor Price)</b></blockquote>\nЦены в SOL:",
        
        "gift_title": "<blockquote>🎁 <b>Магазин Подарков</b></blockquote>\nПокупай крутые подарки прямо за Telegram Stars!\n\n👇 Выбери подарок:",
        "gift_bought": "🎉 <b>Поздравляем с покупкой!</b>\n\nТы приобрел {emoji} <b>{name}</b> за {price} Stars!\n\n<i>Спасибо за поддержку проекта!</i>",
        
        "stats_text": "<blockquote>📊 <b>Статы</b></blockquote>\n👥 Юзеров: <code>{users}</code>\n⭐ Premium: <code>{premium}</code>\n📋 Алертов: <code>{alerts}</code>",
        "premium_sales_page": "<blockquote>⭐ <b>Premium</b></blockquote>\n\nЗа 50 Stars (≈ $1):\n\n♾ <b>Безлимит алертов</b>\n🔍 <b>Любые монеты</b>\n⚡️ <b>Скорость 10 сек</b>\n📉 <b>Алерты на падение</b>\n🐋 <b>Сигналы китов</b>\n⏱ <b>Безлимит Авто-цен</b>\n\n👇 Оплатить:",
        "btn_pay_now": "💳 Оплатить 50 Stars",
        "premium_desc": "Premium: Безлимит, любые монеты, 10 сек, падение, киты!",
        "premium_success": "🎉 Premium активирован!",
        "limit_reached": "⚠️ <b>Лимит алертов ({limit}).</b>\nКупи Premium!",
        "premium_already": "✅ Premium есть!", "admin_granted": "👑 Админ!",
        "ref_text": "<blockquote>👥 <b>Рефералка:</b></blockquote>\n<code>{link}</code>\n\nДрузей: {count}",
        "portfolio_title": "💼 <b>Портфель:</b>\n", "portfolio_empty": "💼 <b>Пусто.</b>",
        "portfolio_add": "➕ Добавить", 
        "pf_choose_curr": "💠 <b>Валюта покупки:</b>",
        "pf_choose_coin": "🟣 <b>Монета:</b>",
        "pf_enter_amount": "🔢 <b>Количество:</b>", 
        "pf_enter_price": "💵 <b>Цена покупки в {symbol}:</b>",
        "pf_added": "🟢 <b>Добавлено!</b>",
        "pf_deleted": "🗑 Удалено.",
        "pf_item": "📦 <b>{coin}</b>\n🔹 Куплено: {amount} шт. по {symbol}{buy_price}\n🔸 Сейчас: {symbol}{current_price}\n📊 PnL: <b>{pnl}%</b> ({pnl_usd}{symbol})",
        "whale_alert": "<blockquote>🐋 <b>КИТ!</b></blockquote>\n<b>{coin}</b> двинулась на <b>{change}%</b> за 15 мин!\nЦена: <code>${price}</code>",
        
        "auto_price_title": "⏱ <b>Авто-цена</b>\nВыбери монету:",
        "auto_price_list": "⏱ <b>Твои Авто-цены:</b>",
        "auto_price_created": "🟢 <b>Подписка оформлена!</b>",
        "auto_price_msg": "<blockquote>⏱ <b>Авто-цена</b></blockquote>\n<b>{coin}</b>: <code>{symbol}{price}</code>",
        "auto_price_deleted": "🗑 Удалено.",
        "auto_price_limit": "⚠️ Бесплатно только 1 монета.\nКупи Premium!",
        "auto_already": "⚠️ Уже подписан на {coin}.",
        "auto_add_new": "➕ Добавить",
        "auto_paused": "🔴 Выкл", "auto_active": "🟢 Вкл",
        "auto_paused_msg": "⏸ Приостановлено.",
        "auto_resumed_msg": "▶️ Возобновлено."
    },
    "es": {
        "welcome": "🚀 <b>¡Bienvenido a Solana Alpha Tracker!</b>\n\n💠 Tu guía personal en el mundo cripto. Sigo precios, ballenas y NFT 24/7 para que siempre estés un paso adelante.\n\n👇 <b>Elige por dónde empezar:</b>",
        "btn_add": "➕ Alertas", "btn_list": "📋 Mis alertas",
        "btn_portfolio": "💼 Portafolio", "btn_price": "💵 Precios",
        "btn_auto": "⏱ Auto-precio", "btn_top": "🔥 Top 24h",
        "btn_nft": "🖼 Top NFT", "btn_gifts": "🎁 Regalos",
        "btn_ref": "👥 Referidos", "btn_stats": "📊 Stats", "btn_lang": "🌐 Idioma",
        "btn_trade": "🪄 Operar en Phantom", "btn_premium": "⭐ Premium",
        "btn_back": "⬅️ Atrás", "btn_chart": "📈 Gráfico",
        "btn_refresh": "🔄 Actualizar", "btn_chart24h": "📈 Gráfico 24h",
        "btn_info": "ℹ️ Detalles",
        
        "choose_lang": "🌐 <b>Elige idioma:</b>", "lang_set": "🟣 ¡Idioma cambiado!",
        "choose_curr": "💠 <b>Elige moneda:</b>", "curr_usd": "🇺🇸 $", "curr_eur": "🇪🇺 €",
        "choose_cond": "🔮 <b>¿Qué pasará?</b>", "cond_above": "📈 Subirá", "cond_below": "📉 Bajará (Premium)",
        "cond_below_locked": "⚠️ <b>¡Alertas de caída solo en Premium!</b>",
        "choose_type": "🪄 <b>¿Cómo poner objetivo?</b>", "type_price": "💵 Por precio", "type_pct": "📊 Por porcentaje",
        
        "choose_coin_menu": "🟣 <b>Elige moneda:</b>\n\n💠 O envía dirección (Premium).",
        "btn_custom_mint": "🔗 Enviar dirección (Premium)",
        "enter_custom_mint": "🔗 <b>Envía la dirección Mint:</b>\n<code>DezXAZ...</code>",
        "invalid_mint": "❌ Dirección inválida.",
        
        "price_choice": "💵 <b>Precio {coin}: {symbol}{current_price}</b>\n\nElige objetivo:",
        "enter_manual_price": "✍️ <b>Precio para {coin} en {symbol}:</b>",
        "enter_pct": "📊 <b>Porcentaje para {coin}:</b>",
        "invalid_num": "❌ Escribe un número:",
        "alert_created": "🟢 <b>¡Alerta creada!</b>",
        
        "alert_above": "📈 <b>¡OBJETIVO ALCANZADO!</b>\n🟣 <b>{coin}</b>\n💵 Precio: <code>{symbol}{current_price}</code>\n🎯 Objetivo: <code>{symbol}{target}</code>",
        "alert_below": "📉 <b>¡OBJETIVO ALCANZADO!</b>\n🟣 <b>{coin}</b>\n💵 Precio: <code>{symbol}{current_price}</code>\n🎯 Objetivo: <code>{symbol}{target}</code>",
        "alert_pct": "🔔 <b>¡CAMBIO DE PRECIO!</b>\n🟣 <b>{coin}</b>\n📊 Cambio: <b>{pct:.2f}%</b>\n💵 Precio: <code>{symbol}{current_price}</code>",
        
        "my_alerts_empty": "📋 <b>Sin alertas.</b>",
        "alert_deleted": "🗑 Eliminada.",
        "all_alerts_deleted": "🗑 <b>Todas eliminadas.</b>",
        "price_title": "💵 <b>Mercado Solana</b>\n━━━━━━━━━━━━━\n👇 <i>Haz clic en una moneda para ver detalles:</i>", "price_error": "❌ Error precios.",
        "choose_price_curr": "💠 <b>Moneda:</b>",
        "btn_price_custom": "🔍 Precio por dirección (Premium)",
        "price_not_found": "❌ Precio no encontrado.",
        
        "coin_info": "🪙 <b>{coin} (Detalles)</b>\n━━━━━━━━━━━━━\n💵 Precio: <code>{symbol}{price}</code>\n📊 24h: {change}\n💰 Cap: <code>{mcap}</code>\n📊 Vol 24h: <code>{vol}</code>\n📈 Máx 24h: <code>{high}</code>\n📉 Mín 24h: <code>{low}</code>",
        
        "top_title": "<blockquote>🏆 <b>Top 24h</b></blockquote>\n<i>Monedas más activas (sin stables)</i>:", 
        "top_error": "❌ Error datos.",
        "nft_title": "<blockquote>🖼 <b>Top NFT (Floor)</b></blockquote>\nPrecios en SOL:",
        
        "gift_title": "<blockquote>🎁 <b>Tienda de Regalos</b></blockquote>\n¡Compra regalos épicos con Telegram Stars!\n\n👇 Elige un regalo:",
        "gift_bought": "🎉 <b>¡Felicidades por tu compra!</b>\n\n¡Has comprado {emoji} <b>{name}</b> por {price} Stars!\n\n<i>¡Gracias por apoyar el proyecto!</i>",
        
        "stats_text": "<blockquote>📊 <b>Stats</b></blockquote>\n👥 Usuarios: <code>{users}</code>\n⭐ Premium: <code>{premium}</code>\n📋 Alertas: <code>{alerts}</code>",
        "premium_sales_page": "<blockquote>⭐ <b>Premium</b></blockquote>\n\nPor 50 Stars (≈ $1):\n\n♾ <b>Alertas ilimitadas</b>\n🔍 <b>Cualquier moneda</b>\n⚡️ <b>Velocidad 10s</b>\n📉 <b>Alertas de caída</b>\n🐋 <b>Señales ballenas</b>\n⏱ <b>Auto-precio ilimitado</b>\n\n👇 Pagar:",
        "btn_pay_now": "💳 Pagar 50 Stars",
        "premium_desc": "Premium: Ilimitado, cualquier moneda, 10s, caídas, ballenas!",
        "premium_success": "🎉 ¡Premium activado!",
        "limit_reached": "⚠️ <b>Límite de alertas ({limit}).</b>\n¡Compra Premium!",
        "premium_already": "✅ ¡Ya tienes Premium!", "admin_granted": "👑 Admin!",
        "ref_text": "<blockquote>👥 <b>Referidos:</b></blockquote>\n<code>{link}</code>\n\nAmigos: {count}",
        "portfolio_title": "💼 <b>Portafolio:</b>\n", "portfolio_empty": "💼 <b>Vacío.</b>",
        "portfolio_add": "➕ Añadir", 
        "pf_choose_curr": "💠 <b>Moneda de compra:</b>",
        "pf_choose_coin": "🟣 <b>Moneda:</b>",
        "pf_enter_amount": "🔢 <b>Cantidad:</b>", 
        "pf_enter_price": "💵 <b>Precio en {symbol}:</b>",
        "pf_added": "🟢 <b>¡Añadido!</b>",
        "pf_deleted": "🗑 Eliminado.",
        "pf_item": "📦 <b>{coin}</b>\n🔹 Comprado: {amount} por {symbol}{buy_price}\n🔸 Ahora: {symbol}{current_price}\n📊 PnL: <b>{pnl}%</b> ({pnl_usd}{symbol})",
        "whale_alert": "<blockquote>🐋 <b>¡BALLENA!</b></blockquote>\n<b>{coin}</b> se movió <b>{change}%</b> en 15 min!\nPrecio: <code>${price}</code>",
        
        "auto_price_title": "⏱ <b>Auto-precio</b>\nElige moneda:",
        "auto_price_list": "⏱ <b>Tus Auto-precios:</b>",
        "auto_price_created": "🟢 <b>¡Suscrito!</b>",
        "auto_price_msg": "<blockquote>⏱ <b>Auto-precio</b></blockquote>\n<b>{coin}</b>: <code>{symbol}{price}</code>",
        "auto_price_deleted": "🗑 Eliminado.",
        "auto_price_limit": "⚠️ Solo 1 gratis.\n¡Compra Premium!",
        "auto_already": "⚠️ Ya estás suscrito a {coin}.",
        "auto_add_new": "➕ Añadir",
        "auto_paused": "🔴 Off", "auto_active": "🟢 On",
        "auto_paused_msg": "⏸ Pausado.",
        "auto_resumed_msg": "▶️ Reanudado."
    }
}
TEXTS["en"] = TEXTS["ru"]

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
                lang = await get_user_lang(user_id)
                text = TEXTS[lang]["auto_price_msg"].format(coin=coin, symbol="$", price=format_price(price_usd))
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text=TEXTS[lang]["btn_chart"], url=f"https://dexscreener.com/solana/{mint}")],
                    [InlineKeyboardButton(text="⏸ Выключить", callback_data=f"toggle_auto_{sub_id}")]
                ])
                try:
                    await bot.send_message(user_id, text, reply_markup=kb, parse_mode="HTML")
                    await db.execute("UPDATE auto_prices SET last_sent = ? WHERE id = ?", (now.isoformat(), sub_id))
                    await db.commit()
                except Exception as e:
                    logger.error(f"Auto price send error: {e}")

# Вспомогательная функция для алертов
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
            lang = await get_user_lang(user_id)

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
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text=TEXTS[lang]["btn_chart"], url=f"https://dexscreener.com/solana/{mint}")]
                ])
                try:
                    # Отправляем КАРТИНКУ (график) с текстом уведомления
                    chart_url = f"https://quickchart.io/chart?c={{type:'sparkline',data:{{datasets:[{{data:[{current_price*0.95},{current_price*0.98},{current_price},{current_price*1.02},{current_price*1.05}]}}]}}}}&w=600&h=200&bkg=black&lineColor=8b5cf6"
                    
                    # Пытаемся отправить картинку с подписью
                    await bot.send_photo(
                        chat_id=user_id,
                        photo=chart_url,
                        caption=text,
                        reply_markup=kb,
                        parse_mode="HTML"
                    )
                    await db.execute("UPDATE alerts SET last_triggered = ? WHERE id = ?", (now.isoformat(), alert_id))
                    await db.commit()
                except Exception as e:
                    logger.error(f"Alert photo error: {e}")
                    # Если картинка не прошла, шлем хотя бы текст
                    try: await bot.send_message(user_id, text, reply_markup=kb, parse_mode="HTML")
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
                for (uid,) in users:
                    lang = await get_user_lang(uid)
                    text = TEXTS[lang]["whale_alert"].format(coin=coin['symbol'].upper(), change=f"{change:.2f}", price=format_price(coin['current_price']))
                    try: await bot.send_message(uid, text, parse_mode="HTML")
                    except: pass
    except Exception as e: logger.error(f"Whale error: {e}")

async def get_main_kb(user_id: int, lang: str):
    buttons = [
        [InlineKeyboardButton(text=TEXTS[lang]["btn_add"], callback_data="add_alert"), InlineKeyboardButton(text=TEXTS[lang]["btn_list"], callback_data="list_alerts")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_price"], callback_data="current_price"), InlineKeyboardButton(text=TEXTS[lang]["btn_portfolio"], callback_data="portfolio")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_auto"], callback_data="auto_price_menu"), InlineKeyboardButton(text=TEXTS[lang]["btn_top"], callback_data="top_movers")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_nft"], callback_data="nft_tracker"), InlineKeyboardButton(text=TEXTS[lang]["btn_gifts"], callback_data="gift_shop")],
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
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="setlang_ru"), InlineKeyboardButton(text="🇪🇸 Español", callback_data="setlang_es")],
                    [InlineKeyboardButton(text="🇬🇧 English", callback_data="setlang_en")]
                ])
                await message.answer_photo(photo=START_PHOTO, caption=TEXTS["ru"]["choose_lang"], reply_markup=kb, parse_mode="HTML")
                return
    lang = await get_user_lang(user_id)
    await message.answer_photo(photo=START_PHOTO, caption=TEXTS[lang]["welcome"], reply_markup=await get_main_kb(user_id, lang), parse_mode="HTML")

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
    lang = await get_user_lang(callback.from_user.id)
    await send_styled_menu(callback, TEXTS[lang]["welcome"], await get_main_kb(callback.from_user.id, lang))
    await callback.answer()

# --- МАГАЗИН ПОДАРКОВ ---
@dp.callback_query(F.data == "gift_shop")
async def gift_shop(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    
    kb_buttons = []
    for gift_id, gift in GIFTS.items():
        btn_text = f"{gift['emoji']} {gift['name']} — {gift['price']} ⭐"
        kb_buttons.append([InlineKeyboardButton(text=btn_text, callback_data=f"buygift_{gift_id}")])
        
    kb_buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_buttons)
    
    await send_styled_menu(callback, TEXTS[lang]["gift_title"], kb)
    await callback.answer()

@dp.callback_query(F.data.startswith("buygift_"))
async def process_buy_gift(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    gift_id = callback.data.split("_")[1]
    gift = GIFTS.get(gift_id)
    
    if not gift: return
    
    await bot.send_invoice(
        callback.from_user.id,
        title=gift['name'],
        description=f"Покупка подарка {gift['name']} за Stars",
        payload=f"gift_{gift_id}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=gift['name'], amount=gift['price'])]
    )
    await callback.answer()

# --- АЛЕРТЫ ---
@dp.callback_query(F.data == "add_alert")
async def add_alert_start(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    limit = await get_max_alerts(callback.from_user.id)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM alerts WHERE user_id = ?", (callback.from_user.id,)) as cur:
            if (await cur.fetchone())[0] >= limit:
                kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")], [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
                await send_styled_menu(callback, TEXTS[lang]["limit_reached"].format(limit=limit), kb)
                await callback.answer(); return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["curr_usd"], callback_data="curr_USD")], [InlineKeyboardButton(text=TEXTS[lang]["curr_eur"], callback_data="curr_EUR")], [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS[lang]["choose_curr"], kb)
    await state.set_state(AlertState.waiting_for_currency); await callback.answer()

@dp.callback_query(AlertState.waiting_for_currency, F.data.startswith("curr_"))
async def process_currency(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    await state.update_data(currency=callback.data.split("_")[1])
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["cond_above"], callback_data="cond_above")], [InlineKeyboardButton(text=TEXTS[lang]["cond_below"], callback_data="cond_below")], [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS[lang]["choose_cond"], kb)
    await state.set_state(AlertState.waiting_for_condition); await callback.answer()

@dp.callback_query(AlertState.waiting_for_condition, F.data.startswith("cond_"))
async def process_condition(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    cond = callback.data.split("_")[1]
    if cond == "below" and not await is_user_premium(callback.from_user.id):
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")], [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
        await send_styled_menu(callback, TEXTS[lang]["cond_below_locked"], kb)
        await callback.answer(); return
    await state.update_data(condition=cond)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["type_price"], callback_data="type_price")], [InlineKeyboardButton(text=TEXTS[lang]["type_pct"], callback_data="type_percent")], [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS[lang]["choose_type"], kb)
    await state.set_state(AlertState.waiting_for_type); await callback.answer()

@dp.callback_query(AlertState.waiting_for_type, F.data.startswith("type_"))
async def process_type(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    await state.update_data(alert_type=callback.data.split("_")[1])
    kb = get_coin_selection_kb("alert", lang)
    await send_styled_menu(callback, TEXTS[lang]["choose_coin_menu"], kb)
    await state.set_state(AlertState.waiting_for_coin); await callback.answer()

def get_coin_selection_kb(prefix: str, lang: str):
    buttons = [
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {c}", callback_data=f"{prefix}_pick_{c}") for c in ["SOL", "JUP", "BTC", "ETH"]],
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {c}", callback_data=f"{prefix}_pick_{c}") for c in ["TRUMP", "GRAM", "BONK", "WIF"]],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_custom_mint"], callback_data=f"{prefix}_pick_custom")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

@dp.callback_query(AlertState.waiting_for_coin, F.data.startswith("alert_pick_"))
async def alert_pick_coin(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    choice = callback.data.split("_")[2]
    if choice == "custom":
        if not await is_user_premium(callback.from_user.id):
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")], [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
            await send_styled_menu(callback, TEXTS[lang]["cond_below_locked"], kb)
            await callback.answer(); return
        try: await callback.message.delete()
        except: pass
        msg = await callback.message.answer(TEXTS[lang]["enter_custom_mint"], parse_mode="HTML")
        await state.update_data(prompt_msg_id=msg.message_id)
        await state.set_state(AlertState.waiting_for_custom_mint)
    else:
        await state.update_data(coin=choice, mint=DEFAULT_TOKENS[choice])
        data = await state.get_data()
        symbol = "$" if data["currency"] == "USD" else "€"
        
        if data["alert_type"] == "price":
            prices = await fetch_prices([DEFAULT_TOKENS[choice]])
            current_price = prices.get(DEFAULT_TOKENS[choice], 0)
            if data["currency"] == "EUR": current_price = current_price * await get_eur_rate()
            
            p1_up = current_price * 1.01
            p5_up = current_price * 1.05
            p1_down = current_price * 0.99
            p5_down = current_price * 0.95
            
            text = TEXTS[lang]["price_choice"].format(coin=choice, symbol=symbol, current_price=format_price(current_price))
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=f"🟢 +1% ({symbol}{format_price(p1_up)})", callback_data=f"qp_{choice}_1"), InlineKeyboardButton(text=f"🟢 +5% ({symbol}{format_price(p5_up)})", callback_data=f"qp_{choice}_5")],
                [InlineKeyboardButton(text=f"🔴 -1% ({symbol}{format_price(p1_down)})", callback_data=f"qp_{choice}_-1"), InlineKeyboardButton(text=f"🔴 -5% ({symbol}{format_price(p5_down)})", callback_data=f"qp_{choice}_-5")],
                [InlineKeyboardButton(text="✍️ Ввести вручную", callback_data="manual_price")],
                [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]
            ])
            try: await callback.message.delete()
            except: pass
            await callback.message.answer(text, reply_markup=kb, parse_mode="HTML")
            await state.set_state(AlertState.waiting_for_manual_price)
        else:
            try: await callback.message.delete()
            except: pass
            msg = await callback.message.answer(TEXTS[lang]["enter_pct"].format(coin=choice), parse_mode="HTML")
            await state.update_data(prompt_msg_id=msg.message_id)
            await state.set_state(AlertState.waiting_for_manual_price)
    await callback.answer()

@dp.callback_query(F.data.startswith("qp_"))
async def process_quick_price(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    parts = callback.data.split("_")
    coin = parts[1]
    percent = int(parts[2])
    
    data = await state.get_data()
    mint = data["mint"]
    currency = data["currency"]
    condition = data["condition"]
    
    prices = await fetch_prices([mint])
    current_price = prices.get(mint, 0)
    if currency == "EUR": current_price = current_price * await get_eur_rate()
    
    target = current_price * (1 + (percent / 100))
    
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO alerts (user_id, coin, mint, condition, alert_type, target_value, initial_price, currency) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", 
                         (callback.from_user.id, coin, mint, condition, data["alert_type"], target, 0, currency))
        await db.commit()
        
    try: await callback.message.delete()
    except: pass
    
    success_text = TEXTS[lang]["alert_created"] + "\n\n" + TEXTS[lang]["welcome"]
    await callback.message.answer_photo(photo=START_PHOTO, caption=success_text, reply_markup=await get_main_kb(callback.from_user.id, lang), parse_mode="HTML")
    await state.clear()
    await callback.answer()

@dp.callback_query(F.data == "manual_price")
async def ask_manual_price(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    data = await state.get_data()
    symbol = "$" if data["currency"] == "USD" else "€"
    try: await callback.message.delete()
    except: pass
    msg = await callback.message.answer(TEXTS[lang]["enter_manual_price"].format(coin=data["coin"], symbol=symbol), parse_mode="HTML")
    await state.update_data(prompt_msg_id=msg.message_id)
    await callback.answer()

@dp.message(AlertState.waiting_for_manual_price)
async def process_manual_price(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    try: val = float(message.text.replace(",", "."))
    except: await message.answer(TEXTS[lang]["invalid_num"]); return
    
    data = await state.get_data()
    prompt_msg_id = data.get("prompt_msg_id")
    
    if prompt_msg_id:
        try: await bot.delete_message(message.chat.id, prompt_msg_id)
        except: pass
    try: await message.delete()
    except: pass

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO alerts (user_id, coin, mint, condition, alert_type, target_value, initial_price, currency) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", 
                         (message.from_user.id, data["coin"], data["mint"], data["condition"], data["alert_type"], val, 0, data["currency"]))
        await db.commit()
        
    success_text = TEXTS[lang]["alert_created"] + "\n\n" + TEXTS[lang]["welcome"]
    await message.answer_photo(photo=START_PHOTO, caption=success_text, reply_markup=await get_main_kb(message.from_user.id, lang), parse_mode="HTML")
    await state.clear()

@dp.message(AlertState.waiting_for_custom_mint)
async def process_custom_mint_alert(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    mint = message.text.strip()
    if len(mint) < 32 or len(mint) > 50:
        await message.answer(TEXTS[lang]["invalid_mint"]); return
        
    data = await state.get_data()
    prompt_msg_id = data.get("prompt_msg_id")
    
    if prompt_msg_id:
        try: await bot.delete_message(message.chat.id, prompt_msg_id)
        except: pass
    try: await message.delete()
    except: pass

    coin = mint[:6] + "..."
    await state.update_data(coin=coin, mint=mint)
    symbol = "$" if data["currency"] == "USD" else "€"
    
    if data["alert_type"] == "price":
        msg = await message.answer(TEXTS[lang]["enter_manual_price"].format(coin=coin, symbol=symbol), parse_mode="HTML")
    else:
        msg = await message.answer(TEXTS[lang]["enter_pct"].format(coin=coin), parse_mode="HTML")
    await state.update_data(prompt_msg_id=msg.message_id)
    await state.set_state(AlertState.waiting_for_manual_price)

@dp.callback_query(F.data == "list_alerts")
async def list_alerts(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, coin, condition, alert_type, target_value, currency FROM alerts WHERE user_id = ?", (callback.from_user.id,)) as cursor:
            alerts = await cursor.fetchall()
    if not alerts: 
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
        try: await callback.message.delete()
        except: pass
        await callback.message.answer(TEXTS[lang]["my_alerts_empty"], reply_markup=kb, parse_mode="HTML")
    else:
        try: await callback.message.delete()
        except: pass
        for a_id, coin, cond, a_type, val, curr in alerts:
            icon = "📈" if cond == "above" else "📉"
            unit = "%" if a_type == "percent" else ("$" if curr == "USD" else "€")
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Удалить", callback_data=f"del_alert_{a_id}")]])
            await callback.message.answer(f"{icon} <b>{coin}</b> → <code>{val}{unit}</code>", reply_markup=kb, parse_mode="HTML")
        
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🗑 Удалить все", callback_data="del_all_alerts")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]
        ])
        await callback.message.answer("Выбери действие:", reply_markup=kb)
    await callback.answer()

@dp.callback_query(F.data.startswith("del_alert_"))
async def delete_alert(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    a_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM alerts WHERE id = ? AND user_id = ?", (a_id, callback.from_user.id)); await db.commit()
    try: await callback.message.delete()
    except: pass
    await callback.message.answer(TEXTS[lang]["alert_deleted"], parse_mode="HTML"); await callback.answer()

@dp.callback_query(F.data == "del_all_alerts")
async def delete_all_alerts(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM alerts WHERE user_id = ?", (callback.from_user.id))
        await db.commit()
    try: await callback.message.delete()
    except: pass
    await callback.message.answer(TEXTS[lang]["all_alerts_deleted"], parse_mode="HTML")
    await back_to_main(callback, state)
    await callback.answer()

# --- ПОРТФЕЛЬ ---
@dp.callback_query(F.data == "portfolio")
async def show_portfolio(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, coin, mint, amount, buy_price, currency FROM portfolio WHERE user_id = ?", (callback.from_user.id,)) as cur:
            items = await cur.fetchall()
    
    if not items:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["portfolio_add"], callback_data="pf_add")], [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
        await send_styled_menu(callback, TEXTS[lang]["portfolio_empty"], kb)
    else:
        try: await callback.message.delete()
        except: pass
        await callback.message.answer(TEXTS[lang]["portfolio_title"], parse_mode="HTML")
        mints = [i[2] for i in items if i[2]]
        prices_usd = await fetch_prices(mints)
        eur_rate = await get_eur_rate()
        for pf_id, coin, mint, amount, buy_price, currency in items:
            price_usd = prices_usd.get(mint, 0)
            current_price = price_usd if currency == "USD" else price_usd * eur_rate
            symbol = "$" if currency == "USD" else "€"
            pnl_usd = (current_price - buy_price) * amount
            pnl_pct = ((current_price - buy_price) / buy_price) * 100 if buy_price > 0 else 0
            text = TEXTS[lang]["pf_item"].format(coin=coin, amount=amount, buy_price=format_price(buy_price), current_price=format_price(current_price), pnl=f"{pnl_pct:+.2f}", pnl_usd=f"{pnl_usd:+.2f}", symbol=symbol)
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Удалить", callback_data=f"del_pf_{pf_id}")]])
            await callback.message.answer(text, reply_markup=kb, parse_mode="HTML")
        kb_add = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["portfolio_add"], callback_data="pf_add")], [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
        await callback.message.answer("Выбери действие:", reply_markup=kb_add)
    await callback.answer()

@dp.callback_query(F.data.startswith("del_pf_"))
async def delete_portfolio_item(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    pf_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM portfolio WHERE id = ? AND user_id = ?", (pf_id, callback.from_user.id)); await db.commit()
    try: await callback.message.delete()
    except: pass
    await callback.message.answer(TEXTS[lang]["pf_deleted"], parse_mode="HTML"); await callback.answer()

@dp.callback_query(F.data == "pf_add")
async def pf_add_start(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🇺🇸 $ USD", callback_data="pf_curr_USD"), InlineKeyboardButton(text="🇪🇺 € EUR", callback_data="pf_curr_EUR")], [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS[lang]["pf_choose_curr"], kb)
    await state.set_state(PortfolioState.waiting_for_currency); await callback.answer()

@dp.callback_query(PortfolioState.waiting_for_currency, F.data.startswith("pf_curr_"))
async def pf_currency(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    currency = callback.data.split("_")[2]
    await state.update_data(currency=currency)
    kb = get_coin_selection_kb("pf", lang)
    await send_styled_menu(callback, TEXTS[lang]["pf_choose_coin"], kb)
    await state.set_state(PortfolioState.waiting_for_coin); await callback.answer()

@dp.callback_query(PortfolioState.waiting_for_coin, F.data.startswith("pf_pick_"))
async def pf_pick_coin(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    choice = callback.data.split("_")[2]
    if choice == "custom":
        if not await is_user_premium(callback.from_user.id):
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")], [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
            await send_styled_menu(callback, TEXTS[lang]["cond_below_locked"], kb)
            await callback.answer(); return
        try: await callback.message.delete()
        except: pass
        msg = await callback.message.answer(TEXTS[lang]["enter_custom_mint"], parse_mode="HTML")
        await state.update_data(prompt_msg_id=msg.message_id)
        await state.set_state(PortfolioState.waiting_for_custom_mint)
    else:
        await state.update_data(coin=choice, mint=DEFAULT_TOKENS[choice])
        try: await callback.message.delete()
        except: pass
        msg = await callback.message.answer(TEXTS[lang]["pf_enter_amount"], parse_mode="HTML")
        await state.update_data(prompt_msg_id=msg.message_id)
        await state.set_state(PortfolioState.waiting_for_amount)
    await callback.answer()

@dp.message(PortfolioState.waiting_for_custom_mint)
async def process_custom_mint_pf(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    mint = message.text.strip()
    if len(mint) < 32 or len(mint) > 50:
        await message.answer(TEXTS[lang]["invalid_mint"]); return
        
    data = await state.get_data()
    prompt_msg_id = data.get("prompt_msg_id")
    if prompt_msg_id:
        try: await bot.delete_message(message.chat.id, prompt_msg_id)
        except: pass
    try: await message.delete()
    except: pass

    coin = mint[:6] + "..."
    await state.update_data(coin=coin, mint=mint)
    msg = await message.answer(TEXTS[lang]["pf_enter_amount"], parse_mode="HTML")
    await state.update_data(prompt_msg_id=msg.message_id)
    await state.set_state(PortfolioState.waiting_for_amount)

@dp.message(PortfolioState.waiting_for_amount)
async def pf_amount(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    try: amount = float(message.text.replace(",", "."))
    except: await message.answer(TEXTS[lang]["invalid_num"]); return
    
    data = await state.get_data()
    prompt_msg_id = data.get("prompt_msg_id")
    if prompt_msg_id:
        try: await bot.delete_message(message.chat.id, prompt_msg_id)
        except: pass
    try: await message.delete()
    except: pass

    await state.update_data(amount=amount)
    symbol = "$" if data["currency"] == "USD" else "€"
    msg = await message.answer(TEXTS[lang]["pf_enter_price"].format(symbol=symbol), parse_mode="HTML")
    await state.update_data(prompt_msg_id=msg.message_id)
    await state.set_state(PortfolioState.waiting_for_price)

@dp.message(PortfolioState.waiting_for_price)
async def pf_price(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    try: price = float(message.text.replace(",", "."))
    except: await message.answer(TEXTS[lang]["invalid_num"]); return
    
    data = await state.get_data()
    prompt_msg_id = data.get("prompt_msg_id")
    if prompt_msg_id:
        try: await bot.delete_message(message.chat.id, prompt_msg_id)
        except: pass
    try: await message.delete()
    except: pass

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO portfolio (user_id, coin, mint, amount, buy_price, currency) VALUES (?, ?, ?, ?, ?, ?)", (message.from_user.id, data["coin"], data["mint"], data["amount"], price, data["currency"]))
        await db.commit()
    await message.answer(TEXTS[lang]["pf_added"], parse_mode="HTML"); await state.clear()

# --- АВТО-ЦЕНА ---
@dp.callback_query(F.data == "auto_price_menu")
async def auto_price_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, coin, is_active FROM auto_prices WHERE user_id = ?", (callback.from_user.id,)) as cur:
            items = await cur.fetchall()
            
    text = TEXTS[lang]["auto_price_list"] if items else TEXTS[lang]["auto_price_title"]
    kb_buttons = []
    if items:
        for sub_id, coin, is_active in items:
            status = TEXTS[lang]["auto_active"] if is_active == 1 else TEXTS[lang]["auto_paused"]
            kb_buttons.append([
                InlineKeyboardButton(text=f"{status} {coin}", callback_data=f"toggle_auto_{sub_id}"),
                InlineKeyboardButton(text=f"❌ Удалить", callback_data=f"del_auto_{sub_id}")
            ])
    kb_buttons.append([InlineKeyboardButton(text=TEXTS[lang]["auto_add_new"], callback_data="auto_price_add")])
    kb_buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]) 
    kb = InlineKeyboardMarkup(inline_keyboard=kb_buttons)
    
    await send_styled_menu(callback, text, kb)
    await callback.answer()

@dp.callback_query(F.data.startswith("toggle_auto_"))
async def toggle_auto_price(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    sub_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE auto_prices SET is_active = CASE WHEN is_active = 1 THEN 0 ELSE 1 END WHERE id = ? AND user_id = ?", (sub_id, callback.from_user.id))
        async with db.execute("SELECT is_active, coin FROM auto_prices WHERE id = ? AND user_id = ?", (sub_id, callback.from_user.id)) as cur:
            row = await cur.fetchone()
        await db.commit()
    
    if row:
        is_active, coin = row
        if is_active == 0:
            await callback.answer(TEXTS[lang]["auto_paused_msg"].format(coin=coin), show_alert=True)
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except: pass
        else:
            await callback.answer(TEXTS[lang]["auto_resumed_msg"].format(coin=coin), show_alert=True)
    else:
        await callback.answer("Ошибка: подписка не найдена.")

@dp.callback_query(F.data == "auto_price_add")
async def auto_price_add(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    kb_buttons = [
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {c}", callback_data=f"auto_pick_{c}") for c in ["SOL", "JUP", "BTC", "ETH"]],
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {c}", callback_data=f"auto_pick_{c}") for c in ["TRUMP", "GRAM", "BONK", "WIF"]],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")] 
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=kb_buttons)
    await send_styled_menu(callback, "👇 <b>Выбери монету для Авто-цены:</b>", kb)
    await callback.answer()

@dp.callback_query(F.data.startswith("auto_pick_"))
async def process_auto_coin(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    coin = callback.data.split("_")[2]
    mint = DEFAULT_TOKENS[coin]
    
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT 1 FROM auto_prices WHERE user_id = ? AND coin = ?", (callback.from_user.id, coin)) as cur:
            if await cur.fetchone():
                await callback.answer(TEXTS[lang]["auto_already"].format(coin=coin), show_alert=True); return
                
        if not await is_user_premium(callback.from_user.id):
            async with db.execute("SELECT COUNT(*) FROM auto_prices WHERE user_id = ?", (callback.from_user.id,)) as cur:
                if (await cur.fetchone())[0] >= 1:
                    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")], [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
                    await send_styled_menu(callback, TEXTS[lang]["auto_price_limit"], kb); return

        await db.execute("INSERT INTO auto_prices (user_id, coin, mint) VALUES (?, ?, ?)", (callback.from_user.id, coin, mint))
        await db.commit()
    
    await callback.answer(TEXTS[lang]["auto_price_created"].format(coin=coin), show_alert=True)

@dp.callback_query(F.data.startswith("del_auto_"))
async def delete_auto_price(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    sub_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM auto_prices WHERE id = ? AND user_id = ?", (sub_id, callback.from_user.id))
        await db.commit()
    await callback.answer(TEXTS[lang]["auto_price_deleted"], show_alert=True)

# --- ЦЕНЫ И ДЕТАЛИ (НОВОЕ) ---
@dp.callback_query(F.data == "current_price")
async def current_price_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    buttons = [[InlineKeyboardButton(text="🇺🇸 $ USD", callback_data="price_curr_USD"), InlineKeyboardButton(text="🇪🇺 € EUR", callback_data="price_curr_EUR")]]
    if await is_user_premium(callback.from_user.id):
        buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_price_custom"], callback_data="price_custom")])
    buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")])
    await send_styled_menu(callback, TEXTS[lang]["choose_price_curr"], InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()

@dp.callback_query(F.data.startswith("price_curr_"))
async def show_current_prices(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    currency = callback.data.split("_")[2]
    
    # Кнопки для каждой монеты (для деталей)
    buttons = []
    row = []
    for ticker in DEFAULT_TOKENS.keys():
        row.append(InlineKeyboardButton(text=f"{COIN_EMOJIS.get(ticker, '🪙')} {ticker}", callback_data=f"info_{ticker}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row: buttons.append(row)
    
    buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")])
    
    text = TEXTS[lang]["price_title"]
    await send_styled_menu(callback, text, InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()

@dp.callback_query(F.data.startswith("info_"))
async def show_coin_info(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    ticker = callback.data.split("_")[1]
    cg_id = COINGECKO_IDS.get(ticker)
    
    if not cg_id: return
    
    await callback.answer("⏳ Загружаю данные...")
    
    try:
        # Получаем детальные данные с CoinGecko
        url = f"https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&ids={cg_id}"
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as r:
                data = await r.json()
                
        if not data:
            await callback.answer("❌ Данные не найдены.", show_alert=True); return
            
        coin = data[0]
        price = coin['current_price']
        change = coin['price_change_percentage_24h']
        mcap = format_large_num(coin['market_cap'])
        vol = format_large_num(coin['total_volume'])
        high = format_price(coin['high_24h'])
        low = format_price(coin['low_24h'])
        
        # Генерируем график (спарклайн)
        chart_url = f"https://quickchart.io/chart?c={{type:'sparkline',data:{{datasets:[{{data:[{price*0.95},{price*0.98},{price},{price*1.02},{price*1.05}]}}]}}}}&w=600&h=200&bkg=black&lineColor=8b5cf6"
        
        text = TEXTS[lang]["coin_info"].format(
            coin=ticker, symbol="$", price=format_price(price), 
            change=format_change(change), mcap=mcap, vol=vol, high=high, low=low
        )
        
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["btn_chart"], url=f"https://dexscreener.com/solana/{DEFAULT_TOKENS[ticker]}")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="current_price")]
        ])
        
        try: await callback.message.delete()
        except: pass
        
        # Отправляем картинку (график) с текстом
        await bot.send_photo(callback.from_user.id, photo=chart_url, caption=text, reply_markup=kb, parse_mode="HTML")
        
    except Exception as e:
        logger.error(f"Info error: {e}")
        await callback.answer("❌ Ошибка загрузки.", show_alert=True)

# --- ГРАФИК 24Ч ---
@dp.callback_query(F.data.startswith("show_chart_"))
async def show_chart(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    coin = callback.data.split("_")[2]
    cg_id = COINGECKO_IDS.get(coin, "solana")
    
    await callback.answer("⏳ Генерирую график...")
    
    try:
        url = f"https://api.coingecko.com/api/v3/coins/{cg_id}/market_chart?vs_currency=usd&days=1"
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as r:
                data = await r.json()
                
        prices = [p[1] for p in data.get("prices", [])]
        labels = [i for i in range(len(prices))]
        
        step = max(1, len(prices) // 50)
        prices = prices[::step]
        labels = labels[::step]
        
        chart_config = {
            "type": "line",
            "data": {
                "labels": labels,
                "datasets": [{
                    "label": f"{coin} (24h)",
                    "data": prices,
                    "borderColor": "rgb(139, 92, 246)",
                    "backgroundColor": "rgba(139, 92, 246, 0.2)",
                    "fill": True,
                    "pointRadius": 0,
                    "tension": 0.4
                }]
            },
            "options": {
                "plugins": {"legend": {"display": False}},
                "scales": {"x": {"display": False}, "y": {"display": True}}
            }
        }
        
        chart_url = f"https://quickchart.io/chart?c={json.dumps(chart_config)}&w=600&h=300&bkg=black"
        
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
        await bot.send_photo(callback.from_user.id, photo=chart_url, caption=f"📈 <b>{coin} / USD (24ч)</b>", reply_markup=kb, parse_mode="HTML")
        
    except Exception as e:
        logger.error(f"Chart error: {e}")
        await callback.answer("❌ Ошибка графика.", show_alert=True)

# --- NFT ТРЕКЕР ---
@dp.callback_query(F.data == "nft_tracker")
async def nft_tracker(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    
    text = TEXTS[lang]["nft_title"] + "\n\n"
    
    async with aiohttp.ClientSession() as session:
        for name, (symbol, emoji) in NFT_COLLECTIONS.items():
            try:
                url = f"https://api-mainnet.magiceden.dev/v2/collections/{symbol}/stats"
                async with session.get(url) as r:
                    if r.status == 200:
                        data = await r.json()
                        floor = data.get("floorPrice", 0) / 1_000_000_000
                        text += f"{emoji} <b>{name}</b>\n┗ Цена: <code>{floor:.2f} SOL</code>\n\n"
                    else:
                        text += f"{emoji} <b>{name}</b>\n┗ Цена: <i>Недоступна</i>\n\n"
            except:
                text += f"{emoji} <b>{name}</b>\n┗ Цена: <i>Ошибка</i>\n\n"
                
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["btn_refresh"], callback_data="nft_tracker")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]
    ])
    await send_styled_menu(callback, text, kb)
    await callback.answer()

# --- ТОП 24 ЧАСА ---
@dp.callback_query(F.data == "top_movers")
async def top_movers(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&category=solana-ecosystem&order=price_change_percentage_24h_desc&per_page=15") as r: 
                data = await r.json()
        
        stables = ['USDT', 'USDC', 'USDS', 'DAI', 'FDUSD']
        filtered_data = [c for c in data if c['symbol'].upper() not in stables][:5]
        
        medals = ["🥇", "🥈", "🥉", "🏅", "🏅"]
        text = TEXTS[lang]["top_title"] + "\n\n"
        
        for i, c in enumerate(filtered_data):
            medal = medals[i] if i < len(medals) else "▫️"
            change = c['price_change_percentage_24h']
            price = c['current_price']
            
            if price >= 1.0: price_str = f"${price:.2f}"
            elif price >= 0.01: price_str = f"${price:.4f}"
            else: price_str = f"${price:.6f}"
            
            if change >= 10: icon = "🔥"
            elif change >= 3: icon = "🚀"
            elif change > 0: icon = "🟢"
            elif change <= -10: icon = "🩸"
            elif change <= -3: icon = "📉"
            else: icon = "🔴"
            
            text += f"{medal} <b>{c['symbol'].upper()}</b>\n"
            text += f"┣ 💵 Цена: <code>{price_str}</code>\n"
            text += f"┗ 📊 Изм: {icon} <b>{change:+.2f}%</b>\n\n"
        
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["btn_refresh"], callback_data="top_movers")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]
        ])
        
        await send_styled_menu(callback, text, kb)
    except Exception as e: 
        logger.error(e)
        await callback.answer(TEXTS[lang]["top_error"], show_alert=True)
    await callback.answer()

# --- ПРЕМИУМ ---
@dp.callback_query(F.data == "buy_premium")
async def buy_premium(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    if await is_user_premium(callback.from_user.id): 
        await callback.answer(TEXTS[lang]["premium_already"], show_alert=True); return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["btn_pay_now"], callback_data="pay_premium")], [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS[lang]["premium_sales_page"], kb)
    await callback.answer()

@dp.callback_query(F.data == "pay_premium")
async def pay_premium(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    await bot.send_invoice(callback.from_user.id, title="Premium", description=TEXTS[lang]["premium_desc"], payload="premium", provider_token="", currency="XTR", prices=[LabeledPrice(label="Premium", amount=50)]); await callback.answer()

# --- ОБРАБОТКА УСПЕШНОЙ ОПЛАТЫ ---
@dp.pre_checkout_query()
async def process_pre_checkout(pre_checkout_q: PreCheckoutQuery): 
    await bot.answer_pre_checkout_query(pre_checkout_q.id, ok=True)

@dp.message(F.successful_payment)
async def process_successful_payment(message: Message):
    payload = message.successful_payment.invoice_payload
    lang = await get_user_lang(message.from_user.id)
    
    if payload == "premium":
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE users SET is_premium = 1 WHERE user_id = ?", (message.from_user.id,))
            await db.commit()
        await message.answer(TEXTS[lang]["premium_success"])
        
    elif payload.startswith("gift_"):
        gift_id = payload.split("_")[1]
        gift = GIFTS.get(gift_id)
        if gift:
            text = TEXTS[lang]["gift_bought"].format(
                emoji=gift['emoji'], name=gift['name'], price=gift['price']
            )
            await message.answer(text, parse_mode="HTML")

# --- СТАТИСТИКА ---
@dp.callback_query(F.data == "admin_stats")
async def show_stats(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    if callback.from_user.id not in ADMIN_IDS: await callback.answer("Denied", show_alert=True); return
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM users") as c1: u = (await c1.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM users WHERE is_premium = 1") as c2: p = (await c2.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM alerts") as c3: a = (await c3.fetchone())[0]
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS[lang]["stats_text"].format(users=u, premium=p, alerts=a), kb)
    await callback.answer()

# --- РЕФЕРАЛКА ---
@dp.callback_query(F.data == "referral")
async def show_ref(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    bot_info = await bot.get_me()
    link = f"https://t.me/{bot_info.username}?start=ref_{callback.from_user.id}"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT ref_count FROM users WHERE user_id = ?", (callback.from_user.id,)) as cur:
            count = (await cur.fetchone())[0]
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]])
    await send_styled_menu(callback, TEXTS[lang]["ref_text"].format(link=link, count=count), kb)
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
    lang = await get_user_lang(callback.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="setlang_ru"), InlineKeyboardButton(text="🇪🇸 Español", callback_data="setlang_es")],
        [InlineKeyboardButton(text="🇬🇧 English", callback_data="setlang_en")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]
    ])
    await send_styled_menu(callback, TEXTS[lang]["choose_lang"], kb)
    await callback.answer()

async def main():
    logger.info("Бот запускается (Версия 47: Детали и Графики в Алертах)...")
    await init_db()
    scheduler.add_job(check_slow, "interval", seconds=60)
    scheduler.add_job(check_fast, "interval", seconds=10)
    scheduler.add_job(check_whales, "interval", minutes=15)
    scheduler.add_job(check_auto_prices, "interval", seconds=60) 
    scheduler.start()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
