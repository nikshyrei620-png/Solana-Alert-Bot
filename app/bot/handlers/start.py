import secrets
from aiogram import Router
from aiogram.filters import CommandStart, CommandObject
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from sqlalchemy import select
from app.db.session import SessionLocal
from app.db.models import User
from app.config import settings

router = Router()

@router.message(CommandStart())
async def cmd_start(msg: Message, command: CommandObject):
    tg_id = msg.from_user.id
    ref_by = None
    if command.args and command.args.startswith("ref_"):
        code = command.args[4:]
        async with SessionLocal() as s:
            u = (await s.execute(select(User).where(User.ref_code == code))).scalar_one_or_none()
            if u and u.id != tg_id:
                ref_by = u.id
    async with SessionLocal() as s:
        user = (await s.execute(select(User).where(User.id == tg_id))).scalar_one_or_none()
        if not user:
            user = User(id=tg_id, username=msg.from_user.username, ref_code=secrets.token_urlsafe(6), referred_by=ref_by)
            s.add(user)
            await s.commit()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Добавить алерт", callback_data="alert_add")],
    ])
    await msg.answer(f"👋 Привет, {msg.from_user.first_name}!\nЯ слежу за ценами Solana-токенов и пришлю уведомление.", reply_markup=kb)
