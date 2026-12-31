# Version 61 — Solana Alert Bot (Turso HTTP DB + Premium expiry fix + full RU/EN/ES)
import asyncio
import os
import json
import re
import time
import secrets
import base64
import urllib.parse
import aiohttp
import aiosqlite
from datetime import datetime, timedelta
from contextlib import asynccontextmanager
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart, CommandObject, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery,
    LabeledPrice, PreCheckoutQuery, Message, BotCommand, MenuButtonCommands
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from loguru import logger

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    logger.error("BOT_TOKEN not found!")
    exit(1)

ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()]
AFFILIATE_LINK = "https://phantom.com/r/blair05"

BASE58_RE = re.compile(r'^[1-9A-HJ-NP-Za-km-z]{32,44}$')

IMG_MAIN = "https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe?q=80&w=1000&auto=format&fit=crop"
IMG_LANG = "https://images.unsplash.com/photo-1451187580459-43490279c0fa?q=80&w=1000&auto=format&fit=crop"
IMG_PRICE = "https://images.unsplash.com/photo-1611974789855-9c2a0a7236a3?q=80&w=1000&auto=format&fit=crop"
IMG_TOP = "https://images.unsplash.com/photo-1611974789855-9c2a0a7236a3?q=80&w=1000&auto=format&fit=crop"
IMG_ALERTS = "https://images.unsplash.com/photo-1621761191319-c6fb62004040?q=80&w=1000&auto=format&fit=crop"
IMG_PORTFOLIO = "https://images.unsplash.com/photo-1639762681485-074b7f938ba0?q=80&w=1000&auto=format&fit=crop"
IMG_PREMIUM = "https://images.unsplash.com/photo-1621504450181-5d356f61d307?q=80&w=1000&auto=format&fit=crop"
IMG_PROFILE = "https://images.unsplash.com/photo-1633158829585-23ba8f7c8caf?q=80&w=1000&auto=format&fit=crop"
IMG_WHALES = "https://images.unsplash.com/photo-1568430462989-44163eb1752f?q=80&w=1000&auto=format&fit=crop"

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

DISPLAY_NAMES = {"BTC": "wBTC", "ETH": "wETH"}
def dn(ticker: str) -> str: return DISPLAY_NAMES.get(ticker, ticker)

COIN_EMOJIS = {
    "SOL": "🟣", "JUP": "🪐", "BTC": "₿", "ETH": "💎",
    "TRUMP": "🇺🇸", "GRAM": "💠", "BONK": "🦴", "WIF": "🐶"
}

COINGECKO_IDS = {
    "SOL": "solana", "JUP": "jupiter-exchange-solana", "BTC": "bitcoin",
    "ETH": "ethereum", "TRUMP": "official-trump", "GRAM": "the-open-network",
    "BONK": "bonk", "WIF": "dogwifcoin"
}

PREMIUM_MONTH_DAYS = 30
PREMIUM_YEAR_DAYS = 365
PREMIUM_MONTH_STARS = 100
PREMIUM_YEAR_STARS = 800
TRIAL_HOURS = 24
DIGEST_HOUR_UTC = 9

_price_cache = {}
CACHE_TTL = 15
_eur_cache = {"rate": 0.92, "ts": 0.0}

# ============ DB ADAPTER (Turso Hrana HTTP / aiosqlite fallback) ============
TURSO_URL = os.getenv("TURSO_DATABASE_URL", "").strip()
TURSO_TOKEN = os.getenv("TURSO_AUTH_TOKEN", "").strip()
USE_TURSO = TURSO_URL.startswith(("libsql://", "https://", "http://"))
DB_PATH = "alerts.db"

def _encode_arg(v):
    if v is None: return {"type": "null"}
    if isinstance(v, bool): return {"type": "integer", "value": "1" if v else "0"}
    if isinstance(v, int): return {"type": "integer", "value": str(v)}
    if isinstance(v, float): return {"type": "float", "value": repr(v)}
    if isinstance(v, bytes): return {"type": "base64", "value": base64.b64encode(v).decode()}
    return {"type": "text", "value": str(v)}

def _decode_val(cell):
    t = cell.get("type")
    if t == "null": return None
    if t == "integer": return int(cell.get("value", 0))
    if t == "float": return float(cell.get("value", 0.0))
    if t == "text": return cell.get("value", "")
    if t == "base64":
        try: return base64.b64decode(cell.get("value", ""))
        except: return None
    return cell.get("value")

class HranaCursor:
    def __init__(self, rows):
        self._rows = rows
    async def fetchone(self):
        return self._rows[0] if self._rows else None
    async def fetchall(self):
        return self._rows
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False

class HranaExecute:
    def __init__(self, url, token, sql, params=()):
        self._url = url
        self._token = token
        self._sql = sql
        self._params = params
    async def _run(self):
        payload = {
            "requests": [
                {
                    "type": "execute",
                    "stmt": {
                        "sql": self._sql,
                        "args": [_encode_arg(x) for x in self._params],
                        "want_rows": True
                    }
                },
                {"type": "close"}
            ]
        }
        headers = {"Content-Type": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        async with aiohttp.ClientSession() as session:
            async with session.post(self._url, json=payload, headers=headers, timeout=15) as r:
                data = await r.json()
        res = data["results"][0]
        if res.get("type") == "error":
            raise Exception(res.get("error", {}).get("message", str(res)))
        result = res.get("response", {}).get("result", {})
        raw_rows = result.get("rows") or []
        rows = []
        for r in raw_rows:
            if isinstance(r, list):
                rows.append(tuple(_decode_val(c) for c in r))
            else:
                rows.append(tuple(_decode_val(c) for c in r.get("values", [])))
        return HranaCursor(rows)
    def __await__(self):
        return self._run().__await__()
    async def __aenter__(self):
        return await self._run()
    async def __aexit__(self, *a):
        return False

class HranaConn:
    def __init__(self, url, token):
        self._url = url.replace("libsql://", "https://").rstrip("/") + "/v2/pipeline"
        self._token = token
    def execute(self, sql, params=()):
        return HranaExecute(self._url, self._token, sql, params)
    async def commit(self): pass
    async def close(self): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False

@asynccontextmanager
async def db_connect():
    if USE_TURSO:
        conn = HranaConn(TURSO_URL, TURSO_TOKEN)
        yield conn
    else:
        async with aiosqlite.connect(DB_PATH) as conn:
            yield conn
# =========================================================

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
scheduler = AsyncIOScheduler()

class AlertState(StatesGroup):
    waiting_for_currency = State()
    waiting_for_condition = State()
    waiting_for_type = State()
    waiting_for_coin = State()
    waiting_for_custom_mint = State()
    waiting_for_cooldown = State()
    waiting_for_manual_price = State()
    waiting_for_extra_type = State()
    waiting_for_extra_op = State()
    waiting_for_extra_value = State()
    waiting_for_extra_logic = State()

class PortfolioState(StatesGroup):
    waiting_for_currency = State()
    waiting_for_coin = State()
    waiting_for_custom_mint = State()
    waiting_for_amount = State()
    waiting_for_price = State()

class CompareState(StatesGroup):
    waiting_for_first = State()
    waiting_for_second = State()

class AutoPriceState(StatesGroup):
    waiting_for_currency = State()
    waiting_for_coin = State()
    waiting_for_custom_mint = State()

class PriceByMintState(StatesGroup):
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

def progress_bar(pct: float) -> str:
    pct = max(0.0, min(100.0, pct))
    filled = int(pct / 10)
    return "█" * filled + "░" * (10 - filled) + f" {pct:.0f}%"

def calc_progress(alert_type: str, condition: str, initial: float, current: float, target: float) -> float:
    try:
        if alert_type == "price":
            if condition == "above":
                if initial and target != initial and target > initial:
                    return max(0.0, min(100.0, (current - initial) / (target - initial) * 100))
                return max(0.0, min(100.0, current / target * 100)) if target > 0 else 0.0
            else:
                if initial and target != initial and initial > target:
                    return max(0.0, min(100.0, (initial - current) / (initial - target) * 100))
                return max(0.0, min(100.0, (1 - current / target) * 100)) if target > 0 else 0.0
        else:
            if initial and initial > 0:
                change_pct = (current - initial) / initial * 100
                if condition == "above":
                    return max(0.0, min(100.0, change_pct / target * 100)) if target > 0 else 0.0
                else:
                    return max(0.0, min(100.0, -change_pct / target * 100)) if target > 0 else 0.0
        return 0.0
    except:
        return 0.0

async def get_user_lang(user_id: int) -> str:
    async with db_connect() as db:
        async with db.execute("SELECT lang FROM users WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
            return row[0] if row else "en"

async def is_user_premium(user_id: int) -> bool:
    if user_id in ADMIN_IDS: return True
    async with db_connect() as db:
        async with db.execute("SELECT is_premium, premium_until FROM users WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
            if not row or row[0] != 1: return False
            if row[1] is None: return True
            try: return datetime.fromisoformat(row[1]) > datetime.utcnow()
            except: return True

async def get_premium_info(user_id: int) -> dict:
    if user_id in ADMIN_IDS:
        return {"active": True, "until": None, "days_left": None, "is_trial": False}
    async with db_connect() as db:
        async with db.execute("SELECT is_premium, premium_until, is_trial FROM users WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
    if not row or row[0] != 1:
        return {"active": False, "until": None, "days_left": 0, "is_trial": False}
    if row[1] is None:
        return {"active": True, "until": None, "days_left": None, "is_trial": bool(row[2])}
    try:
        until = datetime.fromisoformat(row[1])
        if until <= datetime.utcnow():
            return {"active": False, "until": until, "days_left": 0, "is_trial": False}
        days = (until - datetime.utcnow()).days
        return {"active": True, "until": until, "days_left": days, "is_trial": bool(row[2])}
    except:
        return {"active": False, "until": None, "days_left": 0, "is_trial": False}

async def get_max_alerts(user_id: int) -> int:
    if await is_user_premium(user_id): return 9999
    async with db_connect() as db:
        async with db.execute("SELECT ref_count FROM users WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
            return 3 + (row[0] if row else 0)

async def cleanup_msgs(chat_id: int, *ids):
    for mid in ids:
        if mid:
            try:
                await bot.delete_message(chat_id, mid)
            except:
                pass

async def log_event(user_id: int, action: str, payload: str = ""):
    try:
        async with db_connect() as db:
            await db.execute("INSERT INTO events (user_id, action, payload, created_at) VALUES (?, ?, ?, ?)",
                             (user_id, action, payload, datetime.utcnow().isoformat()))
            await db.commit()
    except: pass

async def send_styled_menu(callback: CallbackQuery, caption: str, reply_markup: InlineKeyboardMarkup, image_url: str = IMG_MAIN):
    try: await callback.message.delete()
    except: pass
    try:
        await bot.send_photo(
            chat_id=callback.from_user.id,
            photo=image_url,
            caption=caption,
            reply_markup=reply_markup,
            parse_mode="HTML"
        )
    except Exception:
        await bot.send_message(callback.from_user.id, caption, reply_markup=reply_markup, parse_mode="HTML", disable_web_page_preview=True)

async def get_eur_rate():
    global _eur_cache
    if time.time() - _eur_cache["ts"] < 3600:
        return _eur_cache["rate"]
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get("https://open.er-api.com/v6/latest/USD", timeout=10) as r:
                rate = float((await r.json())["rates"]["EUR"])
                _eur_cache = {"rate": rate, "ts": time.time()}
                return rate
    except:
        return _eur_cache["rate"]

async def _fetch_prices_from_api(mints: list) -> dict:
    prices = {}
    if not mints: return prices
    jupiter_mints = [m for m in mints if m and m != "COINGECKO_GRAM"]
    try:
        async with aiohttp.ClientSession() as session:
            if jupiter_mints:
                for i in range(0, len(jupiter_mints), 50):
                    chunk = jupiter_mints[i:i+50]
                    url = f"https://api.jup.ag/price/v3?ids={','.join(chunk)}"
                    async with session.get(url, timeout=10) as r:
                        data = await r.json()
                        for mint in chunk:
                            if mint in data:
                                prices[mint] = float(data[mint]["usdPrice"])
            if "COINGECKO_GRAM" in mints:
                cg_url = "https://api.coingecko.com/api/v3/simple/price?ids=the-open-network&vs_currencies=usd"
                async with session.get(cg_url, timeout=10) as r:
                    data = await r.json()
                    if "the-open-network" in data:
                        prices["COINGECKO_GRAM"] = float(data["the-open-network"]["usd"])
    except Exception as e:
        logger.error(f"API error: {e}")
    return prices

async def fetch_prices(mints: list) -> dict:
    if not mints: return {}
    now = time.time()
    result = {}
    to_fetch = []
    for m in set(mints):
        cached = _price_cache.get(m)
        if cached and now - cached[1] < CACHE_TTL:
            result[m] = cached[0]
        else:
            to_fetch.append(m)

    if to_fetch:
        try:
            fresh = await _fetch_prices_from_api(to_fetch)
            for m, p in fresh.items():
                result[m] = p
                _price_cache[m] = (p, now)
            for m in to_fetch:
                if m not in result and m in _price_cache:
                    result[m] = _price_cache[m][0]
        except Exception as e:
            logger.error(f"fetch_prices failed: {e}")
            for m in to_fetch:
                if m in _price_cache:
                    result[m] = _price_cache[m][0]

    return result

def is_price_stale(mint: str) -> bool:
    cached = _price_cache.get(mint)
    if not cached: return True
    return time.time() - cached[1] > CACHE_TTL

async def fetch_coingecko_markets(ids: list) -> dict:
    if not ids: return {}
    url = f"https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&ids={','.join(ids)}"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=10) as r:
                data = await r.json()
        out = {}
        reverse = {v: k for k, v in COINGECKO_IDS.items()}
        for row in data:
            cg_id = row.get("id")
            ticker = reverse.get(cg_id)
            if not ticker: continue
            out[ticker] = {
                "price": row.get("current_price") or 0.0,
                "change": row.get("price_change_percentage_24h") or 0.0,
                "mcap": row.get("market_cap") or 0.0,
                "vol": row.get("total_volume") or 0.0,
                "high": row.get("high_24h") or 0.0,
                "low": row.get("low_24h") or 0.0,
            }
        return out
    except Exception as e:
        logger.error(f"CoinGecko markets error: {e}")
        return {}

async def init_db():
    async with db_connect() as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, lang TEXT DEFAULT 'en', is_premium INTEGER DEFAULT 0, referred_by INTEGER, ref_count INTEGER DEFAULT 0)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, coin TEXT, mint TEXT, condition TEXT, alert_type TEXT, target_value REAL, initial_price REAL, currency TEXT, cooldown INTEGER, last_triggered TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS portfolio (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, coin TEXT, mint TEXT, amount REAL, buy_price REAL, currency TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS auto_prices (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, coin TEXT, mint TEXT, is_active INTEGER DEFAULT 1, last_sent TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS favorites (user_id INTEGER, coin TEXT, PRIMARY KEY (user_id, coin))""")
        await db.execute("""CREATE TABLE IF NOT EXISTS gift_codes (code TEXT PRIMARY KEY, days INTEGER, created_by INTEGER, used_by INTEGER, created_at TEXT, used_at TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, action TEXT, payload TEXT, created_at TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS whale_alerts (user_id INTEGER, coin TEXT, last_sent TEXT, PRIMARY KEY (user_id, coin))""")

        migrations = [
            "ALTER TABLE users ADD COLUMN premium_until TEXT",
            "ALTER TABLE users ADD COLUMN digest_enabled INTEGER DEFAULT 1",
            "ALTER TABLE users ADD COLUMN last_digest_date TEXT",
            "ALTER TABLE users ADD COLUMN is_trial INTEGER DEFAULT 0",
            "ALTER TABLE alerts ADD COLUMN is_active INTEGER DEFAULT 1",
            "ALTER TABLE alerts ADD COLUMN cooldown INTEGER DEFAULT 3600",
            "ALTER TABLE alerts ADD COLUMN extra_type TEXT",
            "ALTER TABLE alerts ADD COLUMN extra_op TEXT",
            "ALTER TABLE alerts ADD COLUMN extra_value REAL",
            "ALTER TABLE alerts ADD COLUMN extra_logic TEXT",
            "ALTER TABLE auto_prices ADD COLUMN currency TEXT DEFAULT 'USD'",
        ]
        for m in migrations:
            try: await db.execute(m)
            except: pass

        for admin_id in ADMIN_IDS:
            await db.execute(
                "INSERT INTO users (user_id, is_premium, premium_until) VALUES (?, 1, NULL) "
                "ON CONFLICT(user_id) DO UPDATE SET is_premium = 1",
                (admin_id,)
            )
        await db.commit()

TEXTS = {
    "ru": {
        "welcome": "🚀 <b>My Solana Alert Bot</b>",
        "welcome_greeting": "👋 <b>Привет, {name}!</b>",
        "welcome_sub": "Твой личный проводник в мир Solana.",
        "start_title": "🚀 <b>My Solana Alert Bot</b>",
        "start_subtitle": "📈 Отслеживай цены, создавай алерты, управляй портфелем — всё в одном месте.",
        "start_choose_lang": "🌐 <b>Выбери язык, чтобы продолжить:</b>",
        "btn_trade_tab": "📊 Торговля", "btn_profile_tab": "⚙ Профиль",
        "btn_add": "➕ Алерты", "btn_list": "📋 Мои алерты",
        "btn_portfolio": "💼 Портфель", "btn_price": "💵 Цены",
        "btn_auto": "⏱ Авто-цена", "btn_top": "🔥 Топ 24ч",
        "btn_whales": "🐋 Киты", "btn_ref": "👥 Рефералка",
        "btn_lang": "🌐 Язык", "btn_trade": "🪄 Phantom",
        "btn_premium": "⭐ Premium", "btn_gift": "🎁 Подарить",
        "btn_compare": "⚖ Сравнить", "btn_back": "⬅️ Назад",
        "btn_chart": "📈 График", "btn_refresh": "🔄 Обновить",
        "btn_settings": "⚙ Настройки", "btn_pay_now": "💳 Оплатить",
        "menu_trade_title": "📊 <b>Торговля</b>\n\n👇 Выбери раздел:",
        "menu_profile_title": "⚙ <b>Профиль</b>\n\n👇 Выбери раздел:",
        "alerts_title": "➕ <b>Алерты</b>",
        "alerts_choose_curr": "💠 <b>Выбери валюту для алерта:</b>",
        "alerts_choose_cond": "🔮 <b>Что должно произойти?</b>",
        "alerts_choose_type": "🪄 <b>Как задать цель?</b>",
        "alerts_choose_coin": "🟣 <b>Выбери монету:</b>\n\n💠 Или введи адрес (Premium).",
        "alerts_choose_cd": "⏱ <b>Как часто присылать уведомление?</b>",
        "price_prefix": "💵 <b>Цена</b>",
        "prices_title": "💵 <b>Цены</b>\n\n👇 Выбери монету:",
        "prices_choose_curr": "💠 <b>Выбери валюту или избранное:</b>",
        "auto_prefix": "⏱ <b>Авто-цена</b>",
        "auto_choose_curr": "💠 <b>Выбери валюту для Авто-цены:</b>",
        "auto_choose_coin": "🟣 <b>Выбери монету:</b>",
        "top_prefix": "🔥 <b>Топ 24ч</b>",
        "compare_prefix": "⚖ <b>Сравнение</b>",
        "premium_prefix": "⭐ <b>Premium</b>",
        "gift_prefix": "🎁 <b>Подарить Premium</b>",
        "referral_prefix": "👥 <b>Рефералка</b>",
        "settings_prefix": "⚙ <b>Настройки</b>",
        "list_prefix": "📋 <b>Твои алерты</b>",
        "portfolio_prefix": "💼 <b>Портфель</b>",
        "portfolio_add_prefix": "💼 <b>Портфель › Добавить</b>",
        "whales_prefix": "🐋 <b>Киты</b>",
        "fav_prefix": "⭐ <b>Избранное</b>",
        "fav_add_prefix": "⭐ <b>Добавить в избранное</b>",
        "fav_del_prefix": "⭐ <b>Убрать из избранного</b>",
        "choose_lang": "🌐 <b>Выбери язык:</b>",
        "lang_set": "🟣 Язык изменён!",
        "curr_usd": "🇺🇸 $ USD", "curr_eur": "🇪🇺 € EUR",
        "cond_above": "📈 Вырастет", "cond_below": "📉 Упадёт (Premium)",
        "cond_below_locked": "⚠️ <b>Алерты на падение только в Premium!</b>",
        "type_price": "💵 По цене", "type_pct": "📊 По проценту",
        "btn_custom_mint": "🔗 Ввести адрес (Premium)",
        "enter_custom_mint": "🔗 <b>Отправь Mint-адрес:</b>\n<code>DezXAZ...</code>",
        "mint_help": "❓ <b>Как найти адрес монеты?</b>\n1. Открой <a href='https://dexscreener.com/solana'>DexScreener</a>\n2. Найди монету\n3. Скопируй <b>Contract / Mint</b> — это и есть адрес\n\n📋 Пример: <code>So11111111111111111111111111111111111111112</code>",
        "invalid_mint": "❌ Неверный адрес.",
        "cd_once": "1 раз", "cd_1h": "Раз в час", "cd_5m": "Каждые 5 мин",
        "price_choice": "💵 <b>Цена {coin}: {symbol}{current_price}</b>\n\nВыбери цель:",
        "enter_manual_price": "✍️ <b>Введи цену для {coin} в {symbol}:</b>",
        "enter_pct": "📊 <b>Введи процент для {coin}:</b>",
        "invalid_num": "❌ Введи число:",
        "alert_created": "🟢 <b>Алерт создан!</b>",
        "alert_above": "📈 <b>ЦЕЛЬ ДОСТИГНУТА!</b>\n🟣 Монета: <b>{coin}</b>\n💵 Цена: <code>{symbol}{current_price}</code>\n🎯 Цель: <code>{symbol}{target}</code>",
        "alert_below": "📉 <b>ЦЕЛЬ ДОСТИГНУТА!</b>\n🟣 Монета: <b>{coin}</b>\n💵 Цена: <code>{symbol}{current_price}</code>\n🎯 Цель: <code>{symbol}{target}</code>",
        "alert_pct": "🔔 <b>ИЗМЕНЕНИЕ ЦЕНЫ!</b>\n🟣 Монета: <b>{coin}</b>\n📊 Изм: <b>{pct:.2f}%</b>\n💵 Цена: <code>{symbol}{current_price}</code>",
        "my_alerts_empty": "🔔 <b>Нет алертов</b>\n\nСоздай первый — я слежу 24/7.",
        "alert_deleted": "🗑 Удалён.",
        "all_alerts_deleted": "🗑 <b>Все алерты удалены.</b>",
        "price_title": "💵 <b>Цены</b>\n\n👇 Выбери монету:",
        "price_error": "❌ Ошибка цен.",
        "btn_favorites": "⭐ Избранное",
        "fav_title": "⭐ <b>Избранное</b>\n\nНажми на монету для деталей:",
        "fav_empty": "⭐ <b>Избранное пусто</b>\n\nДобавь монету — увидишь движение сразу.",
        "fav_add": "➕ Добавить", "fav_del": "❌ Убрать",
        "fav_added": "⭐ Добавлено!", "fav_removed": "🗑 Убрано.",
        "btn_price_custom": "🔍 Цена по адресу (Premium)",
        "price_not_found": "❌ Цена не найдена.",
        "price_by_mint_show": "🪙 <b>{coin}</b>\n━━━━━━━━━━━━━\n💵 <code>${price}</code>",
        "coin_info": "🪙 <b>{coin}</b>\n━━━━━━━━━━━━━\n💵 Цена: <code>{symbol}{price}</code>\n📊 24ч: {change}\n💰 Кап: <code>{mcap}</code>\n📊 Объём: <code>{vol}</code>\n📈 Макс: <code>{high}</code>\n📉 Мин: <code>{low}</code>",
        "top_title": "<blockquote>🏆 <b>Топ 24 часа</b></blockquote>\n<i>Самые активные монеты</i>:",
        "top_error": "❌ Ошибка данных.",
        "whales_title": "<blockquote>🐋 <b>Киты</b></blockquote>\n<i>Движения ≥5% за час</i>:",
        "whales_empty": "🌊 <b>Пока тихо</b>\n\nНет монет с движением ≥5% за час.",
        "stats_text": "<blockquote>📊 <b>Статы</b></blockquote>\n👥 Юзеров: <code>{users}</code>\n⭐ Premium: <code>{premium}</code>\n📋 Алертов: <code>{alerts}</code>\n🆕 За 24ч: <code>{new_users}</code>\n🔥 Сработало: <code>{triggered}</code>\n\n🏆 <b>Топ монет:</b>\n{top_coins}",
        "premium_sales_page": "<blockquote>⭐ <b>Premium</b></blockquote>\n\n<b>Что даёт:</b>\n♾ Безлимит алертов\n🔍 Любые монеты\n⚡️ Скорость 10 сек\n📉 Алерты на падение\n🐋 Сигналы китов\n⏱ Безлимит Авто-цен\n🔀 Мульти-условия\n⚖ Сравнение монет\n\n<b>Тарифы:</b>\n📅 Месяц — {month_price} ⭐\n📅 Год — {year_price} ⭐ <i>(экономия 33%)</i>",
        "btn_pay_month": "💳 Месяц — {price} ⭐",
        "btn_pay_year": "💳 Год — {price} ⭐ (−33%)",
        "premium_desc_month": "Premium на 30 дней",
        "premium_desc_year": "Premium на 365 дней (экономия 33%)",
        "premium_success_month": "🎉 <b>Premium на 30 дней активирован!</b>",
        "premium_success_year": "🎉 <b>Premium на 365 дней активирован!</b>",
        "trial_started": "🎁 <b>Бесплатный Premium на 24 часа!</b>",
        "premium_expires_soon": "⏰ <b>Premium истекает через 3 дня.</b> Продли:",
        "limit_reached": "⚠️ <b>Лимит алертов ({limit}).</b>\nКупи Premium!",
        "premium_already": "✅ Premium активен!",
        "ref_text": "<blockquote>👥 <b>Рефералка</b></blockquote>\n<code>{link}</code>\n\nДрузей: <b>{count}</b>",
        "portfolio_title": "💼 <b>Портфель</b>",
        "portfolio_empty": "💼 <b>Портфель пуст</b>\n\nДобавь первую монету — увидишь PnL сразу.",
        "portfolio_add": "➕ Добавить",
        "pf_choose_curr": "💠 <b>Валюта покупки:</b>",
        "pf_choose_coin": "🟣 <b>Монета:</b>",
        "pf_enter_amount": "🔢 <b>Количество:</b>",
        "pf_enter_price": "💵 <b>Цена покупки в {symbol}:</b>",
        "pf_added": "🟢 <b>Добавлено!</b>",
        "pf_deleted": "🗑 Удалено.",
        "pf_item": "📦 <b>{coin}</b>\n🔹 Куплено: {amount} по {symbol}{buy_price}\n🔸 Сейчас: {symbol}{current_price}\n📊 PnL: <b>{pnl}%</b> ({pnl_usd}{symbol})",
        "whale_alert": "<blockquote>🐋 <b>КИТ!</b></blockquote>\n<b>{coin}</b> двинулась на <b>{change}%</b> за 15 мин\n💵 <code>${price}</code>",
        "auto_price_title": "⏱ <b>Авто-цена</b>\n\nНет подписок. Выбери монету — буду присылать цену.",
        "auto_price_list": "⏱ <b>Твои Авто-цены:</b>",
        "auto_price_created": "🟢 Подписка оформлена: {coin}",
        "auto_price_msg": "<blockquote>⏱ <b>Авто-цена</b></blockquote>\n<b>{coin}</b>: <code>{symbol}{price}</code>",
        "auto_stop": "⏹ Стоп",
        "auto_stopped_msg": "⏹ Авто-цена остановлена.",
        "auto_price_deleted": "🗑 Удалено.",
        "auto_price_limit": "⚠️ Бесплатно только 1 монета.\nКупи Premium!",
        "auto_already": "⚠️ Уже подписан на {coin}.",
        "auto_add_new": "➕ Добавить",
        "auto_paused": "🔴 Выкл", "auto_active": "🟢 Вкл",
        "auto_paused_msg": "⏸ Приостановлено.",
        "auto_resumed_msg": "▶️ Возобновлено.",
        "btn_disable": "⏸ Отключить", "btn_test": "🔔 Тест",
        "btn_delete": "❌", "alert_disabled": "⏸ Отключён",
        "test_sent": "✅ Тест отправлен",
        "test_prefix": "🔔 <i>ТЕСТ</i>\n\n",
        "alert_onetime_disabled": "\n\n⚠️ <i>Одноразовый — отключён</i>",
        "list_title": "📋 <b>Твои алерты</b>\n\n",
        "list_off": " ⏸",
        "digest_title": "📊 <b>Дайджест</b>\n━━━━━━━━━━━━━\n\n",
        "digest_portfolio": "💼 <b>Портфель</b>",
        "digest_favorites": "⭐ <b>Избранное</b>",
        "digest_triggered": "🔔 <b>Сработало за сутки</b>",
        "digest_empty": "📊 <b>Пока нечего показать</b>\n\nНужен портфель, избранное или сработавший алерт.",
        "settings_title": "⚙ <b>Настройки</b>",
        "digest_on": "📊 Дайджест: 🟢 Вкл",
        "digest_off": "📊 Дайджест: 🔴 Выкл",
        "digest_test_btn": "🧪 Прислать дайджест сейчас",
        "digest_toggled_on": "🟢 Дайджест включён",
        "digest_toggled_off": "🔴 Дайджест выключен",
        "mint_not_found": "❌ Не найден",
        "compare_title": "⚖ <b>Сравнение монет</b>",
        "compare_pick_first": "⚖ <b>Сравнение</b>\n\nВыбери первую монету:",
        "compare_pick_second": "⚖ <b>Сравнение</b>\n\nПервая: <b>{first}</b>\nВыбери вторую:",
        "compare_loading": "⏳ Загружаю данные...",
        "compare_error": "❌ Не удалось загрузить данные.",
        "compare_result": "⚖ <b>{a} vs {b}</b>\n━━━━━━━━━━━━━\n\n💵 Цена\n  <b>{a}</b>: <code>${a_price}</code>\n  <b>{b}</b>: <code>${b_price}</code>\n\n📊 24ч\n  <b>{a}</b>: {a_change}\n  <b>{b}</b>: {b_change}\n\n💰 Кап\n  <b>{a}</b>: <code>{a_mcap}</code>\n  <b>{b}</b>: <code>{b_mcap}</code>\n\n📊 Объём 24ч\n  <b>{a}</b>: <code>{a_vol}</code>\n  <b>{b}</b>: <code>{b_vol}</code>",
        "gift_menu": "🎁 <b>Подарить Premium</b>\n\nКупи Premium другу — он получит ссылку-подарок.\n\nВыбери срок:",
        "gift_month": "📅 Месяц — {price} ⭐",
        "gift_year": "📅 Год — {price} ⭐",
        "gift_success": "🎁 <b>Код создан!</b>\n\nОтправь другу эту ссылку:\n<code>{link}</code>\n\nОн активирует Premium на {days} дней.",
        "gift_received": "🎁 <b>Подарок активирован!</b>\n\nPremium на {days} дней!",
        "gift_invalid": "❌ Код недействителен или уже использован.",
        "gift_self": "❌ Нельзя подарить самому себе.",
        "extra_title": "🔀 <b>Доп. условие</b> (Premium)\n\nДобавить условие на объём или кап?",
        "extra_yes": "➕ Добавить",
        "extra_no": "❌ Пропустить",
        "extra_type_volume": "📊 Объём 24ч",
        "extra_type_mcap": "💰 Капитализация",
        "extra_type_pick": "🔀 <b>Что проверяем?</b>\n\n💰 <b>Капитализация</b> — общая стоимость монеты (цена × кол-во в обращении)\n📊 <b>Объём 24ч</b> — сколько денег прошло через торги за сутки",
        "extra_op_pick": "🔀 <b>Оператор?</b>",
        "extra_op_gt": "> Больше",
        "extra_op_lt": "< Меньше",
        "extra_value_pick": "🔀 <b>Введи значение в $:</b>\nНапример: <code>5000000</code>",
        "extra_logic_pick": "🔀 <b>Логика:</b>\n(основное условие ИЛИ доп. / И)",
        "extra_logic_or": "ИЛИ (любое)",
        "extra_logic_and": "И (оба)",
        "extra_added": "🔀 Доп. условие добавлено",
        "status_premium": "⭐ Premium активен",
        "status_trial": "🎁 Триал · {hours}ч",
        "status_expired": "⏰ Premium истёк",
        "status_free": "⚪️ Free",
        "status_digest_on": "📊 Дайджест",
        "status_digest_off": "📊 Дайджест выкл",
        "status_portfolio": "💼 Портфель: <code>{value}</code> · {pnl}",
        "stale_warning": "⚠️ <i>Данные могут быть устаревшими</i>",
        "compare_btn_inline": "⚖ Сравнить",
        "more": "⋯ Ещё",
    },
    "en": {
        "welcome": "🚀 <b>My Solana Alert Bot</b>",
        "welcome_greeting": "👋 <b>Welcome, {name}!</b>",
        "welcome_sub": "Your personal guide to the Solana world.",
        "start_title": "🚀 <b>My Solana Alert Bot</b>",
        "start_subtitle": "📈 Track prices, create alerts, manage your portfolio — all in one place.",
        "start_choose_lang": "🌐 <b>Choose your language to continue:</b>",
        "btn_trade_tab": "📊 Trade", "btn_profile_tab": "⚙ Profile",
        "btn_add": "➕ Alerts", "btn_list": "📋 My alerts",
        "btn_portfolio": "💼 Portfolio", "btn_price": "💵 Prices",
        "btn_auto": "⏱ Auto-price", "btn_top": "🔥 Top 24h",
        "btn_whales": "🐋 Whales", "btn_ref": "👥 Referral",
        "btn_lang": "🌐 Language", "btn_trade": "🪄 Phantom",
        "btn_premium": "⭐ Premium", "btn_gift": "🎁 Gift",
        "btn_compare": "⚖ Compare", "btn_back": "⬅️ Back",
        "btn_chart": "📈 Chart", "btn_refresh": "🔄 Refresh",
        "btn_settings": "⚙ Settings", "btn_pay_now": "💳 Pay now",
        "menu_trade_title": "📊 <b>Trade</b>\n\n👇 Choose section:",
        "menu_profile_title": "⚙ <b>Profile</b>\n\n👇 Choose section:",
        "alerts_title": "➕ <b>Alerts</b>",
        "alerts_choose_curr": "💠 <b>Choose currency for alert:</b>",
        "alerts_choose_cond": "🔮 <b>What should happen?</b>",
        "alerts_choose_type": "🪄 <b>How to set target?</b>",
        "alerts_choose_coin": "🟣 <b>Choose coin:</b>\n\n💠 Or enter mint (Premium).",
        "alerts_choose_cd": "⏱ <b>How often to notify?</b>",
        "price_prefix": "💵 <b>Price</b>",
        "prices_title": "💵 <b>Prices</b>\n\n👇 Choose coin:",
        "prices_choose_curr": "💠 <b>Choose currency or favorites:</b>",
        "auto_prefix": "⏱ <b>Auto-price</b>",
        "auto_choose_curr": "💠 <b>Choose currency for Auto-price:</b>",
        "auto_choose_coin": "🟣 <b>Choose coin:</b>",
        "top_prefix": "🔥 <b>Top 24h</b>",
        "compare_prefix": "⚖ <b>Compare</b>",
        "premium_prefix": "⭐ <b>Premium</b>",
        "gift_prefix": "🎁 <b>Gift Premium</b>",
        "referral_prefix": "👥 <b>Referral</b>",
        "settings_prefix": "⚙ <b>Settings</b>",
        "list_prefix": "📋 <b>Your alerts</b>",
        "portfolio_prefix": "💼 <b>Portfolio</b>",
        "portfolio_add_prefix": "💼 <b>Portfolio › Add</b>",
        "whales_prefix": "🐋 <b>Whales</b>",
        "fav_prefix": "⭐ <b>Favorites</b>",
        "fav_add_prefix": "⭐ <b>Add to favorites</b>",
        "fav_del_prefix": "⭐ <b>Remove from favorites</b>",
        "choose_lang": "🌐 <b>Choose language:</b>",
        "lang_set": "🟣 Language changed!",
        "curr_usd": "🇺🇸 $ USD", "curr_eur": "🇪🇺 € EUR",
        "cond_above": "📈 Go up", "cond_below": "📉 Go down (Premium)",
        "cond_below_locked": "⚠️ <b>Down alerts are Premium only!</b>",
        "type_price": "💵 By price", "type_pct": "📊 By percent",
        "btn_custom_mint": "🔗 Enter mint (Premium)",
        "enter_custom_mint": "🔗 <b>Send mint address:</b>\n<code>DezXAZ...</code>",
        "mint_help": "❓ <b>How to find the coin address?</b>\n1. Open <a href='https://dexscreener.com/solana'>DexScreener</a>\n2. Find the coin\n3. Copy <b>Contract / Mint</b> — that's the address\n\n📋 Example: <code>So11111111111111111111111111111111111111112</code>",
        "invalid_mint": "❌ Invalid address.",
        "cd_once": "Once", "cd_1h": "Every hour", "cd_5m": "Every 5 min",
        "price_choice": "💵 <b>{coin} price: {symbol}{current_price}</b>\n\nChoose target:",
        "enter_manual_price": "✍️ <b>Enter price for {coin} in {symbol}:</b>",
        "enter_pct": "📊 <b>Enter percent for {coin}:</b>",
        "invalid_num": "❌ Enter a number:",
        "alert_created": "🟢 <b>Alert created!</b>",
        "alert_above": "📈 <b>TARGET REACHED!</b>\n🟣 Coin: <b>{coin}</b>\n💵 Price: <code>{symbol}{current_price}</code>\n🎯 Target: <code>{symbol}{target}</code>",
        "alert_below": "📉 <b>TARGET REACHED!</b>\n🟣 Coin: <b>{coin}</b>\n💵 Price: <code>{symbol}{current_price}</code>\n🎯 Target: <code>{symbol}{target}</code>",
        "alert_pct": "🔔 <b>PRICE CHANGE!</b>\n🟣 Coin: <b>{coin}</b>\n📊 Change: <b>{pct:.2f}%</b>\n💵 Price: <code>{symbol}{current_price}</code>",
        "my_alerts_empty": "🔔 <b>No alerts</b>\n\nCreate your first — I watch 24/7.",
        "alert_deleted": "🗑 Deleted.",
        "all_alerts_deleted": "🗑 <b>All alerts deleted.</b>",
        "price_title": "💵 <b>Prices</b>\n\n👇 Choose coin:",
        "price_error": "❌ Price error.",
        "btn_favorites": "⭐ Favorites",
        "fav_title": "⭐ <b>Favorites</b>\n\nTap a coin for details:",
        "fav_empty": "⭐ <b>Favorites empty</b>\n\nAdd a coin — see movement instantly.",
        "fav_add": "➕ Add", "fav_del": "❌ Remove",
        "fav_added": "⭐ Added!", "fav_removed": "🗑 Removed.",
        "btn_price_custom": "🔍 Price by mint (Premium)",
        "price_not_found": "❌ Price not found.",
        "price_by_mint_show": "🪙 <b>{coin}</b>\n━━━━━━━━━━━━━\n💵 <code>${price}</code>",
        "coin_info": "🪙 <b>{coin}</b>\n━━━━━━━━━━━━━\n💵 Price: <code>{symbol}{price}</code>\n📊 24h: {change}\n💰 Cap: <code>{mcap}</code>\n📊 Vol: <code>{vol}</code>\n📈 High: <code>{high}</code>\n📉 Low: <code>{low}</code>",
        "top_title": "<blockquote>🏆 <b>Top 24h</b></blockquote>\n<i>Most active coins</i>:",
        "top_error": "❌ Data error.",
        "whales_title": "<blockquote>🐋 <b>Whales</b></blockquote>\n<i>Moves ≥5% in 1h</i>:",
        "whales_empty": "🌊 <b>Quiet for now</b>\n\nNo coins with ≥5% move in 1h.",
        "stats_text": "<blockquote>📊 <b>Stats</b></blockquote>\n👥 Users: <code>{users}</code>\n⭐ Premium: <code>{premium}</code>\n📋 Alerts: <code>{alerts}</code>\n🆕 24h: <code>{new_users}</code>\n🔥 Triggered: <code>{triggered}</code>\n\n🏆 <b>Top coins:</b>\n{top_coins}",
        "premium_sales_page": "<blockquote>⭐ <b>Premium</b></blockquote>\n\n<b>What you get:</b>\n♾ Unlimited alerts\n🔍 Any coins\n⚡️ 10 sec speed\n📉 Down alerts\n🐋 Whale signals\n⏱ Unlimited Auto-price\n🔀 Multi-conditions\n⚖ Coin compare\n\n<b>Plans:</b>\n📅 Month — {month_price} ⭐\n📅 Year — {year_price} ⭐ <i>(save 33%)</i>",
        "btn_pay_month": "💳 Month — {price} ⭐",
        "btn_pay_year": "💳 Year — {price} ⭐ (−33%)",
        "premium_desc_month": "Premium for 30 days",
        "premium_desc_year": "Premium for 365 days (save 33%)",
        "premium_success_month": "🎉 <b>Premium 30 days activated!</b>",
        "premium_success_year": "🎉 <b>Premium 365 days activated!</b>",
        "trial_started": "🎁 <b>Free Premium for 24 hours!</b>",
        "premium_expires_soon": "⏰ <b>Premium expires in 3 days.</b> Renew:",
        "limit_reached": "⚠️ <b>Alert limit ({limit}).</b>\nBuy Premium!",
        "premium_already": "✅ Premium active!",
        "ref_text": "<blockquote>👥 <b>Referral</b></blockquote>\n<code>{link}</code>\n\nFriends: <b>{count}</b>",
        "portfolio_title": "💼 <b>Portfolio</b>",
        "portfolio_empty": "💼 <b>Portfolio empty</b>\n\nAdd your first coin — see PnL instantly.",
        "portfolio_add": "➕ Add",
        "pf_choose_curr": "💠 <b>Purchase currency:</b>",
        "pf_choose_coin": "🟣 <b>Coin:</b>",
        "pf_enter_amount": "🔢 <b>Amount:</b>",
        "pf_enter_price": "💵 <b>Buy price in {symbol}:</b>",
        "pf_added": "🟢 <b>Added!</b>",
        "pf_deleted": "🗑 Deleted.",
        "pf_item": "📦 <b>{coin}</b>\n🔹 Bought: {amount} at {symbol}{buy_price}\n🔸 Now: {symbol}{current_price}\n📊 PnL: <b>{pnl}%</b> ({pnl_usd}{symbol})",
        "whale_alert": "<blockquote>🐋 <b>WHALE!</b></blockquote>\n<b>{coin}</b> moved <b>{change}%</b> in 15 min\n💵 <code>${price}</code>",
        "auto_price_title": "⏱ <b>Auto-price</b>\n\nNo subscriptions. Pick a coin — I'll send price.",
        "auto_price_list": "⏱ <b>Your Auto-prices:</b>",
        "auto_price_created": "🟢 Subscription created: {coin}",
        "auto_price_msg": "<blockquote>⏱ <b>Auto-price</b></blockquote>\n<b>{coin}</b>: <code>{symbol}{price}</code>",
        "auto_stop": "⏹ Stop",
        "auto_stopped_msg": "⏹ Auto-price stopped.",
        "auto_price_deleted": "🗑 Deleted.",
        "auto_price_limit": "⚠️ Free: only 1 coin.\nBuy Premium!",
        "auto_already": "⚠️ Already subscribed to {coin}.",
        "auto_add_new": "➕ Add",
        "auto_paused": "🔴 Off", "auto_active": "🟢 On",
        "auto_paused_msg": "⏸ Paused.",
        "auto_resumed_msg": "▶️ Resumed.",
        "btn_disable": "⏸ Disable", "btn_test": "🔔 Test",
        "btn_delete": "❌", "alert_disabled": "⏸ Disabled",
        "test_sent": "✅ Test sent",
        "test_prefix": "🔔 <i>TEST</i>\n\n",
        "alert_onetime_disabled": "\n\n⚠️ <i>One-time — disabled</i>",
        "list_title": "📋 <b>Your alerts</b>\n\n",
        "list_off": " ⏸",
        "digest_title": "📊 <b>Digest</b>\n━━━━━━━━━━━━━\n\n",
        "digest_portfolio": "💼 <b>Portfolio</b>",
        "digest_favorites": "⭐ <b>Favorites</b>",
        "digest_triggered": "🔔 <b>Triggered in 24h</b>",
        "digest_empty": "📊 <b>Nothing to show yet</b>\n\nNeed portfolio, favorites or triggered alert.",
        "settings_title": "⚙ <b>Settings</b>",
        "digest_on": "📊 Digest: 🟢 On",
        "digest_off": "📊 Digest: 🔴 Off",
        "digest_test_btn": "🧪 Send digest now",
        "digest_toggled_on": "🟢 Digest on",
        "digest_toggled_off": "🔴 Digest off",
        "mint_not_found": "❌ Not found",
        "compare_title": "⚖ <b>Coin compare</b>",
        "compare_pick_first": "⚖ <b>Compare</b>\n\nPick first coin:",
        "compare_pick_second": "⚖ <b>Compare</b>\n\nFirst: <b>{first}</b>\nPick second:",
        "compare_loading": "⏳ Loading data...",
        "compare_error": "❌ Failed to load data.",
        "compare_result": "⚖ <b>{a} vs {b}</b>\n━━━━━━━━━━━━━\n\n💵 Price\n  <b>{a}</b>: <code>${a_price}</code>\n  <b>{b}</b>: <code>${b_price}</code>\n\n📊 24h\n  <b>{a}</b>: {a_change}\n  <b>{b}</b>: {b_change}\n\n💰 Cap\n  <b>{a}</b>: <code>{a_mcap}</code>\n  <b>{b}</b>: <code>{b_mcap}</code>\n\n📊 Vol 24h\n  <b>{a}</b>: <code>{a_vol}</code>\n  <b>{b}</b>: <code>{b_vol}</code>",
        "gift_menu": "🎁 <b>Gift Premium</b>\n\nBuy Premium for a friend — they get a gift link.\n\nChoose period:",
        "gift_month": "📅 Month — {price} ⭐",
        "gift_year": "📅 Year — {price} ⭐",
        "gift_success": "🎁 <b>Code created!</b>\n\nSend this link to your friend:\n<code>{link}</code>\n\nThey activate Premium for {days} days.",
        "gift_received": "🎁 <b>Gift activated!</b>\n\nPremium for {days} days!",
        "gift_invalid": "❌ Invalid or already used code.",
        "gift_self": "❌ You can't gift yourself.",
        "extra_title": "🔀 <b>Extra condition</b> (Premium)\n\nAdd volume or cap condition?",
        "extra_yes": "➕ Add",
        "extra_no": "❌ Skip",
        "extra_type_volume": "📊 Volume 24h",
        "extra_type_mcap": "💰 Market cap",
        "extra_type_pick": "🔀 <b>What to check?</b>\n\n💰 <b>Market cap</b> — total coin value (price × supply)\n📊 <b>Volume 24h</b> — money traded in a day",
        "extra_op_pick": "🔀 <b>Operator?</b>",
        "extra_op_gt": "> Greater",
        "extra_op_lt": "< Less",
        "extra_value_pick": "🔀 <b>Enter value in $:</b>\nExample: <code>5000000</code>",
        "extra_logic_pick": "🔀 <b>Logic:</b>\n(main OR extra / AND)",
        "extra_logic_or": "OR (any)",
        "extra_logic_and": "AND (both)",
        "extra_added": "🔀 Extra condition added",
        "status_premium": "⭐ Premium active",
        "status_trial": "🎁 Trial · {hours}h",
        "status_expired": "⏰ Premium expired",
        "status_free": "⚪️ Free",
        "status_digest_on": "📊 Digest",
        "status_digest_off": "📊 Digest off",
        "status_portfolio": "💼 Portfolio: <code>{value}</code> · {pnl}",
        "stale_warning": "⚠️ <i>Data may be stale</i>",
        "compare_btn_inline": "⚖ Compare",
        "more": "⋯ More",
    },
    "es": {
        "welcome": "🚀 <b>My Solana Alert Bot</b>",
        "welcome_greeting": "👋 <b>¡Hola, {name}!</b>",
        "welcome_sub": "Tu guía personal en el mundo Solana.",
        "start_title": "🚀 <b>My Solana Alert Bot</b>",
        "start_subtitle": "📈 Sigue precios, crea alertas, gestiona tu cartera — todo en un lugar.",
        "start_choose_lang": "🌐 <b>Elige tu idioma para continuar:</b>",
        "btn_trade_tab": "📊 Trading", "btn_profile_tab": "⚙ Perfil",
        "btn_add": "➕ Alertas", "btn_list": "📋 Mis alertas",
        "btn_portfolio": "💼 Cartera", "btn_price": "💵 Precios",
        "btn_auto": "⏱ Auto-precio", "btn_top": "🔥 Top 24h",
        "btn_whales": "🐋 Ballenas", "btn_ref": "👥 Referidos",
        "btn_lang": "🌐 Idioma", "btn_trade": "🪄 Phantom",
        "btn_premium": "⭐ Premium", "btn_gift": "🎁 Regalar",
        "btn_compare": "⚖ Comparar", "btn_back": "⬅️ Atrás",
        "btn_chart": "📈 Gráfico", "btn_refresh": "🔄 Actualizar",
        "btn_settings": "⚙ Ajustes", "btn_pay_now": "💳 Pagar",
        "menu_trade_title": "📊 <b>Trading</b>\n\n👇 Elige sección:",
        "menu_profile_title": "⚙ <b>Perfil</b>\n\n👇 Elige sección:",
        "alerts_title": "➕ <b>Alertas</b>",
        "alerts_choose_curr": "💠 <b>Elige moneda para la alerta:</b>",
        "alerts_choose_cond": "🔮 <b>¿Qué debe pasar?</b>",
        "alerts_choose_type": "🪄 <b>¿Cómo fijar objetivo?</b>",
        "alerts_choose_coin": "🟣 <b>Elige moneda:</b>\n\n💠 O ingresa mint (Premium).",
        "alerts_choose_cd": "⏱ <b>¿Cada cuánto notificar?</b>",
        "price_prefix": "💵 <b>Precio</b>",
        "prices_title": "💵 <b>Precios</b>\n\n👇 Elige moneda:",
        "prices_choose_curr": "💠 <b>Elige moneda o favoritos:</b>",
        "auto_prefix": "⏱ <b>Auto-precio</b>",
        "auto_choose_curr": "💠 <b>Elige moneda para Auto-precio:</b>",
        "auto_choose_coin": "🟣 <b>Elige moneda:</b>",
        "top_prefix": "🔥 <b>Top 24h</b>",
        "compare_prefix": "⚖ <b>Comparar</b>",
        "premium_prefix": "⭐ <b>Premium</b>",
        "gift_prefix": "🎁 <b>Regalar Premium</b>",
        "referral_prefix": "👥 <b>Referidos</b>",
        "settings_prefix": "⚙ <b>Ajustes</b>",
        "list_prefix": "📋 <b>Tus alertas</b>",
        "portfolio_prefix": "💼 <b>Cartera</b>",
        "portfolio_add_prefix": "💼 <b>Cartera › Agregar</b>",
        "whales_prefix": "🐋 <b>Ballenas</b>",
        "fav_prefix": "⭐ <b>Favoritos</b>",
        "fav_add_prefix": "⭐ <b>Agregar a favoritos</b>",
        "fav_del_prefix": "⭐ <b>Quitar de favoritos</b>",
        "choose_lang": "🌐 <b>Elige idioma:</b>",
        "lang_set": "🟣 ¡Idioma cambiado!",
        "curr_usd": "🇺🇸 $ USD", "curr_eur": "🇪🇺 € EUR",
        "cond_above": "📈 Subir", "cond_below": "📉 Bajar (Premium)",
        "cond_below_locked": "⚠️ <b>Alertas de bajada solo en Premium!</b>",
        "type_price": "💵 Por precio", "type_pct": "📊 Por porcentaje",
        "btn_custom_mint": "🔗 Ingresar mint (Premium)",
        "enter_custom_mint": "🔗 <b>Envía dirección mint:</b>\n<code>DezXAZ...</code>",
        "mint_help": "❓ <b>¿Cómo encontrar la dirección de la moneda?</b>\n1. Abre <a href='https://dexscreener.com/solana'>DexScreener</a>\n2. Encuentra la moneda\n3. Copia <b>Contract / Mint</b> — esa es la dirección\n\n📋 Ejemplo: <code>So11111111111111111111111111111111111111112</code>",
        "invalid_mint": "❌ Dirección inválida.",
        "cd_once": "Una vez", "cd_1h": "Cada hora", "cd_5m": "Cada 5 min",
        "price_choice": "💵 <b>Precio de {coin}: {symbol}{current_price}</b>\n\nElige objetivo:",
        "enter_manual_price": "✍️ <b>Ingresa precio para {coin} en {symbol}:</b>",
        "enter_pct": "📊 <b>Ingresa porcentaje para {coin}:</b>",
        "invalid_num": "❌ Ingresa un número:",
        "alert_created": "🟢 <b>¡Alerta creada!</b>",
        "alert_above": "📈 <b>¡OBJETIVO ALCANZADO!</b>\n🟣 Moneda: <b>{coin}</b>\n💵 Precio: <code>{symbol}{current_price}</code>\n🎯 Objetivo: <code>{symbol}{target}</code>",
        "alert_below": "📉 <b>¡OBJETIVO ALCANZADO!</b>\n🟣 Moneda: <b>{coin}</b>\n💵 Precio: <code>{symbol}{current_price}</code>\n🎯 Objetivo: <code>{symbol}{target}</code>",
        "alert_pct": "🔔 <b>¡CAMBIO DE PRECIO!</b>\n🟣 Moneda: <b>{coin}</b>\n📊 Cambio: <b>{pct:.2f}%</b>\n💵 Precio: <code>{symbol}{current_price}</code>",
        "my_alerts_empty": "🔔 <b>Sin alertas</b>\n\nCrea la primera — vigilo 24/7.",
        "alert_deleted": "🗑 Eliminada.",
        "all_alerts_deleted": "🗑 <b>Todas las alertas eliminadas.</b>",
        "price_title": "💵 <b>Precios</b>\n\n👇 Elige moneda:",
        "price_error": "❌ Error de precios.",
        "btn_favorites": "⭐ Favoritos",
        "fav_title": "⭐ <b>Favoritos</b>\n\nToca una moneda para detalles:",
        "fav_empty": "⭐ <b>Favoritos vacío</b>\n\nAgrega una moneda — verás el movimiento al instante.",
        "fav_add": "➕ Agregar", "fav_del": "❌ Quitar",
        "fav_added": "⭐ ¡Agregado!", "fav_removed": "🗑 Quitado.",
        "btn_price_custom": "🔍 Precio por mint (Premium)",
        "price_not_found": "❌ Precio no encontrado.",
        "price_by_mint_show": "🪙 <b>{coin}</b>\n━━━━━━━━━━━━━\n💵 <code>${price}</code>",
        "coin_info": "🪙 <b>{coin}</b>\n━━━━━━━━━━━━━\n💵 Precio: <code>{symbol}{price}</code>\n📊 24h: {change}\n💰 Cap: <code>{mcap}</code>\n📊 Vol: <code>{vol}</code>\n📈 Máx: <code>{high}</code>\n📉 Mín: <code>{low}</code>",
        "top_title": "<blockquote>🏆 <b>Top 24h</b></blockquote>\n<i>Monedas más activas</i>:",
        "top_error": "❌ Error de datos.",
        "whales_title": "<blockquote>🐋 <b>Ballenas</b></blockquote>\n<i>Movimientos ≥5% en 1h</i>:",
        "whales_empty": "🌊 <b>Todo tranquilo</b>\n\nNinguna moneda con ≥5% en 1h.",
        "stats_text": "<blockquote>📊 <b>Stats</b></blockquote>\n👥 Usuarios: <code>{users}</code>\n⭐ Premium: <code>{premium}</code>\n📋 Alertas: <code>{alerts}</code>\n🆕 24h: <code>{new_users}</code>\n🔥 Disparadas: <code>{triggered}</code>\n\n🏆 <b>Top monedas:</b>\n{top_coins}",
        "premium_sales_page": "<blockquote>⭐ <b>Premium</b></blockquote>\n\n<b>Incluye:</b>\n♾ Alertas ilimitadas\n🔍 Cualquier moneda\n⚡️ Velocidad 10 seg\n📉 Alertas de bajada\n🐋 Señales de ballenas\n⏱ Auto-precio ilimitado\n🔀 Multi-condiciones\n⚖ Comparar monedas\n\n<b>Planes:</b>\n📅 Mes — {month_price} ⭐\n📅 Año — {year_price} ⭐ <i>(ahorra 33%)</i>",
        "btn_pay_month": "💳 Mes — {price} ⭐",
        "btn_pay_year": "💳 Año — {price} ⭐ (−33%)",
        "premium_desc_month": "Premium por 30 días",
        "premium_desc_year": "Premium por 365 días (ahorra 33%)",
        "premium_success_month": "🎉 <b>¡Premium 30 días activado!</b>",
        "premium_success_year": "🎉 <b>¡Premium 365 días activado!</b>",
        "trial_started": "🎁 <b>¡Premium gratis por 24 horas!</b>",
        "premium_expires_soon": "⏰ <b>Premium expira en 3 días.</b> Renueva:",
        "limit_reached": "⚠️ <b>Límite de alertas ({limit}).</b>\n¡Compra Premium!",
        "premium_already": "✅ ¡Premium activo!",
        "ref_text": "<blockquote>👥 <b>Referidos</b></blockquote>\n<code>{link}</code>\n\nAmigos: <b>{count}</b>",
        "portfolio_title": "💼 <b>Cartera</b>",
        "portfolio_empty": "💼 <b>Cartera vacía</b>\n\nAgrega tu primera moneda — verás PnL al instante.",
        "portfolio_add": "➕ Agregar",
        "pf_choose_curr": "💠 <b>Moneda de compra:</b>",
        "pf_choose_coin": "🟣 <b>Moneda:</b>",
        "pf_enter_amount": "🔢 <b>Cantidad:</b>",
        "pf_enter_price": "💵 <b>Precio de compra en {symbol}:</b>",
        "pf_added": "🟢 <b>¡Agregado!</b>",
        "pf_deleted": "🗑 Eliminado.",
        "pf_item": "📦 <b>{coin}</b>\n🔹 Comprado: {amount} a {symbol}{buy_price}\n🔸 Ahora: {symbol}{current_price}\n📊 PnL: <b>{pnl}%</b> ({pnl_usd}{symbol})",
        "whale_alert": "<blockquote>🐋 <b>¡BALLENA!</b></blockquote>\n<b>{coin}</b> se movió <b>{change}%</b> en 15 min\n💵 <code>${price}</code>",
        "auto_price_title": "⏱ <b>Auto-precio</b>\n\nSin suscripciones. Elige moneda — enviaré precio.",
        "auto_price_list": "⏱ <b>Tus Auto-precios:</b>",
        "auto_price_created": "🟢 Suscripción creada: {coin}",
        "auto_price_msg": "<blockquote>⏱ <b>Auto-precio</b></blockquote>\n<b>{coin}</b>: <code>{symbol}{price}</code>",
        "auto_stop": "⏹ Parar",
        "auto_stopped_msg": "⏹ Auto-precio detenido.",
        "auto_price_deleted": "🗑 Eliminado.",
        "auto_price_limit": "⚠️ Gratis: solo 1 moneda.\n¡Compra Premium!",
        "auto_already": "⚠️ Ya suscrito a {coin}.",
        "auto_add_new": "➕ Agregar",
        "auto_paused": "🔴 Off", "auto_active": "🟢 On",
        "auto_paused_msg": "⏸ Pausado.",
        "auto_resumed_msg": "▶️ Reanudado.",
        "btn_disable": "⏸ Desactivar", "btn_test": "🔔 Test",
        "btn_delete": "❌", "alert_disabled": "⏸ Desactivada",
        "test_sent": "✅ Test enviado",
        "test_prefix": "🔔 <i>TEST</i>\n\n",
        "alert_onetime_disabled": "\n\n⚠️ <i>Una vez — desactivada</i>",
        "list_title": "📋 <b>Tus alertas</b>\n\n",
        "list_off": " ⏸",
        "digest_title": "📊 <b>Resumen</b>\n━━━━━━━━━━━━━\n\n",
        "digest_portfolio": "💼 <b>Cartera</b>",
        "digest_favorites": "⭐ <b>Favoritos</b>",
        "digest_triggered": "🔔 <b>Disparadas en 24h</b>",
        "digest_empty": "📊 <b>Nada que mostrar aún</b>\n\nNecesitas cartera, favoritos o alerta disparada.",
        "settings_title": "⚙ <b>Ajustes</b>",
        "digest_on": "📊 Resumen: 🟢 On",
        "digest_off": "📊 Resumen: 🔴 Off",
        "digest_test_btn": "🧪 Enviar resumen ahora",
        "digest_toggled_on": "🟢 Resumen activado",
        "digest_toggled_off": "🔴 Resumen desactivado",
        "mint_not_found": "❌ No encontrado",
        "compare_title": "⚖ <b>Comparar monedas</b>",
        "compare_pick_first": "⚖ <b>Comparar</b>\n\nElige primera moneda:",
        "compare_pick_second": "⚖ <b>Comparar</b>\n\nPrimera: <b>{first}</b>\nElige segunda:",
        "compare_loading": "⏳ Cargando datos...",
        "compare_error": "❌ No se pudieron cargar datos.",
        "compare_result": "⚖ <b>{a} vs {b}</b>\n━━━━━━━━━━━━━\n\n💵 Precio\n  <b>{a}</b>: <code>${a_price}</code>\n  <b>{b}</b>: <code>${b_price}</code>\n\n📊 24h\n  <b>{a}</b>: {a_change}\n  <b>{b}</b>: {b_change}\n\n💰 Cap\n  <b>{a}</b>: <code>{a_mcap}</code>\n  <b>{b}</b>: <code>{b_mcap}</code>\n\n📊 Vol 24h\n  <b>{a}</b>: <code>{a_vol}</code>\n  <b>{b}</b>: <code>{b_vol}</code>",
        "gift_menu": "🎁 <b>Regalar Premium</b>\n\nCompra Premium para un amigo — recibirá un enlace de regalo.\n\nElige período:",
        "gift_month": "📅 Mes — {price} ⭐",
        "gift_year": "📅 Año — {price} ⭐",
        "gift_success": "🎁 <b>¡Código creado!</b>\n\nEnvía este enlace a tu amigo:\n<code>{link}</code>\n\nActivará Premium por {days} días.",
        "gift_received": "🎁 <b>¡Regalo activado!</b>\n\n¡Premium por {days} días!",
        "gift_invalid": "❌ Código inválido o ya usado.",
        "gift_self": "❌ No puedes regalarte a ti mismo.",
        "extra_title": "🔀 <b>Condición extra</b> (Premium)\n\n¿Agregar condición de volumen o cap?",
        "extra_yes": "➕ Agregar",
        "extra_no": "❌ Saltar",
        "extra_type_volume": "📊 Volumen 24h",
        "extra_type_mcap": "💰 Capitalización",
        "extra_type_pick": "🔀 <b>¿Qué revisamos?</b>\n\n💰 <b>Capitalización</b> — valor total (precio × suministro)\n📊 <b>Volumen 24h</b> — dinero negociado en un día",
        "extra_op_pick": "🔀 <b>¿Operador?</b>",
        "extra_op_gt": "> Mayor",
        "extra_op_lt": "< Menor",
        "extra_value_pick": "🔀 <b>Ingresa valor en $:</b>\nEjemplo: <code>5000000</code>",
        "extra_logic_pick": "🔀 <b>Lógica:</b>\n(principal O extra / Y)",
        "extra_logic_or": "O (cualquiera)",
        "extra_logic_and": "Y (ambas)",
        "extra_added": "🔀 Condición extra agregada",
        "status_premium": "⭐ Premium activo",
        "status_trial": "🎁 Prueba · {hours}h",
        "status_expired": "⏰ Premium expirado",
        "status_free": "⚪️ Free",
        "status_digest_on": "📊 Resumen",
        "status_digest_off": "📊 Resumen off",
        "status_portfolio": "💼 Cartera: <code>{value}</code> · {pnl}",
        "stale_warning": "⚠️ <i>Los datos pueden estar desactualizados</i>",
        "compare_btn_inline": "⚖ Comparar",
        "more": "⋯ Más",
    }
}

for lang_code in ("ru", "es"):
    for k, v in TEXTS["en"].items():
        TEXTS[lang_code].setdefault(k, v)

async def check_auto_prices():
    async with db_connect() as db:
        async with db.execute("SELECT id, user_id, coin, mint, last_sent, currency FROM auto_prices WHERE is_active = 1") as cursor:
            subs = await cursor.fetchall()
        if not subs: return
        prices = await fetch_prices(list(set([row[3] for row in subs])))
        eur_rate = await get_eur_rate()
        now = datetime.utcnow()
        for sub_id, user_id, coin, mint, last_sent, currency in subs:
            price_usd = prices.get(mint)
            if not price_usd: continue
            if not last_sent or (now - datetime.fromisoformat(last_sent)) >= timedelta(minutes=5):
                lang = await get_user_lang(user_id)
                currency = currency or "USD"
                symbol = "$" if currency == "USD" else "€"
                price = price_usd if currency == "USD" else price_usd * eur_rate
                text = TEXTS[lang]["auto_price_msg"].format(
                    coin=dn(coin), symbol=symbol, price=format_price(price)
                )
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text=TEXTS[lang]["btn_chart"], url=f"https://dexscreener.com/solana/{mint}")],
                    [InlineKeyboardButton(text=TEXTS[lang]["auto_stop"], callback_data=f"stop_auto_{sub_id}")]
                ])
                try:
                    await bot.send_message(user_id, text, reply_markup=kb, parse_mode="HTML")
                    await db.execute("UPDATE auto_prices SET last_sent = ? WHERE id = ?", (now.isoformat(), sub_id))
                    await db.commit()
                except Exception as e:
                    logger.error(f"Auto price send error: {e}")

@dp.callback_query(F.data.startswith("stop_auto_"))
async def stop_auto_price(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    sub_id = int(callback.data.split("_")[2])
    async with db_connect() as db:
        await db.execute("UPDATE auto_prices SET is_active = 0 WHERE id = ? AND user_id = ?",
                         (sub_id, callback.from_user.id))
        await db.commit()
    await callback.answer(TEXTS[lang]["auto_stopped_msg"], show_alert=True)
    try: await callback.message.delete()
    except: pass

async def process_alerts(is_premium_check: bool):
    async with db_connect() as db:
        query = (
            "SELECT a.id, a.user_id, a.coin, a.mint, a.condition, a.alert_type, "
            "a.target_value, a.initial_price, a.currency, a.cooldown, a.last_triggered, "
            "a.extra_type, a.extra_op, a.extra_value, a.extra_logic "
            "FROM alerts a JOIN users u ON a.user_id = u.user_id "
            "WHERE u.is_premium = ? AND a.is_active = 1 "
            "AND (u.premium_until IS NULL OR u.premium_until > ?)"
        )
        async with db.execute(query, (1 if is_premium_check else 0, datetime.utcnow().isoformat())) as cursor:
            alerts = await cursor.fetchall()
        if not alerts: return
        prices_usd = await fetch_prices(list(set([row[3] for row in alerts])))
        eur_rate = await get_eur_rate()
        now = datetime.utcnow()

        extra_tickers = set()
        for a in alerts:
            if a[11]:
                t = a[2].upper()
                if t in COINGECKO_IDS:
                    extra_tickers.add(COINGECKO_IDS[t])
        extra_markets = await fetch_coingecko_markets(list(extra_tickers)) if extra_tickers else {}

        for (alert_id, user_id, coin, mint, condition, a_type, target,
             init_price, currency, cooldown, last_trig,
             extra_type, extra_op, extra_value, extra_logic) in alerts:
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
                    text = TEXTS[lang]["alert_above" if condition == "above" else "alert_below"].format(
                        coin=dn(coin), symbol=symbol,
                        current_price=format_price(current_price),
                        target=format_price(target)
                    )
            elif a_type == "percent":
                if init_price and init_price > 0:
                    pct_change = ((current_price - init_price) / init_price) * 100
                    if condition == "above" and pct_change >= target: triggered = True
                    elif condition == "below" and pct_change <= -target: triggered = True
                    if triggered:
                        text = TEXTS[lang]["alert_pct"].format(
                            coin=dn(coin), symbol=symbol,
                            current_price=format_price(current_price),
                            pct=pct_change
                        )

            extra_triggered = False
            if extra_type and extra_value and extra_op:
                mkt = extra_markets.get(coin.upper())
                if mkt:
                    field_val = mkt["vol"] if extra_type == "volume" else mkt["mcap"]
                    if extra_op == "gt" and field_val >= extra_value: extra_triggered = True
                    elif extra_op == "lt" and field_val <= extra_value: extra_triggered = True

            if extra_type:
                if extra_logic == "and":
                    triggered = triggered and extra_triggered
                else:
                    triggered = triggered or extra_triggered
                if triggered and not text:
                    mkt = extra_markets.get(coin.upper())
                    if mkt:
                        field_val = mkt["vol"] if extra_type == "volume" else mkt["mcap"]
                        field_name = "Volume" if extra_type == "volume" else "Cap"
                        text = TEXTS[lang]["alert_above"].format(
                            coin=dn(coin), symbol=symbol,
                            current_price=format_price(current_price),
                            target=format_large_num(field_val).replace("$", "")
                        ) + f"\n📊 {field_name}: <code>{format_large_num(field_val)}</code>"

            if triggered and (not last_trig or (now - datetime.fromisoformat(last_trig)) >= timedelta(seconds=cooldown)):
                is_onetime = (cooldown == 0)
                kb_buttons = [
                    [InlineKeyboardButton(text=TEXTS[lang]["btn_chart"], url=f"https://dexscreener.com/solana/{mint}")],
                    [InlineKeyboardButton(text=TEXTS[lang]["btn_disable"], callback_data=f"disable_alert_{alert_id}")]
                ]
                kb = InlineKeyboardMarkup(inline_keyboard=kb_buttons)

                if is_onetime:
                    text += TEXTS[lang]["alert_onetime_disabled"]
                    try:
                        await bot.send_message(user_id, text, reply_markup=kb, parse_mode="HTML")
                    except Exception as e:
                        logger.error(f"Alert send error: {e}")
                    await db.execute("UPDATE alerts SET is_active = 0, last_triggered = ? WHERE id = ?",
                                     (now.isoformat(), alert_id))
                    await db.commit()
                else:
                    try:
                        chart_config = {
                            "type": "sparkline",
                            "data": {"datasets": [{"data": [current_price*0.95, current_price*0.98, current_price, current_price*1.02, current_price*1.05]}]}
                        }
                        encoded = urllib.parse.quote(json.dumps(chart_config))
                        chart_url = f"https://quickchart.io/chart?c={encoded}&w=600&h=200&bkg=black&lineColor=8b5cf6"
                        await bot.send_photo(user_id, photo=chart_url, caption=text, reply_markup=kb, parse_mode="HTML")
                    except Exception as e:
                        logger.error(f"Alert photo error: {e}")
                        try: await bot.send_message(user_id, text, reply_markup=kb, parse_mode="HTML")
                        except: pass
                    await db.execute("UPDATE alerts SET last_triggered = ? WHERE id = ?", (now.isoformat(), alert_id))
                    await db.commit()

async def check_fast(): await process_alerts(True)
async def check_slow(): await process_alerts(False)

async def check_whales():
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&category=solana-ecosystem&per_page=10", timeout=10) as r:
                data = await r.json()
        now = datetime.utcnow()
        for coin in data:
            change = coin.get('price_change_percentage_1h_in_currency') or 0
            if abs(change) >= 5.0:
                sym = coin['symbol'].upper()
                async with db_connect() as db:
                    async with db.execute("SELECT user_id FROM users WHERE is_premium = 1") as cur:
                        users = await cur.fetchall()
                for (uid,) in users:
                    if not await is_user_premium(uid): continue
                    async with db_connect() as db:
                        async with db.execute("SELECT last_sent FROM whale_alerts WHERE user_id = ? AND coin = ?", (uid, sym)) as cur:
                            row = await cur.fetchone()
                    if row:
                        try:
                            if now - datetime.fromisoformat(row[0]) < timedelta(hours=2):
                                continue
                        except: pass
                    lang = await get_user_lang(uid)
                    text = TEXTS[lang]["whale_alert"].format(
                        coin=sym, change=f"{change:.2f}", price=format_price(coin['current_price'])
                    )
                    try:
                        await bot.send_message(uid, text, parse_mode="HTML")
                        async with db_connect() as db:
                            await db.execute("INSERT OR REPLACE INTO whale_alerts (user_id, coin, last_sent) VALUES (?, ?, ?)",
                                             (uid, sym, now.isoformat()))
                            await db.commit()
                    except: pass
    except Exception as e: logger.error(f"Whale error: {e}")

async def build_digest_text(user_id: int, lang: str) -> str:
    async with db_connect() as db:
        async with db.execute("SELECT coin, mint, amount, buy_price, currency FROM portfolio WHERE user_id = ?", (user_id,)) as cur:
            portfolio = await cur.fetchall()
        async with db.execute("SELECT coin FROM favorites WHERE user_id = ?", (user_id,)) as cur:
            favorites = [r[0] for r in await cur.fetchall()]
    parts = []
    if portfolio:
        try:
            mints = list(set([p[1] for p in portfolio if p[1]]))
            prices = await fetch_prices(mints)
            eur_rate = await get_eur_rate()
            total_val = 0.0; total_inv = 0.0
            for coin, mint, amount, buy_price, currency in portfolio:
                price_usd = prices.get(mint, 0)
                cur_price = price_usd if currency == "USD" else price_usd * eur_rate
                total_val += cur_price * amount
                total_inv += buy_price * amount
            pnl = total_val - total_inv
            pnl_pct = (pnl / total_inv * 100) if total_inv > 0 else 0
            emoji = "🟢" if pnl >= 0 else "🔴"
            parts.append(f"{TEXTS[lang]['digest_portfolio']}\n{emoji} {pnl_pct:+.2f}% (${pnl:+.2f})\nTotal: <code>${total_val:.2f}</code>")
        except Exception as e:
            logger.error(f"Digest portfolio error: {e}")
    if favorites:
        try:
            cg_ids = [COINGECKO_IDS.get(f) for f in favorites if COINGECKO_IDS.get(f)]
            if cg_ids:
                markets = await fetch_coingecko_markets(cg_ids)
                lines = []
                for f in favorites[:5]:
                    m = markets.get(f)
                    if not m: continue
                    change = m["change"]
                    emoji = "🟢" if change >= 0 else "🔴"
                    lines.append(f"{emoji} {dn(f)}: <b>{change:+.2f}%</b>")
                if lines:
                    parts.append(f"{TEXTS[lang]['digest_favorites']}\n" + "\n".join(lines))
        except Exception as e:
            logger.error(f"Digest favorites error: {e}")
    yesterday = (datetime.utcnow() - timedelta(hours=24)).isoformat()
    async with db_connect() as db:
        async with db.execute(
            "SELECT coin, condition, target_value, currency FROM alerts "
            "WHERE user_id = ? AND last_triggered >= ? LIMIT 5",
            (user_id, yesterday)
        ) as cur:
            triggered = await cur.fetchall()
    if triggered:
        lines = []
        for coin, cond, target, curr in triggered:
            icon = "📈" if cond == "above" else "📉"
            sym = "$" if curr == "USD" else "€"
            lines.append(f"{icon} {dn(coin)} → {sym}{format_price(target)}")
        parts.append(f"{TEXTS[lang]['digest_triggered']}\n" + "\n".join(lines))
    if not parts: return ""
    return TEXTS[lang]["digest_title"] + "\n\n".join(parts)

async def send_digest(user_id: int, force: bool = False) -> bool:
    lang = await get_user_lang(user_id)
    text = await build_digest_text(user_id, lang)
    if not text:
        if force:
            await bot.send_message(user_id, TEXTS[lang]["digest_empty"], parse_mode="HTML")
        return False
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["btn_portfolio"], callback_data="portfolio"),
         InlineKeyboardButton(text=TEXTS[lang]["btn_price"], callback_data="current_price")]
    ])
    try:
        await bot.send_message(user_id, text, reply_markup=kb, parse_mode="HTML")
        return True
    except Exception as e:
        logger.error(f"Digest send error for {user_id}: {e}")
        return False

async def check_digest():
    now = datetime.utcnow()
    if now.hour < DIGEST_HOUR_UTC: return
    today = now.date().isoformat()
    async with db_connect() as db:
        async with db.execute(
            "SELECT user_id FROM users WHERE digest_enabled = 1 "
            "AND (last_digest_date IS NULL OR last_digest_date != ?)", (today,)
        ) as cur:
            users = await cur.fetchall()
    for (uid,) in users:
        try:
            await send_digest(uid)
        finally:
            async with db_connect() as db:
                await db.execute("UPDATE users SET last_digest_date = ? WHERE user_id = ?", (today, uid))
                await db.commit()

async def check_premium_expiry():
    now = datetime.utcnow().isoformat()
    async with db_connect() as db:
        # Сбрасываем истёкший премиум
        await db.execute(
            "UPDATE users SET is_premium = 0, is_trial = 0 WHERE is_premium = 1 "
            "AND premium_until IS NOT NULL AND premium_until <= ?", (now,)
        )
        await db.commit()
    soon = (datetime.utcnow() + timedelta(days=3)).isoformat()
    async with db_connect() as db:
        async with db.execute(
            "SELECT user_id FROM users WHERE is_premium = 1 "
            "AND premium_until IS NOT NULL AND premium_until <= ? AND premium_until > ?",
            (soon, now)
        ) as cur:
            users = await cur.fetchall()
    for (uid,) in users:
        lang = await get_user_lang(uid)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["btn_pay_month"].format(price=PREMIUM_MONTH_STARS), callback_data="pay_month")]
        ])
        try: await bot.send_message(uid, TEXTS[lang]["premium_expires_soon"], reply_markup=kb, parse_mode="HTML")
        except: pass

async def get_main_kb(lang: str):
    buttons = [
        [InlineKeyboardButton(text=TEXTS[lang]["btn_trade_tab"], callback_data="menu_trade"),
         InlineKeyboardButton(text=TEXTS[lang]["btn_profile_tab"], callback_data="menu_profile")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

async def get_trade_kb(lang: str):
    buttons = [
        [InlineKeyboardButton(text=TEXTS[lang]["btn_add"], callback_data="add_alert"),
         InlineKeyboardButton(text=TEXTS[lang]["btn_list"], callback_data="list_alerts")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_price"], callback_data="current_price"),
         InlineKeyboardButton(text=TEXTS[lang]["btn_portfolio"], callback_data="portfolio")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_auto"], callback_data="auto_price_menu"),
         InlineKeyboardButton(text=TEXTS[lang]["btn_top"], callback_data="top_movers")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_whales"], callback_data="whales_menu"),
         InlineKeyboardButton(text=TEXTS[lang]["btn_compare"], callback_data="compare_start")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

async def get_profile_kb(user_id: int, lang: str):
    buttons = [
        [InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium"),
         InlineKeyboardButton(text=TEXTS[lang]["btn_gift"], callback_data="gift_menu")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_ref"], callback_data="referral"),
         InlineKeyboardButton(text=TEXTS[lang]["btn_trade"], url=AFFILIATE_LINK)],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_settings"], callback_data="settings"),
         InlineKeyboardButton(text=TEXTS[lang]["btn_lang"], callback_data="change_lang")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

async def show_main_menu(callback_or_msg, user_id: int, first_name: str, lang: str, edit: bool = True):
    status_parts = []
    prem = await get_premium_info(user_id)
    if prem["active"]:
        status_parts.append("🎁 Trial" if prem["is_trial"] else TEXTS[lang]["status_premium"])
    elif prem["until"] and prem["until"] <= datetime.utcnow():
        status_parts.append(TEXTS[lang]["status_expired"])
    else:
        status_parts.append(TEXTS[lang]["status_free"])

    async with db_connect() as db:
        async with db.execute("SELECT digest_enabled FROM users WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
            digest_on = row[0] if row else 1
    status_parts.append(TEXTS[lang]["status_digest_on"] if digest_on else TEXTS[lang]["status_digest_off"])

    portfolio_line = ""
    try:
        async with db_connect() as db:
            async with db.execute("SELECT coin, mint, amount, buy_price, currency FROM portfolio WHERE user_id = ?", (user_id,)) as cur:
                portfolio = await cur.fetchall()
        if portfolio:
            mints = list(set([p[1] for p in portfolio if p[1]]))
            prices = await fetch_prices(mints)
            eur_rate = await get_eur_rate()
            total_val = 0.0; total_inv = 0.0
            for coin, mint, amount, buy_price, currency in portfolio:
                price_usd = prices.get(mint, 0)
                cur_price = price_usd if currency == "USD" else price_usd * eur_rate
                total_val += cur_price * amount
                total_inv += buy_price * amount
            pnl = total_val - total_inv
            pnl_pct = (pnl / total_inv * 100) if total_inv > 0 else 0
            emoji = "🟢" if pnl >= 0 else "🔴"
            portfolio_line = f"\n{TEXTS[lang]['status_portfolio'].format(value=f'${total_val:.2f}', pnl=f'{emoji} {pnl_pct:+.2f}%')}"
    except Exception as e:
        logger.error(f"Portfolio in main: {e}")

    text = (
        f"{TEXTS[lang]['welcome_greeting'].format(name=first_name)}\n\n"
        f"🌐 <i>{TEXTS[lang]['welcome_sub']}</i>"
        f"{portfolio_line}\n\n"
        f"<blockquote>{' · '.join(status_parts)}</blockquote>"
    )
    kb = await get_main_kb(lang)
    if edit and hasattr(callback_or_msg, "from_user"):
        await send_styled_menu(callback_or_msg, text, kb, IMG_MAIN)
    else:
        await bot.send_photo(user_id, IMG_MAIN, caption=text, reply_markup=kb, parse_mode="HTML")

@dp.callback_query(F.data == "main_menu")
async def back_to_main(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    await show_main_menu(callback, callback.from_user.id, callback.from_user.first_name or "friend", lang)
    await callback.answer()

@dp.callback_query(F.data == "menu_trade")
async def menu_trade(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    await send_styled_menu(callback, TEXTS[lang]["menu_trade_title"], await get_trade_kb(lang), IMG_PRICE)
    await callback.answer()

@dp.callback_query(F.data == "menu_profile")
async def menu_profile(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    await send_styled_menu(callback, TEXTS[lang]["menu_profile_title"], await get_profile_kb(callback.from_user.id, lang), IMG_PROFILE)
    await callback.answer()

@dp.message(CommandStart())
async def start_cmd(message: types.Message, command: CommandObject):
    user_id = message.from_user.id
    first_name = message.from_user.first_name or "friend"
    ref_by = None
    gift_code = None
    if command.args:
        if command.args.startswith("ref_"):
            try: ref_by = int(command.args.split("_")[1])
            except: pass
        elif command.args.startswith("gift_"):
            gift_code = command.args[5:]

    async with db_connect() as db:
        async with db.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,)) as cur:
            existing = await cur.fetchone()
        if not existing:
            today = datetime.utcnow().date().isoformat()
            trial_until = (datetime.utcnow() + timedelta(hours=TRIAL_HOURS)).isoformat()
            await db.execute(
                "INSERT INTO users (user_id, lang, referred_by, is_premium, premium_until, is_trial, last_digest_date) "
                "VALUES (?, 'en', ?, 1, ?, 1, ?)",
                (user_id, ref_by, trial_until, today)
            )
            if ref_by and ref_by != user_id:
                await db.execute("UPDATE users SET ref_count = ref_count + 1 WHERE user_id = ?", (ref_by,))
            await db.commit()
            await log_event(user_id, "registered")

    if gift_code:
        async with db_connect() as db:
            async with db.execute("SELECT days, used_by FROM gift_codes WHERE code = ?", (gift_code,)) as cur:
                row = await cur.fetchone()
            if not row or row[1]:
                lang = await get_user_lang(user_id)
                await message.answer(TEXTS[lang]["gift_invalid"])
            else:
                days, _ = row
                until = (datetime.utcnow() + timedelta(days=days)).isoformat()
                await db.execute("UPDATE users SET is_premium = 1, premium_until = ?, is_trial = 0 WHERE user_id = ?", (until, user_id))
                await db.execute("UPDATE gift_codes SET used_by = ?, used_at = ? WHERE code = ?",
                                 (user_id, datetime.utcnow().isoformat(), gift_code))
                await db.commit()
                lang = await get_user_lang(user_id)
                await message.answer(TEXTS[lang]["gift_received"].format(days=days), parse_mode="HTML")
                await log_event(user_id, "gift_activated", f"days={days}")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇬🇧 English", callback_data="setlang_en")],
        [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="setlang_ru")],
        [InlineKeyboardButton(text="🇪🇸 Español", callback_data="setlang_es")]
    ])
    caption = (
        f"{TEXTS['en']['start_title']}\n"
        f"━━━━━━━━━━━━━━━━━━\n\n"
        f"👋 <b>Welcome, {first_name}!</b>\n\n"
        f"📈 Track prices & create alerts\n"
        f"💼 Manage your portfolio & PnL\n"
        f"🐋 Get whale signals\n"
        f"⚡️ Real-time Solana data\n\n"
        f"{TEXTS['en']['start_choose_lang']}"
    )
    try:
        await message.answer_photo(photo=IMG_LANG, caption=caption, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await message.answer(caption, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
    await log_event(user_id, "start_shown")

@dp.message(Command("stats"))
async def cmd_stats(message: types.Message):
    if message.from_user.id not in ADMIN_IDS: return
    lang = await get_user_lang(message.from_user.id)
    async with db_connect() as db:
        async with db.execute("SELECT COUNT(*) FROM users") as c: u = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM users WHERE is_premium = 1") as c: p = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM alerts WHERE is_active = 1") as c: a = (await c.fetchone())[0]
        yesterday = (datetime.utcnow() - timedelta(hours=24)).isoformat()
        async with db.execute("SELECT COUNT(*) FROM users WHERE user_id IN (SELECT user_id FROM events WHERE action='registered' AND created_at > ?)", (yesterday,)) as c:
            new_users = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM alerts WHERE last_triggered > ?", (yesterday,)) as c:
            triggered = (await c.fetchone())[0]
        async with db.execute("SELECT coin, COUNT(*) FROM alerts GROUP BY coin ORDER BY COUNT(*) DESC LIMIT 5") as c:
            top_coins = await c.fetchall()
    top_str = "\n".join([f"  {coin}: {cnt}" for coin, cnt in top_coins]) or "—"
    await message.answer(TEXTS[lang]["stats_text"].format(
        users=u, premium=p, alerts=a, new_users=new_users, triggered=triggered, top_coins=top_str
    ), parse_mode="HTML")

@dp.message(Command("give_premium"))
async def give_premium(message: types.Message):
    if message.from_user.id not in ADMIN_IDS: return
    try:
        target_id = int(message.text.split()[1])
        async with db_connect() as db:
            await db.execute("UPDATE users SET is_premium = 1, premium_until = NULL, is_trial = 0 WHERE user_id = ?", (target_id,))
            await db.commit()
        await message.answer(f"✅ Lifetime Premium → {target_id}")
    except:
        await message.answer("❌ /give_premium <user_id>")

@dp.callback_query(F.data == "whales_menu")
async def whales_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&category=solana-ecosystem&per_page=15", timeout=10) as r:
                data = await r.json()
        movers = [(c, c.get("price_change_percentage_1h_in_currency") or 0) for c in data]
        movers = [(c, ch) for c, ch in movers if abs(ch) >= 5.0]
        if not movers:
            text = f"{TEXTS[lang]['whales_prefix']}\n\n{TEXTS[lang]['whales_empty']}"
        else:
            text = f"{TEXTS[lang]['whales_prefix']}\n━━━━━━━━━━━━━\n\n{TEXTS[lang]['whales_title']}\n\n"
            for c, ch in movers[:10]:
                icon = "🚀" if ch > 0 else "🩸"
                text += f"{icon} <b>{c['symbol'].upper()}</b> — <b>{ch:+.2f}%</b>\n💵 <code>${format_price(c.get('current_price') or 0)}</code>\n\n"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["btn_refresh"], callback_data="whales_menu")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
        ])
        await send_styled_menu(callback, text, kb, IMG_WHALES)
        await callback.answer()
    except Exception as e:
        logger.error(f"whales_menu error: {e}")
        await callback.answer("⚠️ Try again later.", show_alert=True)

@dp.callback_query(F.data == "add_alert")
async def add_alert_start(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    limit = await get_max_alerts(callback.from_user.id)
    async with db_connect() as db:
        async with db.execute("SELECT COUNT(*) FROM alerts WHERE user_id = ? AND is_active = 1", (callback.from_user.id,)) as cur:
            if (await cur.fetchone())[0] >= limit:
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")],
                    [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
                ])
                await send_styled_menu(callback, TEXTS[lang]["limit_reached"].format(limit=limit), kb, IMG_ALERTS)
                await callback.answer(); return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["curr_usd"], callback_data="curr_USD"),
         InlineKeyboardButton(text=TEXTS[lang]["curr_eur"], callback_data="curr_EUR")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
    ])
    await send_styled_menu(callback, f"{TEXTS[lang]['alerts_title']}\n\n{TEXTS[lang]['alerts_choose_curr']}", kb, IMG_ALERTS)
    await state.set_state(AlertState.waiting_for_currency); await callback.answer()

@dp.callback_query(AlertState.waiting_for_currency, F.data.startswith("curr_"))
async def process_currency(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    await state.update_data(currency=callback.data.split("_")[1])
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["cond_above"], callback_data="cond_above")],
        [InlineKeyboardButton(text=TEXTS[lang]["cond_below"], callback_data="cond_below")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
    ])
    await send_styled_menu(callback, f"{TEXTS[lang]['alerts_title']}\n\n{TEXTS[lang]['alerts_choose_cond']}", kb, IMG_ALERTS)
    await state.set_state(AlertState.waiting_for_condition); await callback.answer()

@dp.callback_query(AlertState.waiting_for_condition, F.data.startswith("cond_"))
async def process_condition(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    cond = callback.data.split("_")[1]
    if cond == "below" and not await is_user_premium(callback.from_user.id):
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
        ])
        await send_styled_menu(callback, TEXTS[lang]["cond_below_locked"], kb, IMG_ALERTS)
        await callback.answer(); return
    await state.update_data(condition=cond)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["type_price"], callback_data="type_price")],
        [InlineKeyboardButton(text=TEXTS[lang]["type_pct"], callback_data="type_percent")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
    ])
    await send_styled_menu(callback, f"{TEXTS[lang]['alerts_title']}\n\n{TEXTS[lang]['alerts_choose_type']}", kb, IMG_ALERTS)
    await state.set_state(AlertState.waiting_for_type); await callback.answer()

def get_coin_selection_kb(prefix: str, lang: str):
    buttons = [
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {dn(c)}", callback_data=f"{prefix}_pick_{c}")
         for c in ["SOL", "JUP", "BTC", "ETH"]],
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {dn(c)}", callback_data=f"{prefix}_pick_{c}")
         for c in ["TRUMP", "GRAM", "BONK", "WIF"]],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_custom_mint"], callback_data=f"{prefix}_pick_custom")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

@dp.callback_query(AlertState.waiting_for_type, F.data.startswith("type_"))
async def process_type(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    await state.update_data(alert_type=callback.data.split("_")[1])
    await send_styled_menu(callback, f"{TEXTS[lang]['alerts_title']}\n\n{TEXTS[lang]['alerts_choose_coin']}", get_coin_selection_kb("alert", lang), IMG_ALERTS)
    await state.set_state(AlertState.waiting_for_coin); await callback.answer()

@dp.callback_query(AlertState.waiting_for_coin, F.data.startswith("alert_pick_"))
async def alert_pick_coin(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    choice = callback.data.split("_")[2]
    if choice == "custom":
        if not await is_user_premium(callback.from_user.id):
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")],
                [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
            ])
            await send_styled_menu(callback, TEXTS[lang]["cond_below_locked"], kb, IMG_ALERTS)
            await callback.answer(); return
        try: await callback.message.delete()
        except: pass
        msg = await callback.message.answer(
            f"{TEXTS[lang]['enter_custom_mint']}\n\n{TEXTS[lang]['mint_help']}",
            parse_mode="HTML", disable_web_page_preview=True
        )
        await state.update_data(prompt_msg_id=msg.message_id)
        await state.set_state(AlertState.waiting_for_custom_mint)
    else:
        await state.update_data(coin=choice, mint=DEFAULT_TOKENS[choice])
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["cd_once"], callback_data="cd_0"),
             InlineKeyboardButton(text=TEXTS[lang]["cd_1h"], callback_data="cd_3600")],
            [InlineKeyboardButton(text=TEXTS[lang]["cd_5m"], callback_data="cd_300")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
        ])
        await send_styled_menu(callback, f"{TEXTS[lang]['alerts_title']}\n\n{TEXTS[lang]['alerts_choose_cd']}", kb, IMG_ALERTS)
        await state.set_state(AlertState.waiting_for_cooldown)
    await callback.answer()

@dp.callback_query(AlertState.waiting_for_cooldown, F.data.startswith("cd_"))
async def process_cooldown(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    cooldown = int(callback.data.split("_")[1])
    await state.update_data(cooldown=cooldown)
    data = await state.get_data()
    symbol = "$" if data["currency"] == "USD" else "€"
    choice = data["coin"]

    if data["alert_type"] == "price":
        prices = await fetch_prices([DEFAULT_TOKENS[choice]])
        current_price = prices.get(DEFAULT_TOKENS[choice], 0)
        if data["currency"] == "EUR": current_price = current_price * await get_eur_rate()
        if current_price <= 0:
            await callback.answer(TEXTS[lang]["price_error"], show_alert=True); return
        await state.update_data(initial_price=current_price)
        p1_up = current_price * 1.01; p5_up = current_price * 1.05
        p1_down = current_price * 0.99; p5_down = current_price * 0.95
        text = f"{TEXTS[lang]['price_prefix']}\n\n" + TEXTS[lang]["price_choice"].format(coin=dn(choice), symbol=symbol, current_price=format_price(current_price))
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"🟢 +1% ({symbol}{format_price(p1_up)})", callback_data=f"qp_{choice}_1"),
             InlineKeyboardButton(text=f"🟢 +5% ({symbol}{format_price(p5_up)})", callback_data=f"qp_{choice}_5")],
            [InlineKeyboardButton(text=f"🔴 -1% ({symbol}{format_price(p1_down)})", callback_data=f"qp_{choice}_-1"),
             InlineKeyboardButton(text=f"🔴 -5% ({symbol}{format_price(p5_down)})", callback_data=f"qp_{choice}_-5")],
            [InlineKeyboardButton(text="✍️", callback_data="manual_price")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
        ])
        try: await callback.message.delete()
        except: pass
        msg = await callback.message.answer(text, reply_markup=kb, parse_mode="HTML")
        await state.update_data(prompt_msg_id=msg.message_id)
        await state.set_state(AlertState.waiting_for_manual_price)
    else:
        prices = await fetch_prices([DEFAULT_TOKENS[choice]])
        current_price = prices.get(DEFAULT_TOKENS[choice], 0)
        if data["currency"] == "EUR": current_price = current_price * await get_eur_rate()
        await state.update_data(initial_price=current_price)
        try: await callback.message.delete()
        except: pass
        msg = await callback.message.answer(TEXTS[lang]["enter_pct"].format(coin=dn(choice)), parse_mode="HTML")
        await state.update_data(prompt_msg_id=msg.message_id)
        await state.set_state(AlertState.waiting_for_manual_price)
    await callback.answer()

async def _save_alert_and_return(user_id: int, lang: str, data: dict, callback: CallbackQuery = None, message: types.Message = None):
    async with db_connect() as db:
        await db.execute(
            "INSERT INTO alerts (user_id, coin, mint, condition, alert_type, target_value, initial_price, currency, cooldown, is_active, extra_type, extra_op, extra_value, extra_logic) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)",
            (user_id, data["coin"], data["mint"], data["condition"], data["alert_type"],
             data["target_value"], data.get("initial_price", 0), data["currency"], data.get("cooldown", 3600),
             data.get("extra_type"), data.get("extra_op"), data.get("extra_value"), data.get("extra_logic"))
        )
        await db.commit()
    await log_event(user_id, "alert_created", f"coin={data['coin']} type={data['alert_type']}")
    text = TEXTS[lang]["alert_created"]
    kb = await get_trade_kb(lang)
    if callback:
        await bot.send_photo(user_id, IMG_ALERTS, caption=text, reply_markup=kb, parse_mode="HTML")
    elif message:
        await message.answer_photo(photo=IMG_ALERTS, caption=text, reply_markup=kb, parse_mode="HTML")

@dp.callback_query(F.data.startswith("qp_"))
async def process_quick_price(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    parts = callback.data.split("_")
    coin = parts[1]; percent = int(parts[2])
    data = await state.get_data()
    mint = data["mint"]; currency = data["currency"]
    prices = await fetch_prices([mint])
    current_price = prices.get(mint, 0)
    if currency == "EUR": current_price = current_price * await get_eur_rate()
    target = current_price * (1 + percent / 100)
    await state.update_data(target_value=target, initial_price=current_price)
    try: await callback.message.delete()
    except: pass
    if await is_user_premium(callback.from_user.id) and coin.upper() in COINGECKO_IDS:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["extra_yes"], callback_data="extra_yes"),
             InlineKeyboardButton(text=TEXTS[lang]["extra_no"], callback_data="extra_no")]
        ])
        msg = await callback.message.answer(TEXTS[lang]["extra_title"], reply_markup=kb, parse_mode="HTML")
        await state.update_data(prompt_msg_id=msg.message_id)
        await state.set_state(AlertState.waiting_for_extra_type)
    else:
        await _save_alert_and_return(callback.from_user.id, lang, await state.get_data(), callback=callback)
        await state.clear()
    await callback.answer()

@dp.callback_query(F.data == "manual_price")
async def ask_manual_price(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    data = await state.get_data()
    symbol = "$" if data["currency"] == "USD" else "€"
    try: await callback.message.delete()
    except: pass
    msg = await callback.message.answer(TEXTS[lang]["enter_manual_price"].format(coin=dn(data["coin"]), symbol=symbol), parse_mode="HTML")
    await state.update_data(prompt_msg_id=msg.message_id)
    await callback.answer()

@dp.message(AlertState.waiting_for_manual_price)
async def process_manual_price(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    try: val = float(message.text.replace(",", "."))
    except: await message.answer(TEXTS[lang]["invalid_num"]); return
    data = await state.get_data()
    await cleanup_msgs(message.chat.id, data.get("prompt_msg_id"), message.message_id)
    await state.update_data(target_value=val)
    if await is_user_premium(message.from_user.id) and data.get("coin", "").upper() in COINGECKO_IDS:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["extra_yes"], callback_data="extra_yes"),
             InlineKeyboardButton(text=TEXTS[lang]["extra_no"], callback_data="extra_no")]
        ])
        msg = await message.answer(TEXTS[lang]["extra_title"], reply_markup=kb, parse_mode="HTML")
        await state.update_data(prompt_msg_id=msg.message_id)
        await state.set_state(AlertState.waiting_for_extra_type)
    else:
        await _save_alert_and_return(message.from_user.id, lang, await state.get_data(), message=message)
        await state.clear()

@dp.message(AlertState.waiting_for_custom_mint)
async def process_custom_mint_alert(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    mint = message.text.strip()
    if not BASE58_RE.match(mint):
        await message.answer(TEXTS[lang]["invalid_mint"]); return
    data = await state.get_data()
    await cleanup_msgs(message.chat.id, data.get("prompt_msg_id"), message.message_id)
    prices = await fetch_prices([mint])
    if mint not in prices:
        await message.answer(TEXTS[lang]["price_not_found"]); return
    coin = mint[:6] + "..."
    await state.update_data(coin=coin, mint=mint, initial_price=prices[mint])
    symbol = "$" if data["currency"] == "USD" else "€"
    if data["alert_type"] == "price":
        msg = await message.answer(TEXTS[lang]["enter_manual_price"].format(coin=coin, symbol=symbol), parse_mode="HTML")
    else:
        msg = await message.answer(TEXTS[lang]["enter_pct"].format(coin=coin), parse_mode="HTML")
    await state.update_data(prompt_msg_id=msg.message_id)
    await state.set_state(AlertState.waiting_for_manual_price)

@dp.callback_query(AlertState.waiting_for_extra_type, F.data == "extra_no")
async def extra_no(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    try: await callback.message.delete()
    except: pass
    data = await state.get_data()
    await _save_alert_and_return(callback.from_user.id, lang, data, callback=callback)
    await state.clear(); await callback.answer()

@dp.callback_query(AlertState.waiting_for_extra_type, F.data == "extra_yes")
async def extra_yes(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["extra_type_volume"], callback_data="extra_t_volume"),
         InlineKeyboardButton(text=TEXTS[lang]["extra_type_mcap"], callback_data="extra_t_mcap")]
    ])
    try: await callback.message.delete()
    except: pass
    msg = await callback.message.answer(TEXTS[lang]["extra_type_pick"], reply_markup=kb, parse_mode="HTML")
    await state.update_data(prompt_msg_id=msg.message_id)
    await state.set_state(AlertState.waiting_for_extra_op)
    await callback.answer()

@dp.callback_query(AlertState.waiting_for_extra_op, F.data.startswith("extra_t_"))
async def extra_pick_type(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    etype = callback.data.split("_")[2]
    await state.update_data(extra_type=etype)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["extra_op_gt"], callback_data="extra_op_gt"),
         InlineKeyboardButton(text=TEXTS[lang]["extra_op_lt"], callback_data="extra_op_lt")]
    ])
    try: await callback.message.delete()
    except: pass
    msg = await callback.message.answer(TEXTS[lang]["extra_op_pick"], reply_markup=kb, parse_mode="HTML")
    await state.update_data(prompt_msg_id=msg.message_id)
    await callback.answer()

@dp.callback_query(AlertState.waiting_for_extra_op, F.data.startswith("extra_op_"))
async def extra_pick_op(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    op = callback.data.split("_")[2]
    await state.update_data(extra_op=op)
    try: await callback.message.delete()
    except: pass
    msg = await callback.message.answer(TEXTS[lang]["extra_value_pick"], parse_mode="HTML")
    await state.update_data(prompt_msg_id=msg.message_id)
    await state.set_state(AlertState.waiting_for_extra_value)
    await callback.answer()

@dp.message(AlertState.waiting_for_extra_value)
async def extra_value_input(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    try: val = float(message.text.replace(",", ".").replace("$", "").replace(" ", ""))
    except: await message.answer(TEXTS[lang]["invalid_num"]); return
    data = await state.get_data()
    await cleanup_msgs(message.chat.id, data.get("prompt_msg_id"), message.message_id)
    await state.update_data(extra_value=val)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["extra_logic_or"], callback_data="extra_l_or"),
         InlineKeyboardButton(text=TEXTS[lang]["extra_logic_and"], callback_data="extra_l_and")]
    ])
    msg = await message.answer(TEXTS[lang]["extra_logic_pick"], reply_markup=kb, parse_mode="HTML")
    await state.update_data(prompt_msg_id=msg.message_id)
    await state.set_state(AlertState.waiting_for_extra_logic)

@dp.callback_query(AlertState.waiting_for_extra_logic, F.data.startswith("extra_l_"))
async def extra_pick_logic(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    logic = callback.data.split("_")[2]
    await state.update_data(extra_logic=logic)
    try: await callback.message.delete()
    except: pass
    data = await state.get_data()
    await _save_alert_and_return(callback.from_user.id, lang, data, callback=callback)
    await state.clear(); await callback.answer()

@dp.callback_query(F.data == "list_alerts")
async def list_alerts(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    async with db_connect() as db:
        async with db.execute(
            "SELECT id, coin, mint, condition, alert_type, target_value, initial_price, currency, is_active "
            "FROM alerts WHERE user_id = ? ORDER BY is_active DESC, id DESC",
            (callback.from_user.id,)
        ) as cur:
            alerts = await cur.fetchall()
    try: await callback.message.delete()
    except: pass
    if not alerts:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]])
        await callback.message.answer_photo(IMG_ALERTS, caption=TEXTS[lang]["my_alerts_empty"], reply_markup=kb, parse_mode="HTML")
        await callback.answer(); return
    mints = list(set([a[2] for a in alerts if a[2]]))
    prices = await fetch_prices(mints)
    eur_rate = await get_eur_rate()
    text = TEXTS[lang]["list_title"]
    buttons = []
    for idx, (a_id, coin, mint, cond, a_type, val, init, curr, is_active) in enumerate(alerts, 1):
        icon = "📈" if cond == "above" else "📉"
        unit = "%" if a_type == "percent" else ("$" if curr == "USD" else "€")
        val_str = f"{val:.2f}" if a_type == "percent" else format_price(val)
        status = "" if is_active == 1 else TEXTS[lang]["list_off"]
        bar = ""
        try:
            p_usd = prices.get(mint, 0)
            cur_price = p_usd if curr == "USD" else p_usd * eur_rate
            if cur_price > 0:
                pct = calc_progress(a_type, cond, init or 0, cur_price, val)
                bar = f"\n   {progress_bar(pct)}"
        except: pass
        text += f"{idx}. {icon} <b>{dn(coin)}</b> → {unit}{val_str}{status}{bar}\n\n"
        buttons.append([
            InlineKeyboardButton(text=f"{TEXTS[lang]['btn_test']} {idx}", callback_data=f"test_alert_{a_id}"),
            InlineKeyboardButton(text=TEXTS[lang]["btn_delete"], callback_data=f"del_alert_{a_id}")
        ])
    buttons.append([InlineKeyboardButton(text="🗑", callback_data="del_all_alerts")])
    buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")])
    await callback.message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data.startswith("test_alert_"))
async def test_alert(callback: CallbackQuery):
    a_id = int(callback.data.split("_")[2])
    async with db_connect() as db:
        async with db.execute("SELECT coin, mint, condition, alert_type, target_value, currency FROM alerts WHERE id = ? AND user_id = ?",
                              (a_id, callback.from_user.id)) as cur:
            row = await cur.fetchone()
    if not row:
        await callback.answer(TEXTS["en"]["mint_not_found"], show_alert=True); return
    coin, mint, cond, a_type, target, curr = row
    lang = await get_user_lang(callback.from_user.id)
    symbol = "$" if curr == "USD" else "€"
    prices = await fetch_prices([mint])
    current_price = prices.get(mint, 0)
    if curr == "EUR": current_price = current_price * await get_eur_rate()
    if a_type == "price":
        key = "alert_above" if cond == "above" else "alert_below"
        text = TEXTS[lang][key].format(coin=dn(coin), symbol=symbol, current_price=format_price(current_price), target=format_price(target))
    else:
        text = TEXTS[lang]["alert_pct"].format(coin=dn(coin), symbol=symbol, current_price=format_price(current_price), pct=0)
    text = TEXTS[lang]["test_prefix"] + text
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=TEXTS[lang]["btn_chart"], url=f"https://dexscreener.com/solana/{mint}")]])
    await bot.send_message(callback.from_user.id, text, reply_markup=kb, parse_mode="HTML")
    await callback.answer(TEXTS[lang]["test_sent"])

@dp.callback_query(F.data.startswith("del_alert_"))
async def delete_alert(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    a_id = int(callback.data.split("_")[2])
    async with db_connect() as db:
        await db.execute("DELETE FROM alerts WHERE id = ? AND user_id = ?", (a_id, callback.from_user.id))
        await db.commit()
    try: await callback.message.delete()
    except: pass
    await callback.message.answer(TEXTS[lang]["alert_deleted"], parse_mode="HTML"); await callback.answer()

@dp.callback_query(F.data.startswith("disable_alert_"))
async def disable_alert(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    a_id = int(callback.data.split("_")[2])
    async with db_connect() as db:
        await db.execute("UPDATE alerts SET is_active = 0 WHERE id = ? AND user_id = ?", (a_id, callback.from_user.id))
        await db.commit()
    await callback.answer(TEXTS[lang]["alert_disabled"], show_alert=True)
    try: await callback.message.edit_reply_markup(reply_markup=None)
    except: pass

@dp.callback_query(F.data == "del_all_alerts")
async def delete_all_alerts(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    async with db_connect() as db:
        await db.execute("DELETE FROM alerts WHERE user_id = ?", (callback.from_user.id,))
        await db.commit()
    try: await callback.message.delete()
    except: pass
    await callback.message.answer(TEXTS[lang]["all_alerts_deleted"], parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "current_price")
async def current_price_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    buttons = [
        [InlineKeyboardButton(text="🇺🇸 $ USD", callback_data="price_curr_USD"),
         InlineKeyboardButton(text="🇪🇺 € EUR", callback_data="price_curr_EUR")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_favorites"], callback_data="fav_list")]
    ]
    if await is_user_premium(callback.from_user.id):
        buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_price_custom"], callback_data="price_custom")])
    buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")])
    await send_styled_menu(callback, TEXTS[lang]["prices_choose_curr"], InlineKeyboardMarkup(inline_keyboard=buttons), IMG_PRICE)
    await callback.answer()

@dp.callback_query(F.data.startswith("price_curr_"))
async def show_current_prices(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    buttons = []
    row = []
    for ticker in DEFAULT_TOKENS.keys():
        row.append(InlineKeyboardButton(text=f"{COIN_EMOJIS.get(ticker, '🪙')} {dn(ticker)}", callback_data=f"info_{ticker}"))
        if len(row) == 2: buttons.append(row); row = []
    if row: buttons.append(row)
    buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="current_price")])
    await send_styled_menu(callback, TEXTS[lang]["prices_title"], InlineKeyboardMarkup(inline_keyboard=buttons), IMG_PRICE)
    await callback.answer()

@dp.callback_query(F.data == "fav_list")
async def show_favorites(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    async with db_connect() as db:
        async with db.execute("SELECT coin FROM favorites WHERE user_id = ?", (callback.from_user.id,)) as cur:
            favs = [r[0] for r in await cur.fetchall()]
    buttons = []
    if favs:
        cg_ids = [COINGECKO_IDS.get(f) for f in favs if COINGECKO_IDS.get(f)]
        markets = await fetch_coingecko_markets(cg_ids) if cg_ids else {}
        row = []
        for coin in favs:
            m = markets.get(coin)
            if m:
                ch = m["change"]; emoji_ch = "🟢" if ch >= 0 else "🔴"
                label = f"{COIN_EMOJIS.get(coin, '🪙')} {dn(coin)} ${format_price(m['price'])} {emoji_ch}{ch:+.1f}%"
            else:
                label = f"{COIN_EMOJIS.get(coin, '🪙')} {dn(coin)}"
            row.append(InlineKeyboardButton(text=label, callback_data=f"info_{coin}"))
            if len(row) == 1: buttons.append(row); row = []
        if row: buttons.append(row)
    buttons.append([InlineKeyboardButton(text=TEXTS[lang]["fav_add"], callback_data="fav_add_menu"),
                    InlineKeyboardButton(text=TEXTS[lang]["fav_del"], callback_data="fav_del_menu")])
    buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="current_price")])
    text = TEXTS[lang]["fav_title"] if favs else TEXTS[lang]["fav_empty"]
    await send_styled_menu(callback, text, InlineKeyboardMarkup(inline_keyboard=buttons), IMG_PRICE)
    await callback.answer()

@dp.callback_query(F.data == "fav_add_menu")
async def fav_add_menu(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    async with db_connect() as db:
        async with db.execute("SELECT coin FROM favorites WHERE user_id = ?", (callback.from_user.id,)) as cur:
            existing = [r[0] for r in await cur.fetchall()]
    buttons = []; row = []
    for ticker in DEFAULT_TOKENS.keys():
        if ticker in existing: continue
        row.append(InlineKeyboardButton(text=f"{COIN_EMOJIS.get(ticker, '🪙')} {dn(ticker)}", callback_data=f"fav_add_{ticker}"))
        if len(row) == 2: buttons.append(row); row = []
    if row: buttons.append(row)
    buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="fav_list")])
    await send_styled_menu(callback, TEXTS[lang]["fav_add_prefix"], InlineKeyboardMarkup(inline_keyboard=buttons), IMG_PRICE)
    await callback.answer()

@dp.callback_query(F.data.startswith("fav_add_"))
async def fav_add(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    coin = callback.data.split("_")[2]
    async with db_connect() as db:
        await db.execute("INSERT OR IGNORE INTO favorites (user_id, coin) VALUES (?, ?)", (callback.from_user.id, coin))
        await db.commit()
    await callback.answer(TEXTS[lang]["fav_added"], show_alert=True)
    await show_favorites(callback)

@dp.callback_query(F.data == "fav_del_menu")
async def fav_del_menu(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    async with db_connect() as db:
        async with db.execute("SELECT coin FROM favorites WHERE user_id = ?", (callback.from_user.id,)) as cur:
            existing = [r[0] for r in await cur.fetchall()]
    if not existing:
        await callback.answer(TEXTS[lang]["fav_empty"], show_alert=True); return
    buttons = []; row = []
    for ticker in existing:
        row.append(InlineKeyboardButton(text=f"{COIN_EMOJIS.get(ticker, '🪙')} {dn(ticker)}", callback_data=f"fav_del_{ticker}"))
        if len(row) == 2: buttons.append(row); row = []
    if row: buttons.append(row)
    buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="fav_list")])
    await send_styled_menu(callback, TEXTS[lang]["fav_del_prefix"], InlineKeyboardMarkup(inline_keyboard=buttons), IMG_PRICE)
    await callback.answer()

@dp.callback_query(F.data.startswith("fav_del_"))
async def fav_del(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    coin = callback.data.split("_")[2]
    async with db_connect() as db:
        await db.execute("DELETE FROM favorites WHERE user_id = ? AND coin = ?", (callback.from_user.id, coin))
        await db.commit()
    await callback.answer(TEXTS[lang]["fav_removed"], show_alert=True)
    await show_favorites(callback)

@dp.callback_query(F.data == "price_custom")
async def price_by_mint_start(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    if not await is_user_premium(callback.from_user.id):
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="current_price")]
        ])
        await send_styled_menu(callback, TEXTS[lang]["cond_below_locked"], kb, IMG_PRICE)
        await callback.answer(); return
    try: await callback.message.delete()
    except: pass
    msg = await callback.message.answer(
        f"{TEXTS[lang]['enter_custom_mint']}\n\n{TEXTS[lang]['mint_help']}",
        parse_mode="HTML", disable_web_page_preview=True
    )
    await state.update_data(prompt_msg_id=msg.message_id)
    await state.set_state(PriceByMintState.waiting_for_mint)
    await callback.answer()

@dp.message(PriceByMintState.waiting_for_mint)
async def price_by_mint_input(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    mint = message.text.strip()
    if not BASE58_RE.match(mint):
        await message.answer(TEXTS[lang]["invalid_mint"]); return
    data = await state.get_data()
    await cleanup_msgs(message.chat.id, data.get("prompt_msg_id"), message.message_id)
    prices = await fetch_prices([mint])
    if mint not in prices:
        await message.answer(TEXTS[lang]["price_not_found"]); return
    price = prices[mint]
    text = TEXTS[lang]["price_by_mint_show"].format(coin=f"{mint[:6]}...{mint[-4:]}", price=format_price(price))
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["btn_chart"], url=f"https://dexscreener.com/solana/{mint}")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="current_price")]
    ])
    await message.answer(text, reply_markup=kb, parse_mode="HTML")
    await state.clear()

@dp.callback_query(F.data.startswith("info_"))
async def show_coin_info(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    ticker = callback.data.split("_")[1]
    cg_id = COINGECKO_IDS.get(ticker)
    if not cg_id:
        await callback.answer(TEXTS[lang]["price_not_found"], show_alert=True); return
    try:
        markets = await fetch_coingecko_markets([cg_id])
        m = markets.get(ticker)
        if not m:
            await callback.answer("❌", show_alert=True); return
        price = m["price"]; change = m["change"]
        mcap = format_large_num(m["mcap"]); vol = format_large_num(m["vol"])
        high = format_price(m["high"] or price); low = format_price(m["low"] or price)
        chart_config = {"type": "sparkline", "data": {"datasets": [{"data": [price*0.95, price*0.98, price, price*1.02, price*1.05]}]}}
        encoded = urllib.parse.quote(json.dumps(chart_config))
        chart_url = f"https://quickchart.io/chart?c={encoded}&w=600&h=200&bkg=black&lineColor=8b5cf6"
        text = TEXTS[lang]["coin_info"].format(coin=dn(ticker), symbol="$", price=format_price(price), change=format_change(change), mcap=mcap, vol=vol, high=high, low=low)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["btn_chart"], url=f"https://dexscreener.com/solana/{DEFAULT_TOKENS[ticker]}")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="current_price")]
        ])
        try:
            await bot.send_photo(callback.from_user.id, photo=chart_url, caption=text, reply_markup=kb, parse_mode="HTML")
            try: await callback.message.delete()
            except: pass
        except Exception:
            await bot.send_message(callback.from_user.id, text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
            try: await callback.message.delete()
            except: pass
        await callback.answer()
    except Exception as e:
        logger.error(f"Info error: {e}")
        await callback.answer("❌", show_alert=True)

@dp.callback_query(F.data == "portfolio")
async def show_portfolio(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    async with db_connect() as db:
        async with db.execute("SELECT id, coin, mint, amount, buy_price, currency FROM portfolio WHERE user_id = ?", (callback.from_user.id,)) as cur:
            items = await cur.fetchall()
    if not items:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["portfolio_add"], callback_data="pf_add")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
        ])
        await send_styled_menu(callback, TEXTS[lang]["portfolio_empty"], kb, IMG_PORTFOLIO)
    else:
        try: await callback.message.delete()
        except: pass
        await callback.message.answer(TEXTS[lang]["portfolio_title"], parse_mode="HTML")
        prices_usd = await fetch_prices([i[2] for i in items if i[2]])
        eur_rate = await get_eur_rate()
        for pf_id, coin, mint, amount, buy_price, currency in items:
            price_usd = prices_usd.get(mint, 0)
            current_price = price_usd if currency == "USD" else price_usd * eur_rate
            symbol = "$" if currency == "USD" else "€"
            pnl_usd = (current_price - buy_price) * amount
            pnl_pct = ((current_price - buy_price) / buy_price * 100) if buy_price > 0 else 0
            text = TEXTS[lang]["pf_item"].format(coin=dn(coin), amount=amount, buy_price=format_price(buy_price), current_price=format_price(current_price), pnl=f"{pnl_pct:+.2f}", pnl_usd=f"{pnl_usd:+.2f}", symbol=symbol)
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌", callback_data=f"del_pf_{pf_id}")]])
            await callback.message.answer(text, reply_markup=kb, parse_mode="HTML")
        kb_add = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["portfolio_add"], callback_data="pf_add")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
        ])
        await callback.message.answer("👇", reply_markup=kb_add)
    await callback.answer()

@dp.callback_query(F.data.startswith("del_pf_"))
async def delete_portfolio_item(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    pf_id = int(callback.data.split("_")[2])
    async with db_connect() as db:
        await db.execute("DELETE FROM portfolio WHERE id = ? AND user_id = ?", (pf_id, callback.from_user.id)); await db.commit()
    try: await callback.message.delete()
    except: pass
    await callback.message.answer(TEXTS[lang]["pf_deleted"], parse_mode="HTML"); await callback.answer()

@dp.callback_query(F.data == "pf_add")
async def pf_add_start(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇺🇸 $ USD", callback_data="pf_curr_USD"),
         InlineKeyboardButton(text="🇪🇺 € EUR", callback_data="pf_curr_EUR")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="portfolio")]
    ])
    await send_styled_menu(callback, f"{TEXTS[lang]['portfolio_add_prefix']}\n\n{TEXTS[lang]['pf_choose_curr']}", kb, IMG_PORTFOLIO)
    await state.set_state(PortfolioState.waiting_for_currency); await callback.answer()

@dp.callback_query(PortfolioState.waiting_for_currency, F.data.startswith("pf_curr_"))
async def pf_currency(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    currency = callback.data.split("_")[2]
    await state.update_data(currency=currency)
    kb = get_coin_selection_kb("pf", lang)
    new_buttons = []
    for row in kb.inline_keyboard:
        new_row = []
        for btn in row:
            if btn.callback_data == "menu_trade":
                new_row.append(InlineKeyboardButton(text=btn.text, callback_data="portfolio"))
            else:
                new_row.append(btn)
        new_buttons.append(new_row)
    kb = InlineKeyboardMarkup(inline_keyboard=new_buttons)
    await send_styled_menu(callback, f"{TEXTS[lang]['portfolio_add_prefix']}\n\n{TEXTS[lang]['pf_choose_coin']}", kb, IMG_PORTFOLIO)
    await state.set_state(PortfolioState.waiting_for_coin); await callback.answer()

@dp.callback_query(PortfolioState.waiting_for_coin, F.data.startswith("pf_pick_"))
async def pf_pick_coin(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    choice = callback.data.split("_")[2]
    if choice == "custom":
        if not await is_user_premium(callback.from_user.id):
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")],
                [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="portfolio")]
            ])
            await send_styled_menu(callback, TEXTS[lang]["cond_below_locked"], kb, IMG_PORTFOLIO)
            await callback.answer(); return
        try: await callback.message.delete()
        except: pass
        msg = await callback.message.answer(
            f"{TEXTS[lang]['enter_custom_mint']}\n\n{TEXTS[lang]['mint_help']}",
            parse_mode="HTML", disable_web_page_preview=True
        )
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
    if not BASE58_RE.match(mint):
        await message.answer(TEXTS[lang]["invalid_mint"]); return
    data = await state.get_data()
    await cleanup_msgs(message.chat.id, data.get("prompt_msg_id"), message.message_id)
    await state.update_data(coin=mint[:6] + "...", mint=mint)
    msg = await message.answer(TEXTS[lang]["pf_enter_amount"], parse_mode="HTML")
    await state.update_data(prompt_msg_id=msg.message_id)
    await state.set_state(PortfolioState.waiting_for_amount)

@dp.message(PortfolioState.waiting_for_amount)
async def pf_amount(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    try: amount = float(message.text.replace(",", "."))
    except: await message.answer(TEXTS[lang]["invalid_num"]); return
    data = await state.get_data()
    await cleanup_msgs(message.chat.id, data.get("prompt_msg_id"), message.message_id)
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
    await cleanup_msgs(message.chat.id, data.get("prompt_msg_id"), message.message_id)
    async with db_connect() as db:
        await db.execute("INSERT INTO portfolio (user_id, coin, mint, amount, buy_price, currency) VALUES (?, ?, ?, ?, ?, ?)",
                         (message.from_user.id, data["coin"], data["mint"], data["amount"], price, data["currency"]))
        await db.commit()
    await message.answer(TEXTS[lang]["pf_added"], parse_mode="HTML"); await state.clear()

@dp.callback_query(F.data == "auto_price_menu")
async def auto_price_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    async with db_connect() as db:
        async with db.execute("SELECT id, coin, is_active, currency FROM auto_prices WHERE user_id = ?", (callback.from_user.id,)) as cur:
            items = await cur.fetchall()
    text = f"{TEXTS[lang]['auto_prefix']}\n━━━━━━━━━━━━━\n\n"
    text += TEXTS[lang]["auto_price_list"] if items else TEXTS[lang]["auto_price_title"]
    kb_buttons = []
    for sub_id, coin, is_active, currency in items:
        status = TEXTS[lang]["auto_active"] if is_active == 1 else TEXTS[lang]["auto_paused"]
        sym = "$" if currency == "USD" else "€"
        kb_buttons.append([
            InlineKeyboardButton(text=f"{status} {dn(coin)} ({sym})", callback_data=f"toggle_auto_{sub_id}"),
            InlineKeyboardButton(text="❌", callback_data=f"del_auto_{sub_id}")
        ])
    kb_buttons.append([InlineKeyboardButton(text=TEXTS[lang]["auto_add_new"], callback_data="auto_price_add")])
    kb_buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")])
    await send_styled_menu(callback, text, InlineKeyboardMarkup(inline_keyboard=kb_buttons), IMG_PRICE)
    await callback.answer()

@dp.callback_query(F.data.startswith("toggle_auto_"))
async def toggle_auto_price(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    sub_id = int(callback.data.split("_")[2])
    async with db_connect() as db:
        await db.execute("UPDATE auto_prices SET is_active = CASE WHEN is_active = 1 THEN 0 ELSE 1 END WHERE id = ? AND user_id = ?", (sub_id, callback.from_user.id))
        async with db.execute("SELECT is_active, coin FROM auto_prices WHERE id = ? AND user_id = ?", (sub_id, callback.from_user.id)) as cur:
            row = await cur.fetchone()
        await db.commit()
    if row:
        is_active, coin = row
        msg = TEXTS[lang]["auto_paused_msg"] if is_active == 0 else TEXTS[lang]["auto_resumed_msg"]
        await callback.answer(msg, show_alert=True)
        try: await callback.message.edit_reply_markup(reply_markup=None)
        except: pass
    else:
        await callback.answer("❌")

@dp.callback_query(F.data == "auto_price_add")
async def auto_price_add(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇺🇸 $ USD", callback_data="auto_curr_USD"),
         InlineKeyboardButton(text="🇪🇺 € EUR", callback_data="auto_curr_EUR")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="auto_price_menu")]
    ])
    await send_styled_menu(callback, f"{TEXTS[lang]['auto_prefix']}\n\n{TEXTS[lang]['auto_choose_curr']}", kb, IMG_PRICE)
    await state.set_state(AutoPriceState.waiting_for_currency); await callback.answer()

@dp.callback_query(AutoPriceState.waiting_for_currency, F.data.startswith("auto_curr_"))
async def auto_choose_currency(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    currency = callback.data.split("_")[2]
    await state.update_data(currency=currency)
    kb_buttons = [
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {dn(c)}", callback_data=f"auto_pick_{c}")
         for c in ["SOL", "JUP", "BTC", "ETH"]],
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {dn(c)}", callback_data=f"auto_pick_{c}")
         for c in ["TRUMP", "GRAM", "BONK", "WIF"]],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_custom_mint"], callback_data="auto_pick_custom")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="auto_price_menu")]
    ]
    await send_styled_menu(callback, f"{TEXTS[lang]['auto_prefix']}\n\n{TEXTS[lang]['auto_choose_coin']}", InlineKeyboardMarkup(inline_keyboard=kb_buttons), IMG_PRICE)
    await state.set_state(AutoPriceState.waiting_for_coin); await callback.answer()

@dp.callback_query(AutoPriceState.waiting_for_coin, F.data.startswith("auto_pick_"))
async def process_auto_coin(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    choice = callback.data.split("_")[2]
    data = await state.get_data()
    currency = data.get("currency", "USD")
    if choice == "custom":
        if not await is_user_premium(callback.from_user.id):
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")],
                [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="auto_price_menu")]
            ])
            await send_styled_menu(callback, TEXTS[lang]["cond_below_locked"], kb, IMG_PRICE)
            await callback.answer(); return
        try: await callback.message.delete()
        except: pass
        msg = await callback.message.answer(
            f"{TEXTS[lang]['enter_custom_mint']}\n\n{TEXTS[lang]['mint_help']}",
            parse_mode="HTML", disable_web_page_preview=True
        )
        await state.update_data(prompt_msg_id=msg.message_id)
        await state.set_state(AutoPriceState.waiting_for_custom_mint)
        await callback.answer(); return
    await _create_auto_sub(callback, lang, choice, DEFAULT_TOKENS[choice], currency, is_message=False)
    await state.clear(); await callback.answer()

@dp.message(AutoPriceState.waiting_for_custom_mint)
async def process_auto_custom_mint(message: types.Message, state: FSMContext):
    lang = await get_user_lang(message.from_user.id)
    mint = message.text.strip()
    if not BASE58_RE.match(mint):
        await message.answer(TEXTS[lang]["invalid_mint"]); return
    data = await state.get_data()
    await cleanup_msgs(message.chat.id, data.get("prompt_msg_id"), message.message_id)
    prices = await fetch_prices([mint])
    if mint not in prices:
        await message.answer(TEXTS[lang]["price_not_found"]); return
    await _create_auto_sub(message, lang, mint[:6] + "...", mint, data.get("currency", "USD"), is_message=True)
    await state.clear()

async def _create_auto_sub(event, lang: str, coin: str, mint: str, currency: str, is_message: bool = False):
    user_id = event.from_user.id
    async with db_connect() as db:
        async with db.execute("SELECT 1 FROM auto_prices WHERE user_id = ? AND mint = ?", (user_id, mint)) as cur:
            if await cur.fetchone():
                text = TEXTS[lang]["auto_already"].format(coin=dn(coin))
                if is_message: await event.answer(text)
                else: await event.answer(text, show_alert=True)
                return
        if not await is_user_premium(user_id):
            async with db.execute("SELECT COUNT(*) FROM auto_prices WHERE user_id = ?", (user_id,)) as cur:
                if (await cur.fetchone())[0] >= 1:
                    kb = InlineKeyboardMarkup(inline_keyboard=[
                        [InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")],
                        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="auto_price_menu")]
                    ])
                    if is_message: await event.answer(TEXTS[lang]["auto_price_limit"], reply_markup=kb, parse_mode="HTML")
                    else: await send_styled_menu(event, TEXTS[lang]["auto_price_limit"], kb, IMG_PRICE)
                    return
        await db.execute("INSERT INTO auto_prices (user_id, coin, mint, currency) VALUES (?, ?, ?, ?)",
                         (user_id, coin, mint, currency))
        await db.commit()
    msg = TEXTS[lang]["auto_price_created"].format(coin=dn(coin))
    if is_message: await event.answer(msg)
    else: await event.answer(msg, show_alert=True)

@dp.callback_query(F.data.startswith("del_auto_"))
async def delete_auto_price(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    sub_id = int(callback.data.split("_")[2])
    async with db_connect() as db:
        await db.execute("DELETE FROM auto_prices WHERE id = ? AND user_id = ?", (sub_id, callback.from_user.id)); await db.commit()
    await callback.answer(TEXTS[lang]["auto_price_deleted"], show_alert=True)

@dp.callback_query(F.data == "top_movers")
async def top_movers(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                "https://api.coingecko.com/api/v3/coins/markets"
                "?vs_currency=usd&category=solana-ecosystem"
                "&order=price_change_percentage_24h_desc&per_page=15",
                timeout=15
            ) as r:
                if r.status != 200: raise Exception(f"CG {r.status}")
                data = await r.json()
        stables = ['USDT', 'USDC', 'USDS', 'DAI', 'FDUSD']
        filtered = [c for c in data if c['symbol'].upper() not in stables][:5]
        if not filtered: raise Exception("no data")
        medals = ["🥇", "🥈", "🥉", "🏅", "🏅"]
        text = f"{TEXTS[lang]['top_prefix']}\n━━━━━━━━━━━━━\n\n{TEXTS[lang]['top_title']}\n\n"
        for i, c in enumerate(filtered):
            medal = medals[i] if i < len(medals) else "▫️"
            change = c.get('price_change_percentage_24h') or 0.0
            price = c.get('current_price') or 0.0
            price_str = f"${price:.2f}" if price >= 1 else (f"${price:.4f}" if price >= 0.01 else f"${price:.6f}")
            icon = "🔥" if change >= 10 else "🚀" if change >= 3 else "🟢" if change > 0 else "🩸" if change <= -10 else "📉" if change <= -3 else "🔴"
            text += f"{medal} <b>{c['symbol'].upper()}</b>\n┣ 💵 <code>{price_str}</code>\n┗ 📊 {icon} <b>{change:+.2f}%</b>\n\n"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["btn_refresh"], callback_data="top_movers")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
        ])
        await send_styled_menu(callback, text, kb, IMG_TOP)
        await callback.answer()
    except Exception as e:
        logger.error(f"top_movers error: {e}")
        await callback.answer("⚠️ CoinGecko unavailable. Try later.", show_alert=True)

def get_compare_kb():
    buttons = [
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {dn(c)}", callback_data=f"cmp_{c}") for c in ["SOL", "JUP", "BTC", "ETH"]],
        [InlineKeyboardButton(text=f"{COIN_EMOJIS.get(c, '🪙')} {dn(c)}", callback_data=f"cmp_{c}") for c in ["TRUMP", "GRAM", "BONK", "WIF"]]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

@dp.callback_query(F.data == "compare_start")
async def compare_start(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    if not await is_user_premium(callback.from_user.id):
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS[lang]["btn_premium"], callback_data="buy_premium")],
            [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
        ])
        await send_styled_menu(callback, TEXTS[lang]["compare_title"], kb, IMG_PRICE)
        await callback.answer(); return
    kb = get_compare_kb()
    kb_buttons = list(kb.inline_keyboard) + [[InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]]
    await send_styled_menu(callback, f"{TEXTS[lang]['compare_prefix']}\n\n{TEXTS[lang]['compare_pick_first']}", InlineKeyboardMarkup(inline_keyboard=kb_buttons), IMG_PRICE)
    await state.set_state(CompareState.waiting_for_first); await callback.answer()

@dp.callback_query(CompareState.waiting_for_first, F.data.startswith("cmp_"))
async def compare_pick_first(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    first = callback.data.split("_")[1]
    await state.update_data(first=first)
    kb = get_compare_kb()
    kb_buttons = [[b for b in row if b.callback_data != f"cmp_{first}"] for row in kb.inline_keyboard]
    kb_buttons = [row for row in kb_buttons if row]
    kb_buttons.append([InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")])
    await send_styled_menu(callback, f"{TEXTS[lang]['compare_prefix']}\n\n{TEXTS[lang]['compare_pick_second'].format(first=dn(first))}", InlineKeyboardMarkup(inline_keyboard=kb_buttons), IMG_PRICE)
    await state.set_state(CompareState.waiting_for_second); await callback.answer()

@dp.callback_query(CompareState.waiting_for_second, F.data.startswith("cmp_"))
async def compare_pick_second(callback: CallbackQuery, state: FSMContext):
    lang = await get_user_lang(callback.from_user.id)
    second = callback.data.split("_")[1]
    data = await state.get_data()
    first = data["first"]
    if first == second:
        await callback.answer("❌", show_alert=True); return
    try: await callback.message.delete()
    except: pass
    msg = await callback.message.answer(TEXTS[lang]["compare_loading"], parse_mode="HTML")
    cg_ids = [COINGECKO_IDS.get(first), COINGECKO_IDS.get(second)]
    markets = await fetch_coingecko_markets([i for i in cg_ids if i])
    a = markets.get(first); b = markets.get(second)
    if not a or not b:
        await msg.edit_text(TEXTS[lang]["compare_error"]); await state.clear(); await callback.answer(); return
    text = f"{TEXTS[lang]['compare_prefix']}\n━━━━━━━━━━━━━\n\n" + TEXTS[lang]["compare_result"].format(
        a=dn(first), b=dn(second),
        a_price=format_price(a["price"]), b_price=format_price(b["price"]),
        a_change=format_change(a["change"]), b_change=format_change(b["change"]),
        a_mcap=format_large_num(a["mcap"]), b_mcap=format_large_num(b["mcap"]),
        a_vol=format_large_num(a["vol"]), b_vol=format_large_num(b["vol"]),
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["btn_refresh"], callback_data="compare_start")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_trade")]
    ])
    await msg.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await state.clear(); await callback.answer()

@dp.callback_query(F.data == "buy_premium")
async def buy_premium(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    if await is_user_premium(callback.from_user.id):
        await callback.answer(TEXTS[lang]["premium_already"], show_alert=True); return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["btn_pay_month"].format(price=PREMIUM_MONTH_STARS), callback_data="pay_month")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_pay_year"].format(price=PREMIUM_YEAR_STARS), callback_data="pay_year")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="main_menu")]
    ])
    text = f"{TEXTS[lang]['premium_prefix']}\n━━━━━━━━━━━━━\n\n" + TEXTS[lang]["premium_sales_page"].format(month_price=PREMIUM_MONTH_STARS, year_price=PREMIUM_YEAR_STARS)
    await send_styled_menu(callback, text, kb, IMG_PREMIUM); await callback.answer()

@dp.callback_query(F.data.in_({"pay_month", "pay_year"}))
async def pay_premium(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    is_year = callback.data == "pay_year"
    days = PREMIUM_YEAR_DAYS if is_year else PREMIUM_MONTH_DAYS
    stars = PREMIUM_YEAR_STARS if is_year else PREMIUM_MONTH_STARS
    desc = TEXTS[lang]["premium_desc_year"] if is_year else TEXTS[lang]["premium_desc_month"]
    await bot.send_invoice(
        callback.from_user.id, title="Premium", description=desc,
        payload=f"premium_{days}d", provider_token="", currency="XTR",
        prices=[LabeledPrice(label=f"Premium {days}d", amount=stars)]
    )
    await callback.answer()

@dp.pre_checkout_query()
async def process_pre_checkout(pre_checkout_q: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_q.id, ok=True)

@dp.message(F.successful_payment)
async def process_successful_payment(message: Message):
    payload = message.successful_payment.invoice_payload
    lang = await get_user_lang(message.from_user.id)
    if payload.startswith("premium_"):
        days = int(payload.split("_")[1].replace("d", ""))
        async with db_connect() as db:
            async with db.execute("SELECT premium_until FROM users WHERE user_id = ?", (message.from_user.id,)) as cur:
                row = await cur.fetchone()
            base = datetime.utcnow()
            if row and row[0]:
                try:
                    b = datetime.fromisoformat(row[0])
                    if b > base: base = b
                except: pass
            new_until = (base + timedelta(days=days)).isoformat()
            await db.execute("UPDATE users SET is_premium = 1, premium_until = ?, is_trial = 0 WHERE user_id = ?", (new_until, message.from_user.id))
            await db.commit()
        await log_event(message.from_user.id, "premium_paid", f"days={days}")
        key = "premium_success_year" if days >= 365 else "premium_success_month"
        await message.answer(TEXTS[lang][key], parse_mode="HTML")
    elif payload.startswith("gift_"):
        days = int(payload.split("_")[1].replace("d", ""))
        code = secrets.token_urlsafe(8)[:10]
        async with db_connect() as db:
            await db.execute("INSERT INTO gift_codes (code, days, created_by, created_at) VALUES (?, ?, ?, ?)",
                             (code, days, message.from_user.id, datetime.utcnow().isoformat()))
            await db.commit()
        bot_info = await bot.get_me()
        link = f"https://t.me/{bot_info.username}?start=gift_{code}"
        await message.answer(TEXTS[lang]["gift_success"].format(link=link, days=days), parse_mode="HTML")
        await log_event(message.from_user.id, "gift_purchased", f"days={days}")

@dp.callback_query(F.data == "gift_menu")
async def gift_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXTS[lang]["gift_month"].format(price=PREMIUM_MONTH_STARS), callback_data="gift_buy_30")],
        [InlineKeyboardButton(text=TEXTS[lang]["gift_year"].format(price=PREMIUM_YEAR_STARS), callback_data="gift_buy_365")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_profile")]
    ])
    await send_styled_menu(callback, f"{TEXTS[lang]['gift_prefix']}\n\n{TEXTS[lang]['gift_menu']}", kb, IMG_PREMIUM); await callback.answer()

@dp.callback_query(F.data.startswith("gift_buy_"))
async def gift_buy(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    days = int(callback.data.split("_")[2])
    stars = PREMIUM_YEAR_STARS if days >= 365 else PREMIUM_MONTH_STARS
    await bot.send_invoice(
        callback.from_user.id, title="Gift Premium", description=f"Gift Premium {days}d",
        payload=f"gift_{days}d", provider_token="", currency="XTR",
        prices=[LabeledPrice(label=f"Gift {days}d", amount=stars)]
    )
    await callback.answer()

@dp.callback_query(F.data == "referral")
async def referral_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    bot_info = await bot.get_me()
    link = f"https://t.me/{bot_info.username}?start=ref_{callback.from_user.id}"
    async with db_connect() as db:
        async with db.execute("SELECT ref_count FROM users WHERE user_id = ?", (callback.from_user.id,)) as cur:
            row = await cur.fetchone()
            count = row[0] if row else 0
    text = TEXTS[lang]["ref_text"].format(link=link, count=count)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📤", url=f"https://t.me/share/url?url={urllib.parse.quote(link)}&text=Solana%20Alert%20Bot")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_profile")]
    ])
    await send_styled_menu(callback, text, kb, IMG_PROFILE); await callback.answer()

@dp.callback_query(F.data == "change_lang")
async def change_lang(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇬🇧 English", callback_data="setlang_en")],
        [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="setlang_ru")],
        [InlineKeyboardButton(text="🇪🇸 Español", callback_data="setlang_es")],
        [InlineKeyboardButton(text="⬅️", callback_data="menu_profile")]
    ])
    await send_styled_menu(callback, TEXTS["en"]["choose_lang"], kb, IMG_LANG); await callback.answer()

@dp.callback_query(F.data.startswith("setlang_"))
async def set_lang(callback: CallbackQuery):
    lang = callback.data.split("_")[1]
    async with db_connect() as db:
        await db.execute("UPDATE users SET lang = ? WHERE user_id = ?", (lang, callback.from_user.id))
        await db.commit()
    await callback.answer(TEXTS[lang]["lang_set"], show_alert=True)
    await show_main_menu(callback, callback.from_user.id, callback.from_user.first_name or "friend", lang)

@dp.callback_query(F.data == "settings")
async def settings_menu(callback: CallbackQuery, state: FSMContext = None):
    if state: await state.clear()
    lang = await get_user_lang(callback.from_user.id)
    async with db_connect() as db:
        async with db.execute("SELECT digest_enabled FROM users WHERE user_id = ?", (callback.from_user.id,)) as cur:
            row = await cur.fetchone()
            digest_on = row[0] if row else 1
    toggle_text = TEXTS[lang]["digest_on"] if digest_on else TEXTS[lang]["digest_off"]
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=toggle_text, callback_data="toggle_digest")],
        [InlineKeyboardButton(text=TEXTS[lang]["digest_test_btn"], callback_data="digest_test")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_profile")]
    ])
    await send_styled_menu(callback, f"{TEXTS[lang]['settings_prefix']}\n\n{TEXTS[lang]['settings_title']}", kb, IMG_PROFILE); await callback.answer()

@dp.callback_query(F.data == "toggle_digest")
async def toggle_digest(callback: CallbackQuery):
    lang = await get_user_lang(callback.from_user.id)
    async with db_connect() as db:
        async with db.execute("SELECT digest_enabled FROM users WHERE user_id = ?", (callback.from_user.id,)) as cur:
            row = await cur.fetchone()
            current = row[0] if row else 1
        new_val = 0 if current == 1 else 1
        await db.execute("UPDATE users SET digest_enabled = ? WHERE user_id = ?", (new_val, callback.from_user.id))
        await db.commit()
    msg = TEXTS[lang]["digest_toggled_on"] if new_val else TEXTS[lang]["digest_toggled_off"]
    await callback.answer(msg, show_alert=True)
    toggle_text = TEXTS[lang]["digest_on"] if new_val else TEXTS[lang]["digest_off"]
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=toggle_text, callback_data="toggle_digest")],
        [InlineKeyboardButton(text=TEXTS[lang]["digest_test_btn"], callback_data="digest_test")],
        [InlineKeyboardButton(text=TEXTS[lang]["btn_back"], callback_data="menu_profile")]
    ])
    try: await callback.message.edit_reply_markup(reply_markup=kb)
    except: pass

@dp.callback_query(F.data == "digest_test")
async def digest_test(callback: CallbackQuery):
    await send_digest(callback.from_user.id, force=True)
    await callback.answer("✅")

async def set_commands():
    commands = [
        BotCommand(command="start", description="🚀 Start"),
        BotCommand(command="stats", description="📊 Stats"),
    ]
    await bot.set_my_commands(commands)
    await bot.set_chat_menu_button(menu_button=MenuButtonCommands())

async def main():
    await init_db()
    await set_commands()
    scheduler.add_job(check_fast, "interval", seconds=10)
    scheduler.add_job(check_slow, "interval", seconds=60)
    scheduler.add_job(check_auto_prices, "interval", minutes=5)
    scheduler.add_job(check_digest, "interval", minutes=30)
    scheduler.add_job(check_premium_expiry, "interval", hours=6)
    scheduler.add_job(check_whales, "interval", minutes=15)
    scheduler.start()
    logger.info("Bot started")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
