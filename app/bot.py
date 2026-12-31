from aiogram import Bot, Dispatcher, Router
from aiogram.filters import CommandStart
from aiogram.types import Message
from sqlalchemy import select
from app.config import get_settings
from app.database import session_factory
from app.models import User

router = Router()


@router.message(CommandStart())
async def start_handler(message: Message) -> None:
    if message.from_user is None:
        return
    factory = session_factory()
    async with factory() as session:
        result = await session.execute(select(User).where(User.telegram_id == message.from_user.id))
        user = result.scalar_one_or_none()
        if user is None:
            session.add(User(telegram_id=message.from_user.id, username=message.from_user.username, first_name=message.from_user.first_name))
        else:
            user.username = message.from_user.username
            user.first_name = message.from_user.first_name
        await session.commit()
    await message.answer("Welcome to just.a.press!\n\nYour media-processing workspace is being prepared.\nSend /help to see available commands.")


@router.message()
async def fallback_handler(message: Message) -> None:
    await message.answer("The service is starting up. Media tools will appear here soon.")


def create_dispatcher() -> Dispatcher:
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    return dispatcher


def create_bot() -> Bot:
    return Bot(token=get_settings().bot_token.get_secret_value())
