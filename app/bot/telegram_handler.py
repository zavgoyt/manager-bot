"""Telegram bot entrypoint — menu, settings, moderation."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.types import BotCommandScopeAllGroupChats, BotCommandScopeAllPrivateChats, ErrorEvent

from app.bot.handlers import menu_router, moderation_router
from app.bot.keyboards import BOT_COMMANDS
from app.bot.middleware import AdminLogMiddleware
from app.config import get_settings
from app.db.migrations import ensure_chat_settings_table
from app.tasks.admin_log_tasks import log_admin_event

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
settings = get_settings()


async def setup_bot_commands(bot: Bot) -> None:
    """Register command menu visible to all users in Telegram UI."""
    await bot.set_my_commands(BOT_COMMANDS, scope=BotCommandScopeAllPrivateChats())
    await bot.set_my_commands(BOT_COMMANDS, scope=BotCommandScopeAllGroupChats())
    await bot.set_my_commands(BOT_COMMANDS)
    logger.info("Bot command menu registered (%d commands)", len(BOT_COMMANDS))


async def main() -> None:
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is required")

    ensure_chat_settings_table()

    bot = Bot(token=settings.telegram_bot_token)
    dp = Dispatcher()
    dp.update.middleware(AdminLogMiddleware())

    @dp.errors()
    async def on_error(event: ErrorEvent) -> None:
        exc = event.exception
        update = event.update
        log_admin_event.delay(
            "error",
            "Ошибка обработки апдейта",
            {
                "update_id": update.update_id if update else None,
                "ошибка": str(exc),
                "тип": type(exc).__name__,
            },
        )

    dp.include_router(menu_router)
    dp.include_router(moderation_router)

    await setup_bot_commands(bot)

    me = await bot.get_me()
    logger.info("Starting bot @%s …", me.username)
    log_admin_event.delay(
        "system",
        "Бот запущен",
        {
            "username": f"@{me.username}",
            "admin_log": settings.telegram_admin_log_enabled,
            "moderator_chat_id": settings.telegram_moderator_chat_id,
        },
    )
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())