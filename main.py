import asyncio
import logging
from aiogram import Bot
from app.bot import create_bot, create_dispatcher
from app.config import get_settings
from app.database import close_database, initialize_database
from app.worker import recover_interrupted_jobs


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO), format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    await initialize_database()
    recovered = await recover_interrupted_jobs()
    logging.getLogger("justapress").info("Database ready. Re-queued %s interrupted jobs.", recovered)
    bot: Bot = create_bot()
    dispatcher = create_dispatcher()
    try:
        await dispatcher.start_polling(bot, close_bot_session=True)
    finally:
        await close_database()


if __name__ == "__main__":
    asyncio.run(main())
