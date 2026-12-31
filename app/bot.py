from aiogram import Bot, Dispatcher, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from sqlalchemy import select
from app.accounts import daily_limit, get_daily_usage, get_job_counts, register_or_update_user, refresh_expired_premium
from app.config import get_settings
from app.database import session_factory
from app.models import AccountTier, User

router = Router()


@router.message(CommandStart())
async def start_handler(message: Message) -> None:
    if message.from_user is None:
        return
    factory = session_factory()
    async with factory() as session:
        user = await register_or_update_user(
            session, message.from_user.id, message.from_user.username, message.from_user.first_name
        )
        active = user.is_active
        await session.commit()
    if not active:
        await message.answer("⛔ Your account is suspended. Contact support.")
        return
    await message.answer(
        "Welcome to just.a.press!\n\n"
        "Your account is ready.\n"
        "Use /profile to view your account.\n"
        "Use /help to see available commands."
    )


@router.message(Command("profile"))
async def profile_handler(message: Message) -> None:
    if message.from_user is None:
        return
    factory = session_factory()
    async with factory() as session:
        result = await session.execute(select(User).where(User.telegram_id == message.from_user.id))
        user = result.scalar_one_or_none()
        if user is None:
            await message.answer("Send /start first to create your account.")
            return
        await refresh_expired_premium(session, user)
        if not user.is_active:
            await session.commit()
            await message.answer("⛔ Your account is suspended. Contact support.")
            return
        counts = await get_job_counts(session, user.id)
        used = await get_daily_usage(session, user.id)
        tier = user.tier
        created = user.created_at.strftime("%d %b %Y") if user.created_at else "Unknown"
        await session.commit()
    tier_label = "PREMIUM 💎" if tier == AccountTier.PREMIUM else "FREE"
    await message.answer(
        "👤 YOUR ACCOUNT\n\n"
        f"🆔 User ID: {message.from_user.id}\n"
        f"⭐ Plan: {tier_label}\n"
        f"📅 Member since: {created}\n\n"
        "📊 USAGE\n"
        f"Total jobs: {counts['total']}\n"
        f"Completed: {counts['completed']}\n"
        f"Failed: {counts['failed']}\n\n"
        f"📦 Daily usage: {used} / {daily_limit(tier)}"
    )


@router.message(Command("help"))
async def help_handler(message: Message) -> None:
    await message.answer(
        "just.a.press help\n\n"
        "/start - Create or refresh your account\n"
        "/profile - View your account and usage\n"
        "/help - Show this message\n\n"
        "Media processing commands are coming in Phase 3."
    )


@router.message()
async def fallback_handler(message: Message) -> None:
    if message.from_user is None:
        return
    factory = session_factory()
    async with factory() as session:
        result = await session.execute(select(User).where(User.telegram_id == message.from_user.id))
        user = result.scalar_one_or_none()
        if user is None:
            await message.answer("Send /start to register first.")
            return
        await refresh_expired_premium(session, user)
        active = user.is_active
        await session.commit()
    if not active:
        await message.answer("⛔ Your account is suspended. Contact support.")
        return
    await message.answer("Media tools are coming in Phase 3. Use /profile to view your account.")


def create_dispatcher() -> Dispatcher:
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    return dispatcher


def create_bot() -> Bot:
    return Bot(token=get_settings().bot_token.get_secret_value())
