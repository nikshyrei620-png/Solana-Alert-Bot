from datetime import datetime, timedelta
from aiogram import Bot
from sqlalchemy import select
from app.db.session import SessionLocal
from app.db.models import Alert
from app.services.jupiter import JupiterClient
from loguru import logger

COOLDOWN = timedelta(minutes=15)

async def check_alerts(bot: Bot, jupiter: JupiterClient) -> None:
    async with SessionLocal() as session:
        alerts = (await session.execute(select(Alert).where(Alert.is_active == True))).scalars().all()
        if not alerts:
            return
        mints = list({a.mint for a in alerts})
        prices = await jupiter.get_prices(mints)
        now = datetime.utcnow()
        for a in alerts:
            price = prices.get(a.mint)
            if not price:
                continue
            triggered = (a.condition == "above" and price >= a.target) or \
                        (a.condition == "below" and price <= a.target)
            if not triggered:
                continue
            if a.last_triggered and (now - a.last_triggered) < COOLDOWN:
                continue
            try:
                await bot.send_message(a.user_id, f"🔔 <b>{a.symbol}</b> — {a.condition} ${a.target:.6f}\nТекущая цена: <b>${price:.6f}</b>")
                a.last_triggered = now
            except Exception as e:
                logger.warning(f"send failed to {a.user_id}: {e}")
        await session.commit()
